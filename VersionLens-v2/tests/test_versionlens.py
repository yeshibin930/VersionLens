"""Automated pytest suite for VersionLens v2.

Covers:
- Strict version isolation across products and versions
- API signature extraction & asymmetric parameter conflict detection
- Parameter-existence verification (positive, pre-addition negative, nonexistent trap)
- Hybrid retrieval (BM25, Vector, RRF) & incremental cache invalidation
- Concurrent API request safety under ThreadPoolExecutor
- Evidence audit trail & feedback persistence
"""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app import create_app  # noqa: E402
from core.answer import answer_question  # noqa: E402
from core.config import Settings  # noqa: E402
from core.db import Store  # noqa: E402
from core.facts import detect_conflicts, extract_facts, parse_signature_params  # noqa: E402
from core.ingest import ingest_text  # noqa: E402
from core.retrieval import clear_index_cache, search  # noqa: E402


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_path = tmp_path_factory.mktemp("vl_pytest") / "test.db"
    subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / "ingest_sources.py"), "--db", str(db_path)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    return db_path


@pytest.fixture(scope="module")
def store(seeded_db: Path) -> Store:
    return Store(seeded_db)


@pytest.fixture(scope="module")
def client(seeded_db: Path) -> TestClient:
    os.environ["VERSIONLENS_DB"] = str(seeded_db)
    os.environ["VERSIONLENS_MODEL_BASE_URL"] = ""
    os.environ["VL_LOCAL_QWEN"] = "0"
    app = create_app(Settings(db_path=seeded_db, retrieval_mode="hybrid"))
    with TestClient(app) as tc:
        yield tc


def test_multi_product_catalog(client: TestClient) -> None:
    resp = client.get("/api/catalog")
    assert resp.status_code == 200
    products = {p["id"]: p["versions"] for p in resp.json()["products"]}
    assert "Python" in products and {"3.11", "3.12", "3.13"} <= set(products["Python"])
    assert "Django" in products and {"4.2", "5.0", "5.1"} <= set(products["Django"])
    assert "NumPy" in products and {"1.26", "2.0"} <= set(products["NumPy"])


def test_sqlite3_autocommit_param_verification(store: Store, seeded_db: Path) -> None:
    """Regression for the exact out-of-bank question raised in technical review."""
    settings = Settings(db_path=seeded_db, retrieval_mode="hybrid")
    q = "Does sqlite3.connect accept the autocommit parameter?"

    # 1. Unversioned -> must clarify with asymmetric signature_param conflict
    r_none = answer_question(store, settings, question=q, product="Python", version=None)
    assert r_none["status"] == "clarify"
    assert any(c["type"] == "signature_param" for c in r_none["conflicts"])

    # 2. Python 3.11 -> explicitly No, citing 3.11 signature
    r_311 = answer_question(store, settings, question=q, product="Python", version="3.11")
    assert r_311["status"] == "answered"
    assert r_311["answer"].lower().startswith("no.")
    assert all(e["version"] == "3.11" for e in r_311["evidence"])

    # 3. Python 3.12 -> explicitly Yes, citing 3.12 signature
    r_312 = answer_question(store, settings, question=q, product="Python", version="3.12")
    assert r_312["status"] == "answered"
    assert r_312["answer"].lower().startswith("yes.")
    assert "autocommit" in r_312["evidence"][0]["text"].lower()
    assert all(e["version"] == "3.12" for e in r_312["evidence"])

    # 4. Nonexistent parameter trap -> explicitly No
    r_fake = answer_question(
        store, settings, question="Does sqlite3.connect accept the pool_size parameter?", product="Python", version="3.12"
    )
    assert r_fake["status"] == "answered"
    assert r_fake["answer"].lower().startswith("no.")


def test_asymmetric_signature_conflict_unit() -> None:
    c1 = {
        "id": "chk_1",
        "version": "1.0",
        "title": "API",
        "heading": "sig:pkg.connect",
        "text": "Signature: pkg.connect(host, timeout=5.0)",
    }
    c2 = {
        "id": "chk_2",
        "version": "2.0",
        "title": "API",
        "heading": "sig:pkg.connect",
        "text": "Signature: pkg.connect(host, timeout=10.0, autocommit=False)",
    }
    facts = extract_facts(c1) + extract_facts(c2)
    conflicts = detect_conflicts(facts, cross_version=True)
    kinds = {c["type"] for c in conflicts}
    assert "signature_param" in kinds
    assert "signature_default" in kinds


def test_parse_signature_params() -> None:
    parsed = parse_signature_params("Signature: Path.glob(pattern, *, case_sensitive=None)")
    assert parsed is not None
    name, params = parsed
    assert name == "path.glob"
    assert params == [("pattern", None), ("case_sensitive", "none")]


@pytest.mark.parametrize("mode", ["bm25", "vector", "hybrid"])
def test_retrieval_modes_and_isolation(store: Store, mode: str) -> None:
    hits = search(store, "Python", "3.12", "What is the default cached_statements value?", top_k=4, mode=mode)
    assert hits
    assert all(h.chunk["version"] == "3.12" for h in hits)
    assert all(h.chunk["product"] == "Python" for h in hits)


def test_incremental_index_cache_invalidation(tmp_path: Path) -> None:
    db = tmp_path / "cache_test.db"
    st = Store(db)
    clear_index_cache()
    ingest_text(st, product="Demo", version="1.0", title="Doc1", source_url="local://1", text="Alpha timeout is 5 seconds.")
    h1 = search(st, "Demo", "1.0", "zebra_quantum_token", top_k=3, mode="hybrid")
    assert not h1

    # Add a new document to the same (product, version) -> scope_signature changes -> cache invalidates
    ingest_text(st, product="Demo", version="1.0", title="Doc2", source_url="local://2", text="The zebra_quantum_token default is 99.")
    h2 = search(st, "Demo", "1.0", "zebra_quantum_token", top_k=3, mode="hybrid")
    assert h2 and "99" in h2[0].chunk["text"]


