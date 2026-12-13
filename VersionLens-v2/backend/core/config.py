"""Runtime settings for VersionLens backend.

Everything is environment-driven so the same code runs in tests, on a laptop,
and on the demo machine. No secret is ever written to disk or logs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent


def _flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class Settings:
    db_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("VERSIONLENS_DB", BACKEND_DIR / "runtime" / "versionlens.db")
        )
    )
    top_k: int = 6
    min_confidence: float = 0.4
    min_score: float = 0.2
    max_evidence: int = 4
    retrieval_mode: str = field(
        default_factory=lambda: os.environ.get("VERSIONLENS_RETRIEVAL_MODE", "hybrid").strip().lower()
    )

    # Optional OpenAI-compatible chat endpoint. Without a key we stay extractive.
    model_base_url: str = field(default_factory=lambda: os.environ.get("VERSIONLENS_MODEL_BASE_URL", ""))
    model_name: str = field(default_factory=lambda: os.environ.get("VERSIONLENS_MODEL_NAME", ""))
    model_timeout: float = 25.0
    model_max_tokens: int = 500

    # Optional LightRAG adapter. Off by default; version isolation is per instance.
    lightrag_enabled: bool = field(default_factory=lambda: _flag("VERSIONLENS_LIGHTRAG", False))
    lightrag_root: Path = field(
        default_factory=lambda: Path(
            os.environ.get("VERSIONLENS_LIGHTRAG_ROOT", BACKEND_DIR / "runtime" / "lightrag")
        )
    )
    frontend_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("VERSIONLENS_FRONTEND", PROJECT_ROOT / "frontend")
        )
    )

    @property
    def model_api_key(self) -> str:
        # Read on demand so the key never lives on an object that gets logged.
        return os.environ.get("VERSIONLENS_MODEL_API_KEY", "")

    @property
    def local_enabled(self):
        return _flag("VL_LOCAL_QWEN")

    @property
    def model_enabled(self) -> bool:
        return bool(self.model_base_url and self.model_name and self.model_api_key)

    def ensure_dirs(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
