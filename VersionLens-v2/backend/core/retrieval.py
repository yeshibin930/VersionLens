"""Version-scoped Hybrid Retrieval (Inverted-Index BM25 + Hashed Subword Vector + RRF).

Design highlights:
- Strict version isolation: every lookup operates on a single (product, version)
  scope from ``Store.chunks_in_scope``; no cross-version widening ever occurs.
- Incremental scope index cache: pre-tokenizes chunks, builds an inverted index
  (postings list) and L2-normalized character n-gram + token dense vectors per
  (db_path, product, version, scope_signature), automatically invalidating when
  documents are added or removed.
- Three selectable modes for ablation benchmarking:
  * ``bm25``   — Okapi BM25 over inverted index + bigram proximity bonus
  * ``vector`` — 256-dim hashed character 3/4-gram + token cosine similarity
  * ``hybrid`` — Reciprocal Rank Fusion (RRF) of BM25 and Vector rankings
"""

from __future__ import annotations

import hashlib
import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .db import Store
from .textutil import expand_query, normalize_ws, tokenize

_CJK_TOKEN = re.compile(r"^[\u4e00-\u9fff]+$")
_PARAM_QUESTION_CUES = {
    "parameter", "parameters", "param", "params", "argument", "arguments",
    "accept", "accepts", "take", "takes", "signature", "keyword", "kwarg",
    "pass", "passing", "supply", "specify",
    "参数", "接受", "签名", "能传", "可以传", "支不支持", "有没有",
}

# Query terms that describe the same concept. Coverage is counted per concept,
# so "Is distutils supported?" can be supported by "deprecated"/"removed".
_CONCEPTS = {
    "support": "support_status",
    "supported": "support_status",
    "unsupported": "support_status",
    "available": "support_status",
    "removed": "support_status",
    "remove": "support_status",
    "deprecated": "support_status",
    "default": "default_value",
    "defaults": "default_value",
    "configure": "configuration",
    "configured": "configuration",
    "configuration": "configuration",
    "config": "configuration",
}

_VEC_DIM = 256
_RRF_K = 60


def _concept(term: str) -> str:
    return _CONCEPTS.get(term, term)


@dataclass
class Hit:
    chunk: dict[str, Any]
    score: float
    coverage: float
    matched: list[str]
    coverage_all: float = 0.0
    bm25_score: float = 0.0
    vector_score: float = 0.0


def _hash_bucket(feature: str) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=4).digest()
    val = int.from_bytes(digest, "little")
    bucket = val % _VEC_DIM
    sign = 1.0 if ((val >> 8) & 1) == 0 else -1.0
    return bucket, sign


def _embed_text(tokens: list[str]) -> dict[int, float]:
    """Deterministic L2-normalized sparse-represented 256-dim subword+token vector."""
    if not tokens:
        return {}
    vec: dict[int, float] = {}
    counts = Counter(tokens)
    for tok, tf in counts.items():
        weight = 1.0 + math.log(tf)
        b, s = _hash_bucket("t:" + tok)
        vec[b] = vec.get(b, 0.0) + s * weight * 1.4
        # Character 3-grams and 4-grams capture morphological & identifier similarity
        if len(tok) >= 4 and not _CJK_TOKEN.match(tok):
            padded = f"<{tok}>"
            for n in (3, 4):
                for i in range(len(padded) - n + 1):
                    gb, gs = _hash_bucket(f"g{n}:" + padded[i : i + n])
                    vec[gb] = vec.get(gb, 0.0) + gs * weight * 0.35
    norm = math.sqrt(sum(v * v for v in vec.values()))
    if norm <= 0:
        return {}
    inv = 1.0 / norm
    return {k: v * inv for k, v in vec.items() if abs(v * inv) > 1e-6}


