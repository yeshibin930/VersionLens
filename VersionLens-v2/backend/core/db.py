"""SQLite storage with version as a first-class column.

Version isolation rule: every retrieval query contains
``WHERE product = ? AND version = ?``. There is no fallback that widens the
filter when a version has little data, so one version can never leak into
another version's answer.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    product TEXT NOT NULL,
    version TEXT NOT NULL,
    title TEXT NOT NULL,
    source_url TEXT NOT NULL,
    kind TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_documents_scope ON documents(product, version);

CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    product TEXT NOT NULL,
    version TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    heading TEXT NOT NULL,
    text TEXT NOT NULL,
    start_char INTEGER NOT NULL,
    end_char INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_scope ON chunks(product, version);
CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id);

CREATE TABLE IF NOT EXISTS requests (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    product TEXT NOT NULL,
    version TEXT,
    status TEXT NOT NULL,
    answer TEXT NOT NULL,
    mode TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    chunk_id TEXT NOT NULL REFERENCES chunks(id) ON DELETE CASCADE,
    quote TEXT NOT NULL,
    rank INTEGER NOT NULL,
    score REAL NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_evidence_request ON evidence(request_id);

CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    request_id TEXT NOT NULL,
    rating TEXT NOT NULL,
    comment TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_feedback_request ON feedback(request_id);
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Store:
    """Small synchronous store; one connection per call keeps FastAPI threads safe."""

    def __init__(self, db_path: str | Path):
        self.db_path = str(db_path)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)
            conn.execute("PRAGMA journal_mode=WAL")

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    # ---------- documents ----------

    def add_document(
        self,
        *,
        product: str,
        version: str,
        title: str,
        source_url: str,
        text: str,
        kind: str,
        sha256: str,
        chunks: list[dict[str, Any]],
    ) -> tuple[str, int]:
        document_id = new_id("doc")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO documents (id, product, version, title, source_url, kind, sha256, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (document_id, product, version, title, source_url, kind, sha256, utcnow()),
            )
            for index, chunk in enumerate(chunks):
                conn.execute(
                    "INSERT INTO chunks (id, document_id, product, version, ordinal, heading, text, start_char, end_char)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        new_id("chk"),
                        document_id,
                        product,
                        version,
                        index,
                        chunk.get("heading", ""),
                        chunk["text"],
                        chunk.get("start_char", 0),
                        chunk.get("end_char", 0),
                    ),
                )
        return document_id, len(chunks)

    def find_document_by_sha(self, product: str, version: str, sha256: str) -> sqlite3.Row | None:
        with self.connect() as conn:
            return conn.execute(
                "SELECT * FROM documents WHERE product = ? AND version = ? AND sha256 = ? LIMIT 1",
                (product, version, sha256),
            ).fetchone()

    def delete_document(self, document_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            return cur.rowcount > 0

    def list_documents(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, product, version, title, source_url, kind FROM documents"
                " ORDER BY product, version, title"
            ).fetchall()
        return [dict(row) for row in rows]

    def catalog(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT product, version, COUNT(*) AS docs FROM documents"
                " GROUP BY product, version ORDER BY product, version"
            ).fetchall()
        products: dict[str, dict[str, Any]] = {}
        for row in rows:
            item = products.setdefault(row["product"], {"id": row["product"], "name": row["product"], "versions": []})
            item["versions"].append(row["version"])
        return list(products.values())

    def versions_for(self, product: str) -> list[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT version FROM documents WHERE product = ? ORDER BY version",
                (product,),
            ).fetchall()
        return [row["version"] for row in rows]

    # ---------- retrieval chunks ----------

    def scope_signature(self, product: str, version: str) -> tuple[int, str]:
        """Lightweight revision fingerprint for cache invalidation per (product, version)."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(MAX(created_at), '') AS latest"
                " FROM documents WHERE product = ? AND version = ?",
                (product, version),
            ).fetchone()
        return (int(row["cnt"]), str(row["latest"]))

    def chunks_in_scope(self, product: str, version: str) -> list[dict[str, Any]]:
        """Return every chunk for exactly one product+version.

        Retrieval scoring happens in Python on this already-filtered list, which
        keeps the isolation guarantee in one place and makes it testable.
        """
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT c.id, c.document_id, c.product, c.version, c.heading, c.text,"
                "       d.title, d.source_url, d.kind"
                " FROM chunks c JOIN documents d ON d.id = c.document_id"
                " WHERE c.product = ? AND c.version = ?"
                " ORDER BY c.document_id, c.ordinal",
                (product, version),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_chunk(self, chunk_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT c.id, c.document_id, c.product, c.version, c.heading, c.text,"
                "       d.title, d.source_url, d.kind"
                " FROM chunks c JOIN documents d ON d.id = c.document_id"
                " WHERE c.id = ?",
                (chunk_id,),
            ).fetchone()
        return dict(row) if row else None

    # ---------- request + evidence ----------

    def start_request(self, *, question: str, product: str, version: str | None, status: str, answer: str, mode: str) -> str:
        request_id = new_id("req")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO requests (id, question, product, version, status, answer, mode, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (request_id, question, product, version, status, answer, mode, utcnow()),
            )
        return request_id

    def update_request_answer(self, request_id: str, status: str, answer: str, mode: str) -> None:
        with self.connect() as conn:
            conn.execute(
                "UPDATE requests SET status = ?, answer = ?, mode = ? WHERE id = ?",
                (status, answer, mode, request_id),
            )

    def record_evidence(
        self,
        request_id: str,
        items: Iterable[tuple[dict[str, Any], str, int, float]],
    ) -> list[dict[str, Any]]:
        """Persist quoted evidence and return API-ready evidence objects."""
        stored: list[dict[str, Any]] = []
        with self.connect() as conn:
            for chunk, quote, rank, score in items:
                evidence_id = new_id("ev")
                conn.execute(
                    "INSERT INTO evidence (id, request_id, chunk_id, quote, rank, score, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (evidence_id, request_id, chunk["id"], quote, rank, score, utcnow()),
                )
                stored.append(
                    {
                        "id": evidence_id,
                        "document_id": chunk["document_id"],
                        "product": chunk["product"],
                        "version": chunk["version"],
                        "title": chunk["title"],
                        "text": quote,
                        "source_url": chunk["source_url"],
                    }
                )
        return stored

    def get_evidence(self, evidence_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT e.id, e.quote, e.rank, e.score, c.document_id, c.product, c.version,"
                "       d.title, d.source_url"
                " FROM evidence e"
                " JOIN chunks c ON c.id = e.chunk_id"
                " JOIN documents d ON d.id = c.document_id"
                " WHERE e.id = ?",
                (evidence_id,),
            ).fetchone()
        if not row:
            return None
        return {
            "id": row["id"],
            "document_id": row["document_id"],
            "product": row["product"],
            "version": row["version"],
            "title": row["title"],
            "text": row["quote"],
            "source_url": row["source_url"],
        }

    def request_exists(self, request_id: str) -> bool:
        with self.connect() as conn:
            row = conn.execute("SELECT 1 FROM requests WHERE id = ?", (request_id,)).fetchone()
        return row is not None

    def add_feedback(self, request_id: str, rating: str, comment: str) -> str:
        feedback_id = new_id("fb")
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO feedback (id, request_id, rating, comment, created_at) VALUES (?, ?, ?, ?, ?)",
                (feedback_id, request_id, rating, comment, utcnow()),
            )
        return feedback_id

    def request_snapshot(self, request_id: str) -> dict[str, Any] | None:
        """Used by tests and the feedback drill-down."""
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM requests WHERE id = ?", (request_id,)).fetchone()
            if not row:
                return None
            evidence = conn.execute(
                "SELECT e.id, e.quote, c.product, c.version, d.title, d.source_url"
                " FROM evidence e JOIN chunks c ON c.id = e.chunk_id JOIN documents d ON d.id = c.document_id"
                " WHERE e.request_id = ? ORDER BY e.rank",
                (request_id,),
            ).fetchall()
            feedback = conn.execute(
                "SELECT id, rating, comment, created_at FROM feedback WHERE request_id = ? ORDER BY created_at",
                (request_id,),
            ).fetchall()
        data = dict(row)
        data["evidence"] = [dict(item) for item in evidence]
        data["feedback"] = [dict(item) for item in feedback]
        return data


def dump_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
