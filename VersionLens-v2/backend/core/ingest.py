"""Ingestion: public HTML docs and pasted text, both stored with version tags."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup

from .db import Store
from .textutil import chunk_blocks, normalize_ws

_SKIP_TAGS = ["script", "style", "nav", "header", "footer", "form", "noscript", "svg"]
_SKIP_CLASSES = {"sphinxsidebar", "related", "headerlink", "viewcode-link", "breadcrumbs"}
_BLOCK_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "pre", "dt", "dd", "th", "td"]


def _container(soup: BeautifulSoup):
    for selector in ("div.body", "div.document", "main", "article", "div.content"):
        node = soup.select_one(selector)
        if node and normalize_ws(node.get_text(" ")):
            return node
    return soup.body or soup


def extract_blocks(html: str) -> tuple[str, list[tuple[str, str]]]:
    """Return (page title, [(heading_path, paragraph), ...]) in document order."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_SKIP_TAGS):
        tag.decompose()
    for node in soup.find_all(True):
        if node.attrs is None:
            continue
        classes = set(node.get("class") or [])
        if classes & _SKIP_CLASSES and node.name not in {"div"}:
            node.decompose()

    container = _container(soup)
    h1 = container.find("h1")
    title = normalize_ws(h1.get_text(" ")) if h1 else normalize_ws(soup.title.get_text(" ") if soup.title else "")
    title = title.replace("¶", "").strip() or "Untitled document"

    selected = container.find_all(_BLOCK_TAGS)
    selected_ids = {id(node) for node in selected}
    heading_path: list[str] = []
    blocks: list[tuple[str, str]] = []
    seen: set[str] = set()

    for node in selected:
        # Skip a <p> nested inside a selected <li>, etc.
        parent = node.parent
        nested = False
        while parent is not None and parent is not container:
            if id(parent) in selected_ids:
                nested = True
                break
            parent = parent.parent
        if nested:
            continue

        text = normalize_ws(node.get_text(" "))
        text = text.replace("¶", "").strip()
        if not text:
            continue
        if node.name in {"h1", "h2", "h3", "h4"}:
            level = int(node.name[1])
            heading_path = heading_path[: level - 1] + [text]
            blocks.append((" > ".join(heading_path[:-1]), text))
            continue
        if text in seen:
            continue
        seen.add(text)
        blocks.append((" > ".join(heading_path), text))
    return title, blocks


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for piece in iter(lambda: handle.read(1024 * 256), b""):
            digest.update(piece)
    return digest.hexdigest()


def _clean_signature(raw: str) -> str:
    text = raw.replace("¶", "").replace("#", "").replace("[source]", "")
    text = normalize_ws(text)
    text = re.sub(r"\s*\(\s*", "(", text)
    text = re.sub(r"\s*\)\s*", ")", text)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"\s*=\s*", "=", text)
    text = re.sub(r"\s*\.\s*", ".", text)
    text = re.sub(r"\s*\[\s*", "[", text)
    text = re.sub(r"\s*\]\s*", "]", text)
    return text.strip()


def _extract_signature_chunks(soup: BeautifulSoup, source: str) -> list[dict[str, Any]]:
    """Extract structured API signature chunks (heading='sig:<id>') and short api:<id> chunks."""
    extra: list[dict[str, Any]] = []
    seen_sig: set[str] = set()
    for dt in soup.select("dt[id]"):
        symbol_id = (dt.get("id") or "").strip()
        if not symbol_id or "." not in symbol_id:
            continue
        dd = dt.find_next_sibling()
        if not dd or dd.name != "dd":
            continue
        dt_text = _clean_signature(dt.get_text(" "))
        body = normalize_ws(dd.get_text(" ").replace("¶", ""))

        # 1. Structured signature chunk for callables (preserves exact parameter list & defaults)
        if "(" in dt_text and ")" in dt_text and symbol_id not in seen_sig:
            seen_sig.add(symbol_id)
            first_p = dd.find("p")
            summary = normalize_ws(first_p.get_text(" ").replace("¶", "")) if first_p else body[:240]
            if len(summary) > 280:
                summary = summary[:280].rsplit(" ", 1)[0] + "..."
            sig_body = f"Signature: {dt_text}"
            if summary:
                sig_body = f"{sig_body}\n{summary}"
            start = source.find(body[:60]) if body else -1
            start = max(start, 0)
            extra.append(
                {
                    "heading": f"sig:{symbol_id}",
                    "text": sig_body,
                    "start_char": start,
                    "end_char": start + len(sig_body),
                }
            )

        # 2. Short Sphinx definition chunk (existing behavior for concise attribute/method defs)
        start = source.find(body)
        if 30 <= len(body) <= 550 and start >= 0:
            extra.append(
                {
                    "heading": f"api:{symbol_id}",
                    "text": body,
                    "start_char": start,
                    "end_char": start + len(body),
                }
            )
    return extra


def ingest_html(
    store: Store,
    *,
    path: str | Path,
    product: str,
    version: str,
    source_url: str,
    title: str | None = None,
) -> dict[str, Any] | None:
    path = Path(path)
    raw = path.read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    if store.find_document_by_sha(product, version, sha):
        return None
    html = raw.decode("utf-8", errors="replace")
    page_title, blocks = extract_blocks(html)
    chunks = chunk_blocks(blocks)
    # Index Sphinx signatures and short definitions without shifting existing prose.
    source = "\n".join(text for _, text in blocks)
    soup = BeautifulSoup(html, "html.parser")
    chunks.extend(_extract_signature_chunks(soup, source))
    if not chunks:
        return None
    document_id, chunk_count = store.add_document(
        product=product,
        version=version,
        title=title or page_title,
        source_url=source_url,
        text="\n".join(text for _, text in blocks),
        kind="public",
        sha256=sha,
        chunks=chunks,
    )
    return {"document_id": document_id, "chunks": chunk_count, "title": title or page_title}


def ingest_text(
    store: Store,
    *,
    product: str,
    version: str,
    title: str,
    source_url: str,
    text: str,
    kind: str = "user",
) -> dict[str, Any]:
    body = (text or "").strip()
    if not body:
        raise ValueError("text is required")
    paragraphs = [normalize_ws(p) for p in body.split("\n") if normalize_ws(p)]
    chunks = chunk_blocks([("", paragraph) for paragraph in paragraphs])
    if not chunks:
        raise ValueError("text produced no chunks")
    sha = hashlib.sha256(body.encode("utf-8")).hexdigest()
    duplicate = store.find_document_by_sha(product, version, sha)
    if duplicate:
        return {"document_id": duplicate["id"], "chunks": 0, "duplicate": True}
    document_id, chunk_count = store.add_document(
        product=product,
        version=version,
        title=title,
        source_url=source_url,
        text=body,
        kind=kind,
        sha256=sha,
        chunks=chunks,
    )
    return {"document_id": document_id, "chunks": chunk_count, "duplicate": False}