def _cosine(a: dict[int, float], b: dict[int, float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b[k] for k, v in a.items() if k in b)


@dataclass
class _ScopeIndex:
    chunks: list[dict[str, Any]]
    prose_indices: list[int]
    api_indices: list[int]
    sig_indices: list[int]
    doc_tokens: list[list[str]]
    doc_token_sets: list[set[str]]
    doc_concepts: list[set[str]]
    doc_lens: list[int]
    avg_len: float
    doc_freq: dict[str, int]
    postings: dict[str, list[tuple[int, int]]]
    vectors: list[dict[int, float]]
    joined_texts: list[str]
    # Fast lookup from lowercase symbol id -> chunk index for sig: chunks
    sig_by_symbol: dict[str, int] = field(default_factory=dict)


_INDEX_CACHE: dict[tuple[str, str, str, tuple[int, str]], _ScopeIndex] = {}
_CACHE_LOCK = threading.Lock()
_MAX_CACHE_ENTRIES = 64


def clear_index_cache() -> None:
    with _CACHE_LOCK:
        _INDEX_CACHE.clear()


def _build_index(chunks: list[dict[str, Any]]) -> _ScopeIndex:
    prose_indices: list[int] = []
    api_indices: list[int] = []
    sig_indices: list[int] = []
    sig_by_symbol: dict[str, int] = {}

    doc_tokens: list[list[str]] = []
    doc_token_sets: list[set[str]] = []
    doc_concepts: list[set[str]] = []
    doc_lens: list[int] = []
    doc_freq: Counter[str] = Counter()
    postings: dict[str, list[tuple[int, int]]] = {}
    vectors: list[dict[int, float]] = []
    joined_texts: list[str] = []

    for idx, doc in enumerate(chunks):
        heading = doc.get("heading") or ""
        if heading.startswith("api:"):
            api_indices.append(idx)
        elif heading.startswith("sig:"):
            sig_indices.append(idx)
            sig_by_symbol[heading[4:].strip().lower()] = idx
        else:
            prose_indices.append(idx)

        tokens = tokenize(doc["text"])
        heading_tokens = tokenize(heading)
        title_tokens = tokenize(doc.get("title", ""))
        # Headings and document titles carry module/section context (critical for multi-doc corpora).
        all_tokens = tokens + heading_tokens + title_tokens
        doc_tokens.append(all_tokens)
        tset = set(all_tokens)
        doc_token_sets.append(tset)
        doc_concepts.append({_concept(t) for t in tset})
        doc_lens.append(len(all_tokens) or 1)
        joined_texts.append(" " + " ".join(all_tokens) + " ")

        counts = Counter(all_tokens)
        for term, tf in counts.items():
            doc_freq[term] += 1
            postings.setdefault(term, []).append((idx, tf))
        vectors.append(_embed_text(all_tokens))

    n = len(chunks)
    avg_len = (sum(doc_lens) / n) if n else 1.0
    return _ScopeIndex(
        chunks=chunks,
        prose_indices=prose_indices,
        api_indices=api_indices,
        sig_indices=sig_indices,
        doc_tokens=doc_tokens,
        doc_token_sets=doc_token_sets,
        doc_concepts=doc_concepts,
        doc_lens=doc_lens,
        avg_len=avg_len,
        doc_freq=dict(doc_freq),
        postings=postings,
        vectors=vectors,
        joined_texts=joined_texts,
        sig_by_symbol=sig_by_symbol,
    )


def _get_index(store: Store, product: str, version: str) -> _ScopeIndex | None:
    # If chunks_in_scope is monkeypatched (e.g. Arm A pooled baseline), bypass cache.
    is_unpatched = getattr(store.chunks_in_scope, "__func__", None) is Store.chunks_in_scope
    if not is_unpatched:
        chunks = store.chunks_in_scope(product, version)
        return _build_index(chunks) if chunks else None

    sig = store.scope_signature(product, version)
    key = (store.db_path, product, version, sig)
    with _CACHE_LOCK:
        cached = _INDEX_CACHE.get(key)
        if cached is not None:
            return cached

    chunks = store.chunks_in_scope(product, version)
    if not chunks:
        return None
    built = _build_index(chunks)
    with _CACHE_LOCK:
        if len(_INDEX_CACHE) >= _MAX_CACHE_ENTRIES:
            _INDEX_CACHE.clear()
        _INDEX_CACHE[key] = built
    return built


def _bm25_for_subset(index: _ScopeIndex, allowed: set[int], query_terms: list[str]) -> tuple[dict[int, float], dict[str, int]]:
    n = len(allowed)
    if n == 0:
        return {}, {}
    avg_len = sum(index.doc_lens[i] for i in allowed) / n
    k1, b = 1.5, 0.75

    # Compute subset df only for query terms via postings (fast even for large corpora).
    sub_df: dict[str, int] = {}
    term_postings: dict[str, list[tuple[int, int]]] = {}
    for term in query_terms:
        plist = [item for item in index.postings.get(term, ()) if item[0] in allowed]
        if plist:
            sub_df[term] = len(plist)
            term_postings[term] = plist

    scores: dict[int, float] = {}
    for term, plist in term_postings.items():
        df = sub_df[term]
        idf = math.log(1.0 + (n - df + 0.5) / (df + 0.5))
        for doc_idx, tf in plist:
            length = index.doc_lens[doc_idx]
            contrib = idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * length / (avg_len or 1.0)))
            scores[doc_idx] = scores.get(doc_idx, 0.0) + contrib

    # Small bonus when two query words appear next to each other.
    bigrams = [f" {left} {right} " for left, right in zip(query_terms, query_terms[1:])]
    if bigrams:
        for doc_idx in list(scores):
            joined = index.joined_texts[doc_idx]
            bonus = sum(0.35 for bg in bigrams if bg in joined)
            if bonus:
                scores[doc_idx] += bonus

    return scores, sub_df


