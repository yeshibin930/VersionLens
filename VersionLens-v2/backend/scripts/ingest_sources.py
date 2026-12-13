"""Ingest the reviewed Python 3.11 / 3.12 documentation snapshot.

Usage (from anywhere):
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\ingest_sources.py
    backend\\.venv\\Scripts\\python.exe backend\\scripts\\ingest_sources.py --db F:\\VersionLens\\backend\\runtime\\versionlens.db

The manifest (data/source_manifest.json, owned by GPT) records URL and sha256.
This script only adds rows; running it twice skips identical files.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from core.config import Settings  # noqa: E402
from core.db import Store  # noqa: E402
from core.ingest import ingest_html  # noqa: E402

PRODUCT = "Python"
VERSION_RE = re.compile(r"/(\d+\.\d+)/")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default=None, help="SQLite path (default: backend/runtime/versionlens.db)")
    parser.add_argument("--manifest", default=str(PROJECT_ROOT / "data" / "source_manifest.json"))
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    if not manifest_path.exists():
        print(f"manifest not found: {manifest_path}")
        return 2
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))

    settings = Settings()
    db_path = Path(args.db) if args.db else settings.db_path
    store = Store(db_path)
    print(f"database: {db_path}")

    added, skipped = 0, 0
    for entry in entries:
        url = entry["source_url"]
        if "license.html" in url:
            print(f"skip (license page, not product documentation): {entry['path']}")
            skipped += 1
            continue
        product = entry.get("product")
        version = entry.get("version")
        if not version:
            match = VERSION_RE.search(url)
            if not match:
                print(f"skip (no version in URL): {entry['path']}")
                skipped += 1
                continue
            version = match.group(1)
        if not product:
            product = PRODUCT
        path = PROJECT_ROOT / entry["path"].replace("\\", "/")
        if not path.exists():
            print(f"skip (missing file): {path}")
            skipped += 1
            continue
        result = ingest_html(
            store,
            path=path,
            product=product,
            version=version,
            source_url=url,
            title=None,
        )
        if result is None:
            print(f"skip (already ingested): {entry['path']}")
            skipped += 1
        else:
            print(f"added {product} v{version}: {result['title']} -> {result['chunks']} chunks")
            added += 1

    print(f"done: added={added} skipped={skipped}")
    print("catalog:", store.catalog())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
