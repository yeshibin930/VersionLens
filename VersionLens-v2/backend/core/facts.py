"""Structured fact extractor and cross-version conflict detector.

Covers five explicit, verifiable fact types:
1. numeric           — numeric defaults & limits with unit normalization
2. config            — configuration/option/setting defaults
3. support           — module/API lifecycle (supported, deprecated, removed)
4. signature_param   — API parameter presence/absence (including asymmetric addition/removal)
5. signature_default — API parameter default values parsed from callable signatures

Every reported conflict points at concrete evidence chunk IDs from the stored
documents so all claims remain auditable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

from .textutil import GLOSSARY, normalize_ws, split_sentences

_GENERIC_KEYS = {
    "it", "this", "that", "there", "which", "what", "python", "version",
    "document", "documentation", "module", "function", "method", "value",
    "example", "note", "warning", "deprecated", "removed", "supported",
    "available", "default", "following", "see", "also", "however", "when",
    "the", "a", "an", "you", "we", "they",
}

_NUMERIC_PATTERNS = [
    re.compile(
        r"(?P<key>[A-Za-z][A-Za-z0-9_.\- ]{1,40}?)\s+(?:defaults? to|has a default(?: value)? of|default value is)\s+"
        r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>seconds?|secs?|ms|milliseconds?|minutes?|bytes?|kb|mb|gb|%)?",
        re.I,
    ),
    re.compile(
        r"\bdefault\s+(?P<key>[A-Za-z][A-Za-z0-9_.\-]{1,30})\s*(?:=|:|is)?\s*"
        r"(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>seconds?|secs?|ms|minutes?|bytes?|kb|mb|gb|%)?",
        re.I,
    ),
    re.compile(
        r"(?P<key>[A-Za-z][A-Za-z0-9_.]{1,40})\s*(?:=|:)\s*(?P<value>\d+(?:\.\d+)?)\s*"
        r"(?P<unit>seconds?|secs?|ms|milliseconds?|minutes?|bytes?|kb|mb|gb|%)",
        re.I,
    ),
    re.compile(
        r"(?P<key>[a-z][a-z0-9_]{2,30})\s*=\s*(?P<value>\d+(?:\.\d+)?)\b(?=\s*[,)\n])",
        re.I,
    ),
]

_CONFIG_PATTERNS = [
    re.compile(r"(?P<key>--[a-z][a-z0-9\-]{1,30})(?:\s+|=)(?P<value>[\w.\-]+)", re.I),
    re.compile(
        r"\b(?:option|parameter|setting|flag|attribute)\s+[`'\"]?(?P<key>[a-z][a-z0-9_.\-]{1,30})[`'\"]?"
        r"[^.]{0,50}?(?:defaults? to|is set to|is)\s+[`'\"]?(?P<value>[\w.\-]+)",
        re.I,
    ),
]

_SUPPORT_PATTERNS = [
    re.compile(
        r"(?P<key>[A-Za-z][A-Za-z0-9_.]{1,40})\s+(?:is|are|was|were|has been|have been)\s+"
        r"(?P<value>not supported|no longer supported|no longer available|no longer part of|unsupported|removed|deprecated|discontinued|supported|available)",
        re.I,
    ),
    re.compile(
        r"(?P<key>[A-Za-z][A-Za-z0-9_.]{1,40})?\s+(?:was|is|has been)?\s*removed\s+in\s+(?:Python\s+)?\d+\.\d+",
        re.I,
    ),
    re.compile(
        r"(?:the\s+)?(?P<key>[A-Za-z][A-Za-z0-9_. ]{1,40}?)\s+(?:was|is|has been)\s+"
        r"(?P<value>removed|deprecated|discontinued)",
        re.I,
    ),
    re.compile(
        r"\b(?P<value>deprecated)\s+since\s+version\s+\d+\.\d+",
        re.I,
    ),
    re.compile(
        r"\b(?P<value>removed)\s+in\s+(?:version|Python|Django|NumPy)\s+\d+\.\d+",
        re.I,
    ),
]

_SIGNATURE_LINE = re.compile(
    r"(?:Signature:\s*)?(?:class\s+|async\s+|classmethod\s+|staticmethod\s+)?"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_.]*)\s*\((?P<params>[^)]*)\)"
)

_SUPPORT_NORMAL = {
    "not supported": "unsupported",
    "no longer supported": "unsupported",
    "no longer available": "unsupported",
    "no longer part of": "unsupported",
    "unsupported": "unsupported",
    "supported": "supported",
    "available": "supported",
    "removed": "removed",
    "deprecated": "deprecated",
    "discontinued": "removed",
}

_PRONOUN_KEYS = {"it", "this", "this module", "the module", "the package", "the library"}


@dataclass
class Fact:
    kind: str
    key: str
    value: str
    raw_value: str
    sentence: str
    chunk_id: str
    version: str
    title: str


def _clean_key(key: str) -> str:
    key = normalize_ws(key).lower().strip("`'\" .,:;()[]")
    key = re.sub(r"^(the|a|an|its|their|this|that)\s+", "", key)
    # "sqlite3.connect(database, timeout" -> keep the meaningful tail
    if "(" in key:
        key = key.split("(")[-1]
    key = key.replace("'s", "")
    return key.strip()


def _fallback_subject(chunk: dict[str, Any]) -> str:
    """Resolve "it/this module" to the page subject, e.g. distutils."""
    heading = (chunk.get("heading") or "").split(">")[-1]
    for separator in ("—", "–", "-", ":"):
        if separator in heading:
            heading = heading.split(separator)[0]
    subject = _clean_key(heading)
    return subject.split()[0] if subject else ""


def _clean_value(value: str, unit: str | None) -> str:
    value = value.lower().strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        number = float(value)
        canonical = f"{number:g}"
        return f"{canonical} {unit.lower().rstrip('s')}" if unit else canonical
    return value


def _split_top_level_params(raw_params: str) -> list[str]:
    """Split a Python/API parameter list on top-level commas."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    quote: str | None = None
    for ch in raw_params:
        if quote:
            current.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            current.append(ch)
        elif ch in "([{":
            depth += 1
            current.append(ch)
        elif ch in ")]}":
            depth = max(0, depth - 1)
            current.append(ch)
        elif ch == "," and depth == 0:
            item = "".join(current).strip()
            if item:
                parts.append(item)
            current = []
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def parse_signature_params(signature_text: str) -> tuple[str, list[tuple[str, str | None]]] | None:
    """Parse 'callable(a, b=5.0, *, c=None)' -> (callable_lower, [(param, default_or_none), ...])."""
    match = _SIGNATURE_LINE.search(signature_text or "")
    if not match:
        return None
    callable_name = match.group("name").strip().lower()
    raw_params = match.group("params").strip()
    parsed: list[tuple[str, str | None]] = []
    for item in _split_top_level_params(raw_params):
        token = item.strip()
        if not token or token in {"*", "/", "..."}:
            continue
        # Strip optional bracketed syntax like "[, flags]"
        token = token.strip("[] ").strip()
        if not token or token in {"*", "/", "..."}:
            continue
        default_val: str | None = None
        if "=" in token:
            left, right = token.split("=", 1)
            name = left.split(":", 1)[0].strip().lstrip("*")
            default_val = _clean_value(right.strip().strip("'\""), None)
        else:
            name = token.split(":", 1)[0].strip().lstrip("*")
        name = name.lower().strip()
        if name and re.fullmatch(r"[a-z_][a-z0-9_]*", name):
            parsed.append((name, default_val))
    return callable_name, parsed