def _vector_for_subset(index: _ScopeIndex, allowed: set[int], query_terms: list[str]) -> dict[int, float]:
    q_vec = _embed_text(query_terms)
    if not q_vec:
        return {}
    scores: dict[int, float] = {}
    for doc_idx in allowed:
        sim = _cosine(q_vec, index.vectors[doc_idx])
        if sim > 0.05:
            scores[doc_idx] = sim
    return scores


def find_signature_chunks(store: Store, product: str, version: str, question: str) -> list[dict[str, Any]]:
    """Find exact 'sig:<symbol>' chunks whose callable name appears in the question."""
    index = _get_index(store, product, version)
    if not index or not index.sig_indices:
        return []
    lowered = (question or "").lower()
    dotted = re.findall(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+", lowered)
    words = set(re.findall(r"[a-z_][a-z0-9_]*", lowered))
    matched_indices: list[int] = []
    seen: set[int] = set()

    # 1. Exact or suffix dotted match (e.g. "sqlite3.connect", "Path.glob", "numpy.array", "asyncio.run")
    for ref in dotted:
        for symbol, idx in index.sig_by_symbol.items():
            if symbol == ref or symbol.endswith("." + ref):
                if idx not in seen:
                    seen.add(idx)
                    matched_indices.append(idx)

    # 2. If no dotted match, check unambiguous leaf method/function match (e.g. "iterdump", "connect")
    if not matched_indices:
        for symbol, idx in index.sig_by_symbol.items():
            leaf = symbol.rsplit(".", 1)[-1]
            if len(leaf) >= 4 and leaf in words:
                # Require either module prefix or unique leaf match
                prefix = symbol.split(".", 1)[0]
                if prefix in words:
                    if idx not in seen:
                        seen.add(idx)
                        matched_indices.append(idx)

    return [index.chunks[i] for i in matched_indices]


def search(
    store: Store,
    product: str,
    version: str,
    question: str,
    top_k: int = 6,
    *,
    mode: str = "hybrid",
) -> list[Hit]:
    """Score chunks from exactly one product+version using BM25, Vector, or Hybrid RRF."""
    index = _get_index(store, product, version)
    if not index:
        return []

    base_terms, additions = expand_query(question)
    query_terms = list(dict.fromkeys(base_terms + additions))
    if not query_terms:
        return []

    lowered = (question or "").lower()
    words = set(re.findall(r"\w+", lowered))
    asks_param = (
        bool(words & _PARAM_QUESTION_CUES)
        or bool(re.search(r"\b[a-z_][a-z0-9_]*\s*=", lowered))
        or any(zh in (question or "") for zh in ("参数", "接受", "签名", "能传", "可以传", "支不支持", "有没有"))
    )
    dotted_refs = re.findall(r"[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+", lowered)

    # Short-circuit to a single api:<id> definition ONLY when the user is NOT asking
    # about a parameter/signature of another callable (fixes the sqlite3.connect/autocommit bug)
    # and the leaf is a specific API name (not a generic English word like "rows" or "time").
    _generic_api_leaves = {
        "name", "open", "read", "write", "close", "copy", "time", "date", "year",
        "month", "day", "hour", "minute", "second", "value", "default", "error",
        "path", "file", "mode", "type", "size", "data", "text", "rows", "more",
        "none", "true", "false", "list", "dict", "set", "get", "run", "wait",
        "return", "returns", "available", "when", "check", "same", "thread",
    }
    definitions = [
        idx
        for idx in index.api_indices
        if (leaf := index.chunks[idx]["heading"].split(".")[-1].lower()) in words
        and leaf not in _generic_api_leaves
        and len(leaf) >= 4
    ]
    if len(definitions) == 1 and not asks_param:
        # Ensure we don't hijack a question explicitly naming a different dotted symbol
        api_sym = index.chunks[definitions[0]]["heading"][4:].lower()
        if not dotted_refs or any(api_sym == ref or api_sym.endswith("." + ref) for ref in dotted_refs):
            allowed = set(definitions)
        else:
            allowed = set(index.prose_indices) | set(index.sig_indices)
    else:
        allowed = set(index.prose_indices) | set(index.sig_indices)

    if not allowed:
        return []

    mode_norm = (mode or "hybrid").strip().lower()
    bm25_scores, sub_df = _bm25_for_subset(index, allowed, query_terms)
    vec_scores = _vector_for_subset(index, allowed, query_terms) if mode_norm in ("vector", "hybrid") else {}

    resolvable = [term for term in query_terms if sub_df.get(term, 0) > 0]
    concept_terms = list(dict.fromkeys(_concept(term) for term in query_terms if not _CJK_TOKEN.match(term)))
    if not concept_terms:
        concept_terms = list(dict.fromkeys(_concept(term) for term in query_terms))

    # Build candidate set & fused ranking
    if mode_norm == "bm25":
        candidate_ids = sorted(bm25_scores.keys(), key=lambda i: bm25_scores[i], reverse=True)
    elif mode_norm == "vector":
        candidate_ids = sorted(vec_scores.keys(), key=lambda i: vec_scores[i], reverse=True)
    else:
        # Hybrid: Reciprocal Rank Fusion over BM25 and Vector rankings
        bm25_rank = {
            doc_idx: rank
            for rank, doc_idx in enumerate(
                sorted(bm25_scores.keys(), key=lambda i: bm25_scores[i], reverse=True), start=1
            )
        }
        vec_rank = {
            doc_idx: rank
            for rank, doc_idx in enumerate(
                sorted(vec_scores.keys(), key=lambda i: vec_scores[i], reverse=True), start=1
            )
        }
        # Only admit vector-only candidates with strong cosine similarity so out-of-domain queries stay refused
        pool = set(bm25_rank.keys()) | {i for i, sim in vec_scores.items() if sim >= 0.42}
        rrf_scores: dict[int, float] = {}
        for doc_idx in pool:
            r_b = 0.78 / (_RRF_K + bm25_rank[doc_idx]) if doc_idx in bm25_rank else 0.0
            r_v = 0.22 / (_RRF_K + vec_rank[doc_idx]) if doc_idx in vec_rank else 0.0
            rrf_scores[doc_idx] = r_b + r_v
        candidate_ids = sorted(pool, key=lambda i: (rrf_scores[i], bm25_scores.get(i, 0.0)), reverse=True)

    hits: list[Hit] = []
    for doc_idx in candidate_ids[: max(top_k * 5, 30)]:
        b_score = bm25_scores.get(doc_idx, 0.0)
        v_score = vec_scores.get(doc_idx, 0.0)
        if mode_norm == "bm25":
            final_score = b_score
        elif mode_norm == "vector":
            final_score = v_score * 8.0
        else:
            # Preserve BM25-comparable magnitude while boosting semantically aligned chunks
            final_score = b_score + (0.8 * v_score if b_score > 0 else v_score * 2.5)
        if final_score <= 0:
            continue

        chunk_terms = index.doc_token_sets[doc_idx]
        matched = [term for term in resolvable if term in chunk_terms]
        coverage = (len(matched) / len(resolvable)) if resolvable else 0.0
        chunk_concepts = index.doc_concepts[doc_idx]
        matched_concepts = [term for term in concept_terms if term in chunk_concepts]
        coverage_all = (len(matched_concepts) / len(concept_terms)) if concept_terms else 0.0
        # For vector-only mode, allow cosine similarity to contribute to coverage if lexical terms didn't match
        if mode_norm == "vector" and coverage_all < v_score:
            coverage_all = round(v_score, 4)

        hits.append(
            Hit(
                chunk=index.chunks[doc_idx],
                score=final_score,
                coverage=coverage,
                matched=matched,
                coverage_all=coverage_all,
                bm25_score=round(b_score, 4),
                vector_score=round(v_score, 4),
            )
        )

    # Drop near-duplicate text (same paragraph captured twice by the parser).
    deduped: list[Hit] = []
    seen: list[str] = []
    for hit in hits:
        fingerprint = normalize_ws(hit.chunk["text"])[:180]
        if any(fingerprint == other for other in seen):
            continue
        seen.append(fingerprint)
        deduped.append(hit)
        if len(deduped) >= top_k:
            break
    return deduped


def confidence_of(hits: list[Hit]) -> float:
    if not hits:
        return 0.0
    best = hits[0]
    # Concept coverage dominates; score adds a little weight for rare-term matches.
    coverage = best.coverage_all if best.coverage_all else best.coverage
    # On multi-thousand-chunk corpora, a single incidental word match (coverage < 0.45)
    # should not pass the confidence bar unless the lexical/semantic match is very strong.
    if coverage < 0.45 and best.score < 8.0:
        return round(min(0.38, 0.75 * coverage + 0.15 * (best.score / (best.score + 4.0))), 4)
    return round(min(1.0, 0.75 * coverage + 0.25 * (best.score / (best.score + 4.0))), 4)