def test_concurrent_api_requests(client: TestClient) -> None:
    queries = [
        ("Python", "3.11", "Does sqlite3.connect accept the autocommit parameter?"),
        ("Python", "3.12", "Does sqlite3.connect accept the autocommit parameter?"),
        ("Python", "3.12", "Does Path.glob accept the case_sensitive parameter?"),
        ("Python", "3.11", "Does Path.glob accept the case_sensitive parameter?"),
        ("Django", "4.2", "What is the default value of DEBUG in Django settings?"),
        ("Django", "5.0", "What is the default value of SESSION_COOKIE_AGE in Django?"),
        ("NumPy", "1.26", "Does numpy.asarray accept the copy parameter?"),
        ("NumPy", "2.0", "Does numpy.asarray accept the copy parameter?"),
    ] * 2

    def worker(item: tuple[str, str, str]) -> dict:
        prod, ver, q = item
        r = client.post("/api/ask", json={"product": prod, "version": ver, "question": q})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "answered"
        assert all(e["version"] == ver and e["product"] == prod for e in body["evidence"])
        return body

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(worker, queries))
    assert len(results) == len(queries)

    # Verify evidence audit trail & feedback persistence on one request
    req_id = results[0]["request_id"]
    ev_id = results[0]["evidence"][0]["id"]
    assert client.get(f"/api/evidence/{ev_id}").status_code == 200
    fb = client.post("/api/feedback", json={"request_id": req_id, "rating": "helpful", "comment": "concurrent ok"})
    assert fb.status_code == 200 and fb.json()["saved"] is True


def test_paraphrased_english_and_chinese_param_queries(store: Store, seeded_db: Path) -> None:
    """Regression for colloquial English/Chinese paraphrases of parameter questions."""
    settings = Settings(db_path=seeded_db, retrieval_mode="hybrid")
    cases = [
        ("Python", "3.11", "Can I pass autocommit=True to sqlite3.connect()?", "answered", "no."),
        ("Python", "3.12", "Can I pass autocommit=True to sqlite3.connect()?", "answered", "yes."),
        ("Python", None,   "Can I pass autocommit=True to sqlite3.connect()?", "clarify", None),
        ("Python", "3.11", "sqlite3.connect 能传 autocommit 吗？", "answered", "不支持"),
        ("Python", "3.12", "sqlite3.connect 能传 autocommit 吗？", "answered", "支持"),
        ("Python", None,   "sqlite3.connect 能传 autocommit 吗？", "clarify", None),
        ("Python", "3.11", "Path.glob 支不支持 case_sensitive？", "answered", "不支持"),
        ("Python", "3.12", "Path.glob 支不支持 case_sensitive？", "answered", "支持"),
        ("NumPy",  "1.26", "Can I pass copy=False to numpy.asarray()?", "answered", "no."),
        ("NumPy",  "2.0",  "Can I pass copy=False to numpy.asarray()?", "answered", "yes."),
    ]
    for prod, ver, q, exp_status, exp_prefix in cases:
        res = answer_question(store, settings, question=q, product=prod, version=ver)
        assert res["status"] == exp_status, f"failed on {prod} {ver} {q}: {res}"
        if exp_status == "clarify":
            assert any(c["type"] == "signature_param" for c in res["conflicts"])
        elif exp_prefix:
            assert res["answer"].lower().startswith(exp_prefix)


def test_strict_polarity_grader() -> None:
    """Ensure contradictory answers like 'Some say yes, but the answer is no' fail 'yes'."""
    sys.path.insert(0, str(ROOT / "experiments"))
    from run_benchmark import _phrase_ok

    assert _phrase_ok("Yes. In Python 3.12, sqlite3.connect accepts autocommit.", "yes") is True
    assert _phrase_ok("Some people say yes, but the correct answer is no.", "yes") is False
    assert _phrase_ok("Yes, wait, it does not accept autocommit.", "yes") is False
    assert _phrase_ok("No. In Python 3.11, sqlite3.connect does not accept autocommit.", "no") is True
    assert _phrase_ok("支持。在 Python 3.12 中支持该参数。", "支持") is True
    assert _phrase_ok("不支持。在 Python 3.11 中不包含该参数。", "支持") is False
    assert _phrase_ok("不支持。在 Python 3.11 中不包含该参数。", "不支持") is True


def test_default_value_assertion_and_adaptive_routing(store: Store, seeded_db: Path) -> None:
    """Distinguish 'does param exist?' from 'does param default to X?' and verify fast-path routing."""
    settings = Settings(db_path=seeded_db, retrieval_mode="hybrid")

    # Misleading default assertion: autocommit exists in 3.12, but default is LEGACY_TRANSACTION_CONTROL, NOT True
    r_wrong_def = answer_question(
        store,
        settings,
        question="Does sqlite3.connect accept the autocommit parameter by default as True?",
        product="Python",
        version="3.12",
    )
    assert r_wrong_def["status"] == "answered"
    assert r_wrong_def["answer"].lower().startswith("no.")
    assert "legacy_transaction_control" in r_wrong_def["answer"].lower()
    assert r_wrong_def["route"] == "signature-verified-fast-path"

    # Correct default assertion: check_same_thread defaults to True
    r_right_def = answer_question(
        store,
        settings,
        question="Does sqlite3.connect accept the check_same_thread parameter by default as True?",
        product="Python",
        version="3.12",
    )
    assert r_right_def["status"] == "answered"
    assert r_right_def["answer"].lower().startswith("yes.")
    assert r_right_def["route"] == "signature-verified-fast-path"