def _extract_signature_facts(chunk: dict[str, Any]) -> list[Fact]:
    heading = chunk.get("heading") or ""
    if not heading.startswith("sig:"):
        return []
    first_line = (chunk.get("text") or "").splitlines()[0]
    parsed = parse_signature_params(first_line)
    if not parsed:
        return []
    _, params = parsed
    canonical = heading[4:].strip().lower()
    param_names = [name for name, _ in params]
    facts: list[Fact] = [
        Fact(
            kind="signature_callable",
            key=canonical,
            value=",".join(param_names),
            raw_value=first_line,
            sentence=first_line,
            chunk_id=chunk["id"],
            version=chunk["version"],
            title=chunk["title"],
        )
    ]
    for param_name, default_val in params:
        facts.append(
            Fact(
                kind="signature_param",
                key=f"{canonical}.{param_name}",
                value="present",
                raw_value=param_name,
                sentence=first_line,
                chunk_id=chunk["id"],
                version=chunk["version"],
                title=chunk["title"],
            )
        )
        if default_val is not None:
            facts.append(
                Fact(
                    kind="signature_default",
                    key=f"{canonical}.{param_name}",
                    value=default_val,
                    raw_value=f"{param_name}={default_val}",
                    sentence=first_line,
                    chunk_id=chunk["id"],
                    version=chunk["version"],
                    title=chunk["title"],
                )
            )
    return facts


