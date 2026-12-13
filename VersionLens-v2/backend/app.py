"""VersionLens FastAPI application.

Run from the project root:      uvicorn backend.app:app --port 8000
Run from the backend folder:    uvicorn app:app --port 8000
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal

# Support both "uvicorn backend.app:app" and "uvicorn app:app".
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from core.answer import UnknownProduct, UnknownVersion, answer_question
from core.config import Settings
from core.db import Store
from core.ingest import ingest_text


class DocumentIn(BaseModel):
    product: str = Field(min_length=1, max_length=80)
    version: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=300)
    source_url: str = ""
    text: str = Field(min_length=1)
    kind: Literal["user", "public", "demo"] = "user"


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    product: str = Field(min_length=1, max_length=80)
    version: str | None = None


class FeedbackIn(BaseModel):
    request_id: str = Field(min_length=1)
    rating: Literal["helpful", "unhelpful"]
    comment: str = ""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    settings.ensure_dirs()
    store = Store(settings.db_path)

    app = FastAPI(title="VersionLens API", version="1.0.0")
    app.state.settings = settings
    app.state.store = store

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request, exc: RequestValidationError):
        first = exc.errors()[0] if exc.errors() else {}
        field = ".".join(str(part) for part in first.get("loc", []) if part != "body")
        return JSONResponse(
            status_code=400,
            content={"detail": f"invalid request: {field or 'body'} {first.get('msg', 'is invalid')}"},
        )

    @app.exception_handler(UnknownProduct)
    async def unknown_product_handler(_request, exc: UnknownProduct):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(UnknownVersion)
    async def unknown_version_handler(_request, exc: UnknownVersion):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.get("/api/health")
    def health():
        return {
            "status": "ok",
            "retrieval_mode": "local-bm25",
            "model_mode": "Qwen2.5-0.5B-local" if settings.local_enabled else "model" if settings.model_enabled else "extractive",
        }

    @app.get("/api/catalog")
    def catalog():
        return {"products": store.catalog()}

    @app.get("/api/documents")
    def documents():
        return {"documents": store.list_documents()}

    @app.post("/api/documents")
    def add_document(payload: DocumentIn):
        try:
            result = ingest_text(
                store,
                product=payload.product.strip(),
                version=payload.version.strip(),
                title=payload.title.strip(),
                source_url=payload.source_url.strip(),
                text=payload.text,
                kind=payload.kind,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"document_id": result["document_id"], "chunks": result["chunks"]}

    @app.post("/api/ask")
    def ask(payload: AskIn):
        try:
            return answer_question(
                store,
                settings,
                question=payload.question.strip(),
                product=payload.product.strip(),
                version=payload.version.strip() if payload.version else None,
            )
        except (UnknownProduct, UnknownVersion) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/evidence/{evidence_id}")
    def evidence(evidence_id: str):
        item = store.get_evidence(evidence_id)
        if item is None:
            raise HTTPException(status_code=404, detail="unknown evidence id")
        return item

    @app.post("/api/feedback")
    def feedback(payload: FeedbackIn):
        if not store.request_exists(payload.request_id):
            raise HTTPException(status_code=404, detail="unknown request id")
        feedback_id = store.add_feedback(payload.request_id, payload.rating, payload.comment.strip())
        return {"saved": True, "feedback_id": feedback_id}

    if (settings.frontend_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(settings.frontend_dir), html=True), name="frontend")
    else:
        @app.get("/")
        def root():
            return {"service": "VersionLens API", "docs": "/docs", "hint": "frontend/index.html not found yet"}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("VERSIONLENS_PORT", "8000")))
