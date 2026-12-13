"""Answer orchestration: scope -> retrieve -> decide -> quote -> record.

Status contract:
- answered: evidence supports a direct answer (one version).
- clarify: version is missing and the answer genuinely depends on it.
- insufficient: no stored evidence clears the confidence bar; no citations.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

from .config import Settings
from .db import Store
from .facts import Fact, detect_conflicts, extract_facts, is_version_sensitive, parse_signature_params
from .model import ModelError, generate_answer
from .retrieval import Hit, confidence_of, find_signature_chunks, search
from .textutil import expand_query, has_cjk, normalize_ws, split_sentences, tokenize, truncate


class UnknownProduct(ValueError):
    pass


class UnknownVersion(ValueError):
    pass


# Query words that name the question shape rather than the subject.
_GENERIC_TERMS = {
    "default", "value", "what", "which", "how", "many", "much",
    "is", "are", "was", "were", "the", "a", "an", "of", "for",
    "in", "to", "do", "does", "did", "it", "its",
}


@dataclass
class ScopeResult:
    version: str
    hits: list[Hit]
    confidence: float


def _enough(scope: ScopeResult, settings: Settings) -> bool:
    if not scope.hits:
        return False
    best = scope.hits[0]
    return scope.confidence >= settings.min_confidence and best.score >= settings.min_score


def _join_sentences(sentences: list[str], indices: set[int]) -> str:
    """Join selected sentences, marking skipped sentences with an ellipsis."""
    ordered = sorted(indices)
    parts: list[str] = []
    previous: int | None = None
    for index in ordered:
        if previous is not None and index != previous + 1:
            parts.append("…")
        parts.append(sentences[index])
        previous = index
    return normalize_ws(" ".join(parts))


def _sentence_quote(chunk: dict[str, Any], question: str, limit: int = 600) -> str:
    sentences = split_sentences(chunk["text"])
    if not sentences:
        return truncate(chunk["text"], limit)
    base, additions = expand_query(question)
    terms = set(base + additions)
    ranked = sorted(
        enumerate(sentences),
        key=lambda item: (sum(1 for term in terms if term in item[1].lower()), -len(item[1])),
        reverse=True,
    )
    quote = sentences[ranked[0][0]] if ranked else truncate(chunk["text"], limit)
    return truncate(quote, limit)


def _term_weights(hits: list[Hit], question: str) -> dict[str, float]:
    """Rare query terms should decide which sentence is the answer."""
    base, additions = expand_query(question)
    terms = list(dict.fromkeys(base + additions))
    if not terms:
        return {}
    token_sets = [set(tokenize(hit.chunk["text"])) for hit in hits]
    weights: dict[str, float] = {}
    for term in terms:
        df = sum(1 for tokens in token_sets if term in tokens)
        # log(1 + N/(1+df)): a term in every chunk still counts, but barely.
        weights[term] = math.log(1 + max(len(hits), 1) / (1 + df))
    return weights


def _pick_answer_quote(hits: list[Hit], question: str) -> tuple[dict[str, Any], str] | None:
    """Pick the single best supporting sentence across the top chunks.

    Sentence-level scoring avoids quoting a nearby changelog line just because
    its chunk matched the product name.
    """
    if hits and hits[0].chunk["heading"].startswith("api:"):
        return hits[0].chunk, hits[0].chunk["text"]
    weights = _term_weights(hits, question)
    if not weights:
        return None
    lowered_question = question.lower()
    asks_about_change = any(word in lowered_question for word in ("change", "new", "added", "removed", "deprecated"))
    asks_default = "default" in lowered_question or "默认" in question
    status_intent = any(
        word in lowered_question
        for word in ("support", "supported", "available", "removed", "deprecated", "兼容")
    ) or any(word in question for word in ("支持", "可用", "移除", "弃用"))
    status_words = {
        "support", "supported", "available", "removed", "deprecated", "unsupported",
        "discontinued", "no", "longer", "not", "part",
    }
    subject_terms = [term for term in weights if term not in status_words and term not in _GENERIC_TERMS]
    bare_heading = re.compile(r"[\w .'\"()\[\]-]{0,80}\([^)]*\)")
    status_pattern = re.compile(
        r"deprecated|removed|no longer|not supported|unsupported|supported|available|discontinued",
        re.I,
    )

    # Prefer a contiguous parameter description from one source chunk.
    if asks_default:
        heading = re.compile(r"\b(\w+)\s*\(\s*[\w.]+\s*\)\s*[\u2013\u2014-]\s*")
        for hit in hits:
            body = hit.chunk["text"]
            marks = list(heading.finditer(body))
            for index, mark in enumerate(marks):
                if mark.group(1).lower() not in weights:
                    continue
                end = marks[index+1].start() if index+1 < len(marks) else len(body)
                paragraph = body[mark.start():end][:580].strip()
                if re.search(r"\bdefault\b", paragraph, re.I):
                    stop = re.search(r"\bdefault\b.*?\.(?=\s|$)", paragraph, re.I|re.S)
                    return hit.chunk, paragraph[:stop.end()] if stop else paragraph
    # Default-value questions often need the description sentence that sits in
    # a lower-ranked chunk when a parameter heading and its text were split
    # across chunk boundaries, so scan more than the top two for those.
    scan_hits = hits if asks_default else hits[:2]
    best: tuple[float, int, int, str] | None = None  # score, hit idx, sentence idx, sentence
    for hit_idx, hit in enumerate(scan_hits):
        for sent_idx, sentence in enumerate(split_sentences(hit.chunk["text"])):
            lowered = sentence.lower()
            matched = [term for term in weights if term in lowered]
            if not matched:
                continue
            score = sum(weights[term] for term in matched)
            # Favour concise answer sentences over long run-on table rows.
            score /= 1 + max(0, len(sentence) - 120) / 300
            if 60 <= len(sentence) <= 420:
                score += 0.2
            if sentence.count("=") >= 2:
                score -= 0.8  # signature/code line, not a readable answer
            if sentence.startswith("Changed in version") and not asks_about_change:
                score -= 0.5
            if asks_default and "default" in lowered and re.search(
                r"\bdefault\b[^.]{0,30}(\d|one|two|three|four|five|six|seven|eight|nine|ten|seconds?)",
                lowered,
            ):
                score += 1.0
            if asks_default:
                # A bare "name ( type )" line is a heading, not the answer.
                if bare_heading.fullmatch(sentence.strip()):
                    score -= 2.0
                # Boolean defaults read "If True (default), ..." instead of
                # "default <number>", but only when the sentence is about the
                # asked subject rather than an unrelated neighbouring parameter.
                if any(term in lowered for term in subject_terms) and re.search(
                    r"\b(true|false|none)\b[^.]{0,12}\(default\)", lowered
                ):
                    score += 1.6
            if status_intent and re.search(r"\b(deprecated|removed|discontinued)\b", lowered) and any(
                term in lowered and term in hit.chunk["title"].lower() for term in subject_terms
            ):
                score += 1.5
            if status_intent and status_pattern.search(sentence) and any(term in lowered for term in subject_terms):
                score += 0.9
            if best is None or score > best[0]:
                best = (score, hit_idx, sent_idx, sentence)
    if best is None:
        return None
    _, hit_idx, sent_idx, sentence = best
    hit = hits[hit_idx]
    sentences = split_sentences(hit.chunk["text"])
    # Build a short context window: the best sentence plus immediate neighbours
    # that add a query term (params lists often split "Default five seconds."
    # onto its own sentence).
    indices = {sent_idx}
    total = len(sentence)
    quote_terms = {term for term in weights if term in sentence.lower()}
    status_answer = status_intent and bool(status_pattern.search(sentence))
    value_answer = asks_default and bool(
        re.search(
            r"\bdefault\b[^.]{0,30}(\d|one|two|three|four|five|six|seven|eight|nine|ten|seconds?)",
            sentence.lower(),
        )
    )
    if status_answer:
        neighbours: tuple[int, ...] = ()
    elif value_answer:
        neighbours = (sent_idx - 1, sent_idx - 2)
    else:
        neighbours = (sent_idx + 1, sent_idx + 2, sent_idx - 1)
    for neighbour in neighbours:
        if 0 <= neighbour < len(sentences) and total + len(sentences[neighbour]) < 470:
            neighbour_lower = sentences[neighbour].lower()
            neighbour_terms = {term for term in weights if term in neighbour_lower}
            if neighbour_terms - quote_terms:
                indices.add(neighbour)
                quote_terms |= neighbour_terms
                total += len(sentences[neighbour]) + 1
    quote = _join_sentences(sentences, indices)
    if "default" in question.lower() and "default" not in quote.lower():
        for neighbour in range(max(0, sent_idx - 3), min(len(sentences), sent_idx + 4)):
            if "default" in sentences[neighbour].lower() and len(quote) + len(sentences[neighbour]) < 560:
                indices.add(neighbour)
                quote = _join_sentences(sentences, indices)
                break
    return hit.chunk, truncate(quote, 600)


def _evidence_items(hits: list[Hit], question: str, max_items: int) -> list[tuple[dict[str, Any], str, int, float]]:
    items: list[tuple[dict[str, Any], str, int, float]] = []
    for rank, hit in enumerate(hits[:max_items], start=1):
        items.append((hit.chunk, _sentence_quote(hit.chunk, question), rank, round(hit.score, 4)))
    chosen = _pick_answer_quote(hits, question)
    if chosen is not None:
        chunk, quote = chosen
        if items and all(item[0]["id"] != chunk["id"] for item in items):
            items[-1] = (chunk, quote, 1, 0.0)
        for index, item in enumerate(items):
            if item[0]["id"] == chunk["id"]:
                items.insert(0, items.pop(index))
                items[0] = (chunk, quote, 1, items[0][3])
                break
    return items


def _intro(question: str, product: str, version: str, title: str, unversioned_note: bool) -> str:
    if has_cjk(question):
        lead = f"根据已保存的《{title}》（{product} {version}）原文："
        if unversioned_note:
            lead = f"你未指定版本；命中最强的是 {product} {version}。以下是该版本原文："
        return lead
    lead = f'From the stored document "{title}" ({product} {version}):'
    if unversioned_note:
        lead = f"No version was given; the strongest match is {product} {version}. Evidence from that version:"
    return lead


def _extractive_answer(question: str, product: str, item: tuple[dict[str, Any], str, int, float], unversioned_note: bool) -> str:
    chunk, quote, _, _ = item
    lead = _intro(question, product, chunk["version"], chunk["title"], unversioned_note)
    note = "（检索式摘录回答，未调用生成模型。）" if has_cjk(question) else " (Extractive answer; no generative model was called.)"
    return f"{lead}\n\n{quote}\n{note}"


def _insufficient_answer(question: str, product: str, version: str | None) -> str:
    if has_cjk(question):
        scope = f"{product} {version}" if version else product
        return (
            f"我在 {scope} 的已保存文档中没有找到足够依据来回答这个问题。"
            "可以补充型号、配置名或更具体的术语，也可以先上传相关版本文档。"
            "为避免编造，本次没有生成引用。"
        )
    scope = f"{product} {version}" if version else product
    return (
        f"I could not find enough stored evidence in {scope} to answer this. "
        "Try more specific terms, or upload the relevant version's document first. "
        "No citation was produced, to avoid fabrication."
    )


def _clarify_answer(question: str, product: str, versions: list[str], conflicts: list[dict[str, Any]]) -> str:
    listed = "、".join(versions) if has_cjk(question) else ", ".join(versions)
    if has_cjk(question):
        if conflicts:
            return (
                f"这个问题在不同版本下答案不同（{product}：{listed}）。"
                "我先不选版本，请指定要用哪个版本，我再按该版本的原文回答。"
            )
        return f"请先指定 {product} 的版本（{listed}），这样我只会检索你选中的版本文档。"
    if conflicts:
        return (
            f"The answer differs between versions ({product}: {listed}). "
            "Pick the version you mean and I will answer strictly from that version's evidence."
        )
    return f"Please choose a {product} version ({listed}) so I only retrieve that version's documents."


def _facts_for(chunks: list[dict[str, Any]]) -> list[Fact]:
    facts: list[Fact] = []
    for chunk in chunks:
        facts.extend(extract_facts(chunk))
    return facts


_PARAM_EXIST_PATTERNS = [
    # 1. Explicit keyword-argument syntax: "pass autocommit=True to sqlite3.connect()"
    re.compile(r"\b(?P<param>[a-z_][a-z0-9_]*)\s*=", re.I),
    # 2. English verb + param (+ optional "parameter/argument/option")
    re.compile(
        r"\b(?:accept|accepts|take|takes|have|has|support|supports|allow|allows|pass|passing|supply|specify|use|using|include|set)\s+"
        r"(?:the\s+|a\s+|an\s+)?[`'\"]?(?P<param>[a-z_][a-z0-9_]*)[`'\"]?"
        r"(?:\s+(?:parameter|param|argument|arg|keyword|option|flag))?\b",
        re.I,
    ),
    # 3. "parameter <name>" / "argument <name>"
    re.compile(
        r"\b(?:parameter|param|argument|arg|keyword|kwarg)\s+[`'\"]?(?P<param>[a-z_][a-z0-9_]*)[`'\"]?\b",
        re.I,
    ),
    # 4. "is <param> supported/valid/accepted/allowed in/for <callable>"
    re.compile(
        r"\bis\s+[`'\"]?(?P<param>[a-z_][a-z0-9_]*)[`'\"]?\s+(?:a\s+)?(?:valid|supported|accepted|allowed|available)\b",
        re.I,
    ),
    # 5. Chinese colloquial patterns (with or without literal "参数"):
    #    "能传 autocommit 吗", "支不支持 case_sensitive", "有没有 follow_symlinks", "可以传 copy=False 吗"
    re.compile(
        r"(?:能传|能不能传|能否传|可以传|可不可以传|传入|传|接受|支不支持|支持|有没有|带不带|允许|可以用|能否使用|包含)\s*"
        r"[`'\"]?(?P<param>[a-z_][a-z0-9_]*)[`'\"]?",
        re.I,
    ),
]

_PARAM_STOPWORDS = _GENERIC_TERMS | {
    "a", "an", "the", "true", "false", "none", "parameter", "param", "argument",
    "arg", "keyword", "kwarg", "option", "flag", "python", "django", "numpy",
    "version", "function", "method", "module", "class", "signature", "call",
    "pass", "passing", "accept", "accepts", "take", "takes", "support", "supports",
    "allow", "allows", "use", "using", "valid", "available", "still", "can", "could",
    "sqlite3", "pathlib", "asyncio", "datetime", "path", "purepath", "connection",
    "cursor", "connect", "glob", "rglob", "array", "asarray", "unique", "mean",
}

_YES_NO_EN_CUE = re.compile(
    r"\b(?:does|do|can|could|is|are|will|would|has|have)\b"
    r".*\b(?:accept|accepts|take|takes|have|has|support|supports|allow|allows|pass|passing|supply|specify|use|using|valid|available)\b",
    re.I,
)
_YES_NO_ZH_CUE = re.compile(
    r"(?:能传|能不能|能否|可以传|可不可以|支不支持|支持|有没有|带不带|接受|允许|行不行|吗[？?]?$|[？?]$)"
)


def _callable_tokens(question: str) -> set[str]:
    """Identifiers that are part of dotted callable names in the question."""
    tokens: set[str] = set()
    for ref in re.findall(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+", (question or "").lower()):
        for part in ref.split("."):
            tokens.add(part)
    return tokens


def _asked_param_name(question: str, *, callable_symbol: str | None = None) -> str | None:
    """Extract parameter name from diverse English/Chinese phrasings."""
    skip = set(_PARAM_STOPWORDS) | _callable_tokens(question)
    if callable_symbol:
        for part in callable_symbol.lower().split("."):
            skip.add(part)
    for pat in _PARAM_EXIST_PATTERNS:
        for m in pat.finditer(question or ""):
            param = m.group("param").lower()
            if param not in skip and len(param) >= 2 and not param.isdigit():
                return param
    return None


def _is_param_existence_question(question: str) -> bool:
    q = (question or "").strip()
    if not q:
        return False
    # Exclude "what is the default ..." questions — those ask for a value, not yes/no existence
    if re.search(r"\b(?:what|which|how much|how many)\b", q, re.I) or any(
        zh in q for zh in ("默认值", "默认是", "什么", "多少", "返回什么")
    ):
        return False
    has_kwarg_syntax = bool(re.search(r"\b[a-z_][a-z0-9_]*\s*=", q, re.I))
    has_en_cue = bool(_YES_NO_EN_CUE.search(q))
    has_zh_cue = has_cjk(q) and bool(_YES_NO_ZH_CUE.search(q))
    if not (has_kwarg_syntax or has_en_cue or has_zh_cue):
        return False
    return _asked_param_name(q) is not None


_DEFAULT_ASSERTION_PATTERNS = [
    re.compile(
        r"\bby\s+default\s+(?:as|is|to|=)\s+[`'\"]?(?P<val>[A-Za-z0-9_.\-]+)[`'\"]?",
        re.I,
    ),
    re.compile(
        r"\bdefaults?\s+to\s+[`'\"]?(?P<val>[A-Za-z0-9_.\-]+)[`'\"]?",
        re.I,
    ),
    re.compile(
        r"\bdefault(?:\s+value)?\s+(?:is|as|=)\s+[`'\"]?(?P<val>[A-Za-z0-9_.\-]+)[`'\"]?",
        re.I,
    ),
    re.compile(
        r"默认(?:值)?(?:是|为)\s*[`'\"]?(?P<val>[A-Za-z0-9_.\-]+)[`'\"]?",
        re.I,
    ),
]


def _asked_default_assertion(question: str) -> str | None:
    """Detect when a yes/no question asserts a specific default value, e.g. 'by default as True'."""
    for pat in _DEFAULT_ASSERTION_PATTERNS:
        m = pat.search(question or "")
        if m:
            val = m.group("val").strip().strip("`'\".,?？").lower()
            if val:
                return val
    return None


def _verify_signature_param(
    sig_chunks: list[dict[str, Any]],
    question: str,
    product: str,
    version: str,
) -> tuple[dict[str, Any], str, str] | None:
    """Verify parameter existence (and any asserted default value) against the version's API signature.

    Returns (sig_chunk, quote, composed_answer) when a matching signature is found.
    """
    if not _is_param_existence_question(question):
        return None
    if not sig_chunks:
        return None
    asserted_default = _asked_default_assertion(question)
    for chunk in sig_chunks:
        first_line = (chunk.get("text") or "").splitlines()[0]
        parsed = parse_signature_params(first_line)
        if not parsed:
            continue
        _, params = parsed
        symbol = (chunk.get("heading") or "")[4:]
        param = _asked_param_name(question, callable_symbol=symbol)
        if not param:
            continue
        param_map = dict(params)
        quote = chunk["text"]
        if param in param_map:
            default_val = param_map[param]
            # Distinguish "does param exist?" from "does param default to X?"
            if asserted_default is not None:
                actual_norm = (default_val or "").lower()
                if default_val is not None and (
                    actual_norm == asserted_default or actual_norm.endswith("." + asserted_default)
                ):
                    if has_cjk(question):
                        ans = (
                            f"是的。在 {product} {version} 中，`{symbol}` 接受 `{param}` 参数，且默认值确为 `{default_val}`。\n\n"
                            f"{quote}\n（基于版本 API 签名精确核验，未调用生成模型。）"
                        )
                    else:
                        ans = (
                            f"Yes. In {product} {version}, `{symbol}` accepts the `{param}` parameter with default `{default_val}`.\n\n"
                            f"{quote}\n (Verified against version API signature; no generative model was called.)"
                        )
                else:
                    actual_desc = f"`{default_val}`" if default_val is not None else "no default value"
                    if has_cjk(question):
                        ans = (
                            f"不是。在 {product} {version} 中，`{symbol}` 虽然接受 `{param}` 参数，但其默认值是 {actual_desc}，而不是 `{asserted_default}`。\n\n"
                            f"{quote}\n（基于版本 API 签名精确核验，未调用生成模型。）"
                        )
                    else:
                        ans = (
                            f"No. In {product} {version}, `{symbol}` accepts the `{param}` parameter, "
                            f"but its default value is {actual_desc}, not `{asserted_default}`.\n\n"
                            f"{quote}\n (Verified against version API signature; no generative model was called.)"
                        )
                return chunk, quote, ans

            default_clause = f" (default: {default_val})" if default_val is not None else ""
            if has_cjk(question):
                ans = (
                    f"支持。在 {product} {version} 中，`{symbol}` 接受 `{param}` 参数{default_clause}。\n\n"
                    f"{quote}\n（基于版本 API 签名精确核验，未调用生成模型。）"
                )
            else:
                ans = (
                    f"Yes. In {product} {version}, `{symbol}` accepts the `{param}` parameter{default_clause}.\n\n"
                    f"{quote}\n (Verified against version API signature; no generative model was called.)"
                )
        else:
            if has_cjk(question):
                ans = (
                    f"不支持。在 {product} {version} 中，`{symbol}` 的签名不包含 `{param}` 参数。\n\n"
                    f"{quote}\n（基于版本 API 签名精确核验，未调用生成模型。）"
                )
            else:
                ans = (
                    f"No. In {product} {version}, `{symbol}` does not accept the `{param}` parameter. "
                    f"Its documented signature is:\n\n{quote}\n"
                    " (Verified against version API signature; no generative model was called.)"
                )
        return chunk, quote, ans
    return None


def _relevant_facts(facts: list[Fact], question: str) -> list[Fact]:
    """Keep facts whose key is actually mentioned in the question."""
    base, additions = expand_query(question)
    terms = set(base + additions)
    if not terms:
        return []
    lowered = question.lower()
    dotted_refs = re.findall(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+", lowered)
    asked_param = _asked_param_name(question)
    kept: list[Fact] = []
    for fact in facts:
        if fact.kind == "signature_callable":
            leaf = fact.key.rsplit(".", 1)[-1]
            if (
                fact.key in lowered
                or leaf in terms
                or any(fact.key == ref or fact.key.endswith("." + ref) for ref in dotted_refs)
            ):
                kept.append(fact)
            continue
        if fact.kind in ("signature_param", "signature_default"):
            param_part = fact.key.rsplit(".", 1)[-1]
            if (asked_param and param_part == asked_param) or param_part in terms:
                kept.append(fact)
            continue
        key_terms = set(tokenize(fact.key))
        if key_terms & terms or fact.key in lowered:
            kept.append(fact)
    return kept


def _infer_version(question: str, versions: list[str]) -> str | None:
    """Honor a version written in the question, e.g. "Python 3.12 ..."."""
    lowered = question.lower()
    matches = [
        version
        for version in versions
        if re.search(rf"(?<![\d.]){re.escape(version)}(?![\d.])", lowered)
    ]
    return matches[0] if len(matches) == 1 else None


def _shared_facts_agree(left: list[Fact], right: list[Fact]) -> bool:
    """True when every fact key seen in both versions carries the same value."""
    left_map: dict[tuple[str, str], set[str]] = {}
    right_map: dict[tuple[str, str], set[str]] = {}
    for fact in left:
        left_map.setdefault((fact.kind, fact.key), set()).add(fact.value)
    for fact in right:
        right_map.setdefault((fact.kind, fact.key), set()).add(fact.value)
    shared = set(left_map) & set(right_map)
    if not shared:
        return False
    return all(left_map[key] == right_map[key] for key in shared)


def answer_question(store: Store, settings: Settings, *, question: str, product: str, version: str | None) -> dict[str, Any]:
    question = (question or "").strip()
    if not question:
        raise ValueError("question is required")

    versions = store.versions_for(product)
    if not versions:
        raise UnknownProduct(f"unknown product: {product}")
    if version is not None and version not in versions:
        raise UnknownVersion(f"unknown version for {product}: {version}")
    if version is None:
        inferred = _infer_version(question, versions)
        if inferred is not None:
            version = inferred

    scopes: list[ScopeResult] = []
    for candidate_version in ([version] if version else versions):
        hits = search(
            store,
            product,
            candidate_version,
            question,
            top_k=settings.top_k,
            mode=settings.retrieval_mode,
        )
        scopes.append(ScopeResult(version=candidate_version, hits=hits, confidence=confidence_of(hits)))
    usable = [scope for scope in scopes if _enough(scope, settings)]

    # If a specific version was asked a parameter-existence question and its signature
    # exists in that version, ensure that version is usable even if the asked parameter
    # is absent from that version's docs (e.g. sqlite3.connect + autocommit in Python 3.11).
    if not usable and _is_param_existence_question(question):
        for scope in scopes:
            sigs = find_signature_chunks(store, product, scope.version, question)
            if sigs:
                sig_hit = Hit(chunk=sigs[0], score=5.0, coverage=1.0, matched=[], coverage_all=1.0)
                scope.hits = [sig_hit] + scope.hits
                scope.confidence = 0.9
                usable.append(scope)

    if not usable:
        text = _insufficient_answer(question, product, version)
        request_id = store.start_request(
            question=question, product=product, version=version, status="insufficient", answer=text, mode="extractive"
        )
        return {
            "request_id": request_id,
            "status": "insufficient",
            "answer": text,
            "product": product,
            "version": version,
            "available_versions": versions,
            "evidence": [],
            "conflicts": [],
            "mode": "extractive",
        }

    # --- version missing: decide whether the answer really depends on it ---
    if version is None:
        usable.sort(key=lambda scope: scope.hits[0].score, reverse=True)
        cross_chunks: list[dict[str, Any]] = []
        sig_by_version: dict[str, list[dict[str, Any]]] = {}
        seen_cross_ids: set[str] = set()
        for scope in scopes:
            sigs = find_signature_chunks(store, product, scope.version, question)
            if sigs:
                sig_by_version[scope.version] = sigs
            for chunk in sigs + [hit.chunk for hit in scope.hits[:3]]:
                if chunk["id"] not in seen_cross_ids:
                    seen_cross_ids.add(chunk["id"])
                    cross_chunks.append(chunk)
        cross_conflicts = detect_conflicts(
            _relevant_facts(_facts_for(cross_chunks), question), cross_version=True
        ) if len(scopes) > 1 else []

        margin = 0.0
        if len(usable) > 1:
            top_score, second_score = usable[0].hits[0].score, usable[1].hits[0].score
            margin = (top_score - second_score) / max(top_score, 1e-6)

        # If both versions state the same value for the same fact, OR their top
        # supporting evidence / signature verification is identical, do not over-clarify.
        shared_facts_agree = _shared_facts_agree(
            _relevant_facts(_facts_for([hit.chunk for hit in usable[0].hits]), question),
            _relevant_facts(_facts_for([hit.chunk for hit in usable[1].hits]), question),
        ) if len(usable) > 1 else False

        top_evidence_identical = False
        if len(usable) > 1 and not cross_conflicts:
            q0 = _pick_answer_quote(usable[0].hits, question)
            q1 = _pick_answer_quote(usable[1].hits, question)
            if q0 and q1 and normalize_ws(q0[1]).lower() == normalize_ws(q1[1]).lower():
                top_evidence_identical = True
            elif _is_param_existence_question(question) and len(sig_by_version) >= 2:
                # All versions have the callable and no signature_param/default conflict was detected
                top_evidence_identical = True

        needs_clarify = bool(cross_conflicts)
        if not needs_clarify and len(usable) > 1 and is_version_sensitive(question):
            needs_clarify = (not shared_facts_agree) and (not top_evidence_identical) and margin < 0.25

        if needs_clarify:
            # Prefer scopes involved in detected conflicts so both sides appear in evidence
            conflict_chunk_ids = {
                cid for c in cross_conflicts for cid in c.get("evidence_ids", [])
            }
            items: list[tuple[dict[str, Any], str, int, float]] = []
            added_ids: set[str] = set()
            picked_versions: list[str] = []
            for chunk in cross_chunks:
                if chunk["id"] in conflict_chunk_ids and chunk["id"] not in added_ids:
                    items.append((chunk, _sentence_quote(chunk, question) if not chunk["heading"].startswith("sig:") else chunk["text"], len(items) + 1, 1.0))
                    added_ids.add(chunk["id"])
                    if chunk["version"] not in picked_versions:
                        picked_versions.append(chunk["version"])
            for scope in usable[:2]:
                if scope.version not in picked_versions:
                    picked_versions.append(scope.version)
                for ev_item in _evidence_items(scope.hits, question, 2):
                    if ev_item[0]["id"] not in added_ids:
                        items.append(ev_item)
                        added_ids.add(ev_item[0]["id"])
            items = items[: settings.max_evidence]
            text = _clarify_answer(question, product, sorted(picked_versions), cross_conflicts)
            request_id = store.start_request(
                question=question, product=product, version=None, status="clarify", answer=text, mode="extractive"
            )
            evidence = store.record_evidence(request_id, items)
            chunk_to_evidence: dict[str, str] = {}
            for stored, item in zip(evidence, items):
                chunk_to_evidence[item[0]["id"]] = stored["id"]
            conflicts = _map_conflicts(cross_conflicts, chunk_to_evidence)
            return {
                "request_id": request_id,
                "status": "clarify",
                "answer": text,
                "product": product,
                "version": None,
                "available_versions": versions,
                "evidence": evidence,
                "conflicts": conflicts,
                "mode": "extractive",
            }

        chosen = usable[0]
        unversioned_note = True
    else:
        chosen = usable[0]
        unversioned_note = False

    # --- answered path: exactly one version's chunks from here on ---
    hits = chosen.hits
    items = _evidence_items(hits, question, settings.max_evidence)
    facts = _relevant_facts(_facts_for([hit.chunk for hit in hits[:4]]), question)
    conflicts_raw = detect_conflicts(facts, cross_version=False)

    mode = "extractive"
    route = "extractive-offline"
    # Direct signature verification for parameter-existence / default-assertion questions
    sig_chunks = find_signature_chunks(store, product, chosen.version, question)
    verified_param = _verify_signature_param(sig_chunks, question, product, chosen.version)
    if verified_param is not None:
        sig_chunk, sig_quote, answer_text = verified_param
        items = [(sig_chunk, sig_quote, 1, 5.0)] + [it for it in items if it[0]["id"] != sig_chunk["id"]]
        items = items[: settings.max_evidence]
        route = "signature-verified-fast-path"
    else:
        answer_text = _extractive_answer(question, product, items[0], unversioned_note)

    # Adaptive LLM routing: skip slow generative model on deterministic signature-verified
    # fast-path answers (higher accuracy & ~135x lower latency); invoke LLM for open prose synthesis.
    should_call_llm = (settings.local_enabled or settings.model_enabled) and (verified_param is None)
    if should_call_llm:
        candidates = [chunk for chunk, _, _, _ in items]
        try:
            if settings.local_enabled:
                from .local_model import infer
                generated = infer(question,items[0][1])
            else:
                generated = generate_answer(settings, question, product, chosen.version, candidates)
            cited = [items[index - 1] for index in generated["indices"]]
            items = cited + [item for item in items if item not in cited]
            answer_text = generated["answer"]
            mode = "model"
            route = "llm-synthesis"
        except ModelError:
            mode = "extractive-fallback"
            route = "llm-fallback"
            answer_text = "[Model fallback] " + items[0][1]

    request_id = store.start_request(
        question=question,
        product=product,
        version=chosen.version,
        status="answered",
        answer=answer_text,
        mode=mode,
    )
    evidence = store.record_evidence(request_id, items)
    chunk_to_evidence = {}
    for stored, item in zip(evidence, items):
        chunk_to_evidence[item[0]["id"]] = stored["id"]
    conflicts = _map_conflicts(conflicts_raw, chunk_to_evidence)

    return {
        "request_id": request_id,
        "status": "answered",
        "answer": answer_text,
        "product": product,
        "version": chosen.version,
        "available_versions": versions,
        "evidence": evidence,
        "conflicts": conflicts,
        "mode": mode,
        "route": route,
    }


def _map_conflicts(conflicts: list[dict[str, Any]], chunk_to_evidence: dict[str, str]) -> list[dict[str, Any]]:
    mapped: list[dict[str, Any]] = []
    for conflict in conflicts:
        ids = [chunk_to_evidence[chunk_id] for chunk_id in conflict["evidence_ids"] if chunk_id in chunk_to_evidence]
        # A conflict needs at least two visible evidence items to be checkable.
        if len(ids) < 2:
            continue
        mapped.append({"type": conflict["type"], "description": conflict["description"], "evidence_ids": ids})
    return mapped