def extract_facts(chunk: dict[str, Any]) -> list[Fact]:
    facts: list[Fact] = []
    if (chunk.get("heading") or "").startswith("sig:"):
        facts.extend(_extract_signature_facts(chunk))
    fallback = _fallback_subject(chunk)
    for sentence in split_sentences(chunk["text"]):
        for pattern in _NUMERIC_PATTERNS:
            for match in pattern.finditer(sentence):
                key = _clean_key(match.group("key"))
                if not key or key in _GENERIC_KEYS or len(key) < 3:
                    continue
                unit = match.groupdict().get("unit")
                facts.append(
                    Fact(
                        kind="numeric",
                        key=key,
                        value=_clean_value(match.group("value"), unit),
                        raw_value=match.group(0).strip(),
                        sentence=sentence,
                        chunk_id=chunk["id"],
                        version=chunk["version"],
                        title=chunk["title"],
                    )
                )
        for pattern in _CONFIG_PATTERNS:
            for match in pattern.finditer(sentence):
                key = _clean_key(match.group("key"))
                if not key or key in _GENERIC_KEYS:
                    continue
                facts.append(
                    Fact(
                        kind="config",
                        key=key,
                        value=_clean_value(match.group("value"), None),
                        raw_value=match.group(0).strip(),
                        sentence=sentence,
                        chunk_id=chunk["id"],
                        version=chunk["version"],
                        title=chunk["title"],
                    )
                )
        for pattern in _SUPPORT_PATTERNS:
            for match in pattern.finditer(sentence):
                key = _clean_key(match.groupdict().get("key") or "")
                if key in _PRONOUN_KEYS or key in _GENERIC_KEYS or len(key) < 3:
                    key = fallback
                if not key or key in _GENERIC_KEYS:
                    continue
                raw = match.groupdict().get("value") or "removed"
                value = _SUPPORT_NORMAL.get(raw.lower(), raw.lower())
                facts.append(
                    Fact(
                        kind="support",
                        key=key,
                        value=value,
                        raw_value=match.group(0).strip(),
                        sentence=sentence,
                        chunk_id=chunk["id"],
                        version=chunk["version"],
                        title=chunk["title"],
                    )
                )
    return facts


def _dedupe(facts: Iterable[Fact]) -> list[Fact]:
    seen: set[tuple[str, str, str, str]] = set()
    result: list[Fact] = []
    for fact in facts:
        signature = (fact.kind, fact.key, fact.value, fact.chunk_id)
        if signature in seen:
            continue
        seen.add(signature)
        result.append(fact)
    return result


