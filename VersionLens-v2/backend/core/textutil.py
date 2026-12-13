"""Text helpers shared by ingestion, retrieval and answer composition."""

from __future__ import annotations

import re
from typing import Iterable

_WS = re.compile(r"\s+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?。！？])\s+|\n+")
_WORD = re.compile(r"[a-z0-9][a-z0-9_.\-]*")
_CJK = re.compile(r"[\u4e00-\u9fff]+")

STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "of", "to", "in", "on", "for", "with", "and", "or", "not", "do", "does",
    "did", "how", "what", "which", "when", "where", "who", "why", "it", "its",
    "this", "that", "these", "those", "can", "could", "should", "would", "may",
    "might", "will", "shall", "from", "by", "as", "at", "if", "then", "than",
    "there", "their", "them", "you", "your", "we", "our", "i", "me", "my",
    "about", "into", "over", "after", "before", "between", "up", "out", "so",
    "also", "any", "all", "each", "other", "more", "most", "such", "only",
    "no", "yes", "one", "two", "use", "used", "using", "get", "set", "have",
    "has", "had", "but", "very", "just", "some", "here", "now", "new",
}

# A deliberately small, readable bilingual bridge. The corpus is English but
# demo questions may be Chinese; this keeps extractive mode honest instead of
# pretending we have a translation model. Extend the file, not the algorithm.
GLOSSARY: dict[str, list[str]] = {
    "默认值": ["default", "defaults"],
    "默认": ["default"],
    "支持": ["support", "supported", "available"],
    "不支持": ["not supported", "unsupported"],
    "移除": ["removed", "remove"],
    "删除": ["removed", "delete"],
    "弃用": ["deprecated"],
    "废弃": ["deprecated"],
    "配置": ["configuration", "config", "setting"],
    "参数": ["parameter", "argument"],
    "选项": ["option"],
    "超时": ["timeout"],
    "数据库": ["database"],
    "连接": ["connect", "connection"],
    "事务": ["transaction"],
    "备份": ["backup"],
    "版本": ["version"],
    "模块": ["module"],
    "属性": ["attribute"],
    "方法": ["method"],
    "函数": ["function"],
    "线程": ["thread"],
    "安全": ["secure", "security"],
    "路径": ["path"],
    "文件": ["file"],
    "区别": ["difference", "changed"],
    "变化": ["changed", "new"],
    "新增": ["new", "added"],
    "如何": ["how"],
    "什么": ["what"],
    "多少": ["how", "many"],
    "为什么": ["why"],
    "设置": ["setting", "configure"],
    "值": ["value"],
    "限制": ["limit", "limitation"],
    "示例": ["example"],
}


def normalize_ws(text: str) -> str:
    return _WS.sub(" ", text or "").strip()


def has_cjk(text: str) -> bool:
    return bool(_CJK.search(text or ""))


def tokenize(text: str) -> list[str]:
    """Lowercase words plus CJK bigrams.

    Bigrams give Chinese questions *some* lexical signal without a segmenter.
    English is the supported corpus language; the glossary handles the rest.
    """
    lowered = (text or "").lower()
    raw_tokens = [tok.strip(".-_") for tok in _WORD.findall(lowered)]
    # Split dotted/hyphenated identifiers so "sqlite3.connect" also matches
    # "sqlite3 . connect" in the docs. Keep pure numbers intact ("3.12").
    tokens: list[str] = []
    for token in raw_tokens:
        if any(sep in token for sep in "._-") and re.search(r"[a-z]", token):
            # Keep the full snake_case identifier (e.g. cached_statements) for high-IDF exact matches
            if "_" in token and "." not in token and "-" not in token:
                tokens.append(token)
            tokens.extend(part for part in re.split(r"[._\-]+", token) if len(part) > 1)
        else:
            tokens.append(token)
    tokens = [tok for tok in tokens if tok and tok not in STOPWORDS and len(tok) > 1]
    for run in _CJK.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
        for i in range(len(run) - 1):
            tokens.append(run[i : i + 2])
    return tokens


def expand_query(question: str) -> tuple[list[str], list[str]]:
    """Return (query tokens, glossary additions) for scoring and coverage."""
    base = tokenize(question)
    additions: list[str] = []
    for zh, english_terms in GLOSSARY.items():
        if zh in (question or ""):
            for term in english_terms:
                for token in tokenize(term):
                    if token not in additions:
                        additions.append(token)
    return base, additions


def split_sentences(text: str) -> list[str]:
    parts = [normalize_ws(p) for p in _SENTENCE_SPLIT.split(text or "")]
    return [p for p in parts if len(p) >= 20]


def truncate(text: str, limit: int = 600) -> str:
    text = normalize_ws(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut:
        cut = cut[: cut.rfind(" ")]
    return cut.rstrip(" ,;:") + "..."


def _hard_split(text: str, max_chars: int) -> list[str]:
    """Split a single long paragraph on word boundaries (last resort chunking)."""
    pieces: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        cut = window.rfind(" ")
        if cut < max_chars // 2:
            cut = max_chars
        pieces.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        pieces.append(remaining)
    return pieces


def chunk_blocks(blocks: Iterable[tuple[str, str]], max_chars: int = 700) -> list[dict[str, object]]:
    """Group (heading, paragraph) blocks into chunks that keep heading context.

    Chunk boundaries follow document order, so offsets remain meaningful for
    the "open original source" feature.
    """
    chunks: list[dict[str, object]] = []
    buffer: list[str] = []
    heading = ""
    length = 0
    start = 0
    cursor = 0
    for block_heading, block_text in blocks:
        text = normalize_ws(block_text)
        if not text:
            continue
        if block_heading:
            heading = block_heading
        for piece in _hard_split(text, max_chars):
            if buffer and length + len(piece) + 1 > max_chars:
                joined = normalize_ws(" ".join(buffer))
                chunks.append({"heading": heading, "text": joined, "start_char": start, "end_char": start + len(joined)})
                start = cursor
                buffer = []
                length = 0
            if not buffer:
                start = cursor
            buffer.append(piece)
            length += len(piece) + 1
            cursor += len(piece) + 1
    if buffer:
        joined = normalize_ws(" ".join(buffer))
        chunks.append({"heading": heading, "text": joined, "start_char": start, "end_char": start + len(joined)})
    return chunks