def detect_conflicts(facts: Iterable[Fact], *, cross_version: bool) -> list[dict[str, Any]]:
    """Group facts by key and report genuine differing values AND asymmetric param changes.

    cross_version=False -> contradictions inside one version (e.g. two docs
    uploaded for the same version).
    cross_version=True  -> (1) same key has different values in different versions
    (support, numeric, config, signature_default), OR (2) asymmetric signature
    parameter presence/absence (parameter exists in version B's signature of a
    callable while absent from version A's signature of the same callable).
    """
    facts = _dedupe(facts)
    groups: dict[tuple[str, str], list[Fact]] = {}
    callables: dict[str, dict[str, tuple[set[str], Fact]]] = {}
    for fact in facts:
        if fact.kind == "signature_callable":
            params = {p for p in fact.value.split(",") if p}
            callables.setdefault(fact.key, {})[fact.version] = (params, fact)
            continue
        groups.setdefault((fact.kind, fact.key), []).append(fact)

    conflicts: list[dict[str, Any]] = []
    seen_conflict_keys: set[tuple[str, str]] = set()

    # 1. Value-mismatch conflicts (support, numeric, config, signature_default)
    for (kind, key), items in groups.items():
        if kind == "signature_param":
            continue
        if cross_version:
            items = [item for item in items if len({i.version for i in items}) > 1]
            if not items:
                continue
        values = {item.value for item in items}
        if len(values) <= 1:
            continue
        by_value: dict[str, list[Fact]] = {}
        for item in items:
            by_value.setdefault(item.value, []).append(item)
        if len(by_value) < 2:
            continue
        parts = []
        for value, grouped in sorted(by_value.items())[:4]:
            first = grouped[0]
            parts.append(f"{value} ({first.version}, {first.title})")
        description = f"{kind} fact '{key}' has different values: " + "; ".join(parts)
        evidence_ids: list[str] = []
        for item in items:
            if item.chunk_id not in evidence_ids:
                evidence_ids.append(item.chunk_id)
        conflicts.append(
            {
                "type": kind,
                "description": description,
                "evidence_ids": evidence_ids,
            }
        )
        seen_conflict_keys.add((kind, key))

    # 2. Asymmetric API parameter presence/absence conflicts across versions
    if cross_version:
        for (kind, key), items in groups.items():
            if kind != "signature_param" or "." not in key:
                continue
            symbol, param = key.rsplit(".", 1)
            versions_for_symbol = callables.get(symbol)
            if not versions_for_symbol or len(versions_for_symbol) < 2:
                continue
            present_facts: list[Fact] = []
            absent_facts: list[Fact] = []
            for ver, (param_set, callable_fact) in sorted(versions_for_symbol.items()):
                if param in param_set:
                    present_facts.append(callable_fact)
                else:
                    absent_facts.append(callable_fact)
            if not present_facts or not absent_facts:
                continue
            parts = [
                f"absent ({f.version}, {f.title})" for f in absent_facts[:2]
            ] + [
                f"present ({f.version}, {f.title})" for f in present_facts[:2]
            ]
            evidence_ids = []
            for f in absent_facts + present_facts:
                if f.chunk_id not in evidence_ids:
                    evidence_ids.append(f.chunk_id)
            if len(evidence_ids) >= 2 and ("signature_param", key) not in seen_conflict_keys:
                conflicts.append(
                    {
                        "type": "signature_param",
                        "description": f"signature_param fact '{key}' differs across versions: " + "; ".join(parts),
                        "evidence_ids": evidence_ids,
                    }
                )
                seen_conflict_keys.add(("signature_param", key))

    return conflicts


def is_version_sensitive(question: str) -> bool:
    lowered = (question or "").lower()
    cues = [
        "default", "defaults", "timeout", "limit", "maximum", "minimum",
        "parameter", "option", "setting", "config", "supported", "support",
        "removed", "deprecated", "available", "value", "version", "change",
    ]
    if any(cue in lowered for cue in cues):
        return True
    for zh in ("默认", "支持", "移除", "弃用", "配置", "参数", "值", "超时", "版本", "区别", "变化", "限制"):
        if zh in (question or ""):
            return True
    return False


def glossary_used(question: str) -> list[str]:
    return [zh for zh in GLOSSARY if zh in (question or "")]
