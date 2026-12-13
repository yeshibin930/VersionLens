"""Comprehensive 210-case benchmark runner:
1. 3-Arm System Ablation (A: Pooled vs B: Isolated No-Conflict vs C: Full VersionLens)
2. Retrieval Mode Ablation (BM25 vs Vector vs Hybrid RRF)
3. Optional Local Qwen LLM Evaluation (--with-local-llm) on a stratified sample

Usage:
    python experiments/run_benchmark.py
    python experiments/run_benchmark.py --with-local-llm --llm-sample 15
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core import answer as answer_mod  # noqa: E402
from core.config import Settings  # noqa: E402
from core.db import Store  # noqa: E402
from core.retrieval import clear_index_cache  # noqa: E402


def _phrase_ok(text: str, phrase: str | None) -> bool:
    """Polarity-aware & boundary-checked answer grader.

    For boolean verdicts ('yes'/'no'/'支持'/'不支持'), checks the leading verdict
    sentence and rejects contradictory negation (e.g. 'Some say yes, but no' fails 'yes').
    """
    if not phrase:
        return True
    p = phrase.strip().lower()
    first_line = (text or "").strip().splitlines()[0].strip().lower() if (text or "").strip() else ""
    lowered = (text or "").lower()

    if p == "yes":
        starts_yes = bool(re.match(r"^(?:yes\b|支持|可以|接受)", first_line))
        has_neg = bool(re.search(r"\b(?:does not|do not|cannot|can't|not accept|not supported|no\.)\b|不支持", first_line))
        return starts_yes and not has_neg
    if p == "no":
        starts_no = bool(re.match(r"^(?:no\b|不支持|否|不能|没有)", first_line))
        has_pos = bool(re.match(r"^(?:yes\b|支持)", first_line))
        return starts_no and not has_pos
    if p == "支持":
        return first_line.startswith(("支持", "可以", "yes")) and not first_line.startswith("不支持")
    if p == "不支持":
        return first_line.startswith(("不支持", "不能", "否", "no"))

    if any("\u4e00" <= ch <= "\u9fff" for ch in p):
        return p in lowered
    return re.search(r"(?<![a-z0-9_])" + re.escape(p) + r"(?![a-z0-9_])", lowered) is not None


def _eval_case(
    store: Store,
    settings: Settings,
    case: dict[str, Any],
    *,
    arm: str,
) -> dict[str, Any]:
    product = case["product"]
    version = case["version"]
    question = case["question"]
    expected_status = case["expected_status"]
    expected_phrase = case.get("expected_phrase")
    follow_version = case.get("follow_version")
    expect_conflict = bool(case.get("expect_conflict"))

    versions = store.versions_for(product)
    default_ver = versions[-1] if versions else None

    t0 = time.perf_counter()
    ask_ver = version if (version is not None or arm == "C") else default_ver
    r1 = answer_mod.answer_question(store, settings, question=question, product=product, version=ask_ver)
    turns = [r1]
    if follow_version and r1["status"] == "clarify":
        r2 = answer_mod.answer_question(store, settings, question=question, product=product, version=follow_version)
        turns.append(r2)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    final = turns[-1]
    ev = final.get("evidence") or []
    target_ver = version or follow_version
    version_clean = (not target_ver) or all(e["version"] == target_ver for e in ev)
    grounded = bool(ev and ev[0]["text"] in final["answer"]) if final["status"] == "answered" else True

    if expected_status == "insufficient":
        ok = final["status"] == "insufficient" and len(ev) == 0
    elif expected_status == "clarify":
        clarified = r1["status"] == "clarify"
        has_conflict = bool(r1.get("conflicts"))
        if follow_version:
            ok = (
                clarified
                and len(turns) == 2
                and final["status"] == "answered"
                and version_clean
                and _phrase_ok(final["answer"], expected_phrase)
                and (not expect_conflict or has_conflict)
            )
        else:
            ok = clarified and (not expect_conflict or has_conflict)
    else:
        # expected_status == "answered"
        ok = (
            final["status"] == "answered"
            and version_clean
            and _phrase_ok(final["answer"], expected_phrase)
            and (version is not None or r1["status"] == "answered")
        )

    return {
        "id": case["id"],
        "category": case["category"],
        "product": product,
        "ok": bool(ok),
        "grounded": bool(grounded),
        "version_clean": bool(version_clean),
        "predicted_conflict": bool(r1.get("conflicts")),
        "expected_conflict": expect_conflict,
        "over_clarified": (expected_status == "answered" and version is None and r1["status"] == "clarify"),
        "status_turn1": r1["status"],
        "status_final": final["status"],
        "mode": final.get("mode", "extractive"),
        "ms": elapsed_ms,
    }


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    total = len(rows)
    correct = sum(r["ok"] for r in rows)
    tp = sum(1 for r in rows if r["predicted_conflict"] and r["expected_conflict"])
    fp = sum(1 for r in rows if r["predicted_conflict"] and not r["expected_conflict"])
    fn = sum(1 for r in rows if not r["predicted_conflict"] and r["expected_conflict"])
    prec = round(tp / (tp + fp), 4) if (tp + fp) else None
    rec = round(tp / (tp + fn), 4) if (tp + fn) else None
    f1 = round(2 * prec * rec / (prec + rec), 4) if (prec and rec) else 0.0

    inv_rows = [r for r in rows if r["category"] == "version_invariant_no_overclarify"]
    over_clar = sum(1 for r in inv_rows if r["over_clarified"])

    ans_rows = [r for r in rows if r["status_final"] == "answered"]
    grounded = sum(1 for r in ans_rows if r["grounded"])

    by_category: dict[str, dict[str, Any]] = {}
    for r in rows:
        cat = r["category"]
        entry = by_category.setdefault(cat, {"correct": 0, "total": 0})
        entry["total"] += 1
        if r["ok"]:
            entry["correct"] += 1
    for entry in by_category.values():
        entry["accuracy"] = round(entry["correct"] / entry["total"], 4)

    by_product: dict[str, dict[str, Any]] = {}
    for r in rows:
        prod = r["product"]
        entry = by_product.setdefault(prod, {"correct": 0, "total": 0})
        entry["total"] += 1
        if r["ok"]:
            entry["correct"] += 1
    for entry in by_product.values():
        entry["accuracy"] = round(entry["correct"] / entry["total"], 4)

    return {
        "correct": correct,
        "total": total,
        "accuracy": round(correct / total, 4) if total else 0.0,
        "conflict_tp_fp_fn": [tp, fp, fn],
        "conflict_precision": prec,
        "conflict_recall": rec,
        "conflict_f1": f1,
        "over_clarification": [over_clar, len(inv_rows)],
        "citation_grounded": [grounded, len(ans_rows)],
        "mean_ms": round(sum(r["ms"] for r in rows) / total, 2) if total else 0.0,
        "by_category": by_category,
        "by_product": by_product,
    }


def run_arm(store: Store, settings: Settings, cases: list[dict[str, Any]], arm: str) -> dict[str, Any]:
    original_chunks = store.chunks_in_scope

    def pooled(product: str, version: str) -> list[dict[str, Any]]:
        return [c for v in store.versions_for(product) for c in original_chunks(product, v)]

    rows: list[dict[str, Any]] = []
    with ExitStack() as stack:
        if arm == "A":
            stack.enter_context(patch.object(store, "chunks_in_scope", pooled))
        if arm != "C":
            stack.enter_context(patch.object(answer_mod, "detect_conflicts", return_value=[]))
        for case in cases:
            rows.append(_eval_case(store, settings, case, arm=arm))
    return {"summary": _summarize(rows), "failures": [r for r in rows if not r["ok"]][:20]}


def run_local_llm_eval(store: Store, db_path: Path, cases: list[dict[str, Any]], sample_size: int) -> dict[str, Any]:
    """Run a stratified sample through the local Qwen GGUF model (local-ai/infer.mjs)."""
    # Pick stratified answerable cases across products & categories
    wanted_cats = ["version_scoped_fact", "param_existence_positive", "param_existence_negative"]
    pool = [c for c in cases if c["category"] in wanted_cats]
    step = max(1, len(pool) // sample_size)
    sample = pool[::step][:sample_size]

    old_flag = os.environ.get("VL_LOCAL_QWEN")
    os.environ["VL_LOCAL_QWEN"] = "1"
    settings = Settings(db_path=db_path, retrieval_mode="hybrid")
    rows: list[dict[str, Any]] = []
    try:
        for case in sample:
            t0 = time.perf_counter()
            res = answer_mod.answer_question(
                store,
                settings,
                question=case["question"],
                product=case["product"],
                version=case["version"],
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ev = res.get("evidence") or []
            ver_ok = all(e["version"] == case["version"] for e in ev) if ev else False
            phrase_ok = _phrase_ok(res["answer"], case.get("expected_phrase"))
            rows.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "product": case["product"],
                    "version": case["version"],
                    "question": case["question"],
                    "mode": res["mode"],
                    "status": res["status"],
                    "version_clean": ver_ok,
                    "phrase_ok": phrase_ok,
                    "answer": res["answer"][:260],
                    "ms": ms,
                }
            )
    finally:
        if old_flag is None:
            os.environ.pop("VL_LOCAL_QWEN", None)
        else:
            os.environ["VL_LOCAL_QWEN"] = old_flag

    n = len(rows)
    model_used = sum(1 for r in rows if r["mode"] == "model")
    fallbacks = sum(1 for r in rows if r["mode"] == "extractive-fallback")
    passed = sum(1 for r in rows if r["phrase_ok"] and r["version_clean"])
    return {
        "model": "local-qwen-gguf",
        "sample_size": n,
        "model_answered": model_used,
        "fallbacks": fallbacks,
        "fallback_rate": round(fallbacks / n, 4) if n else 0.0,
        "version_clean_rate": round(sum(1 for r in rows if r["version_clean"]) / n, 4) if n else 0.0,
        "accuracy": round(passed / n, 4) if n else 0.0,
        "mean_ms": round(sum(r["ms"] for r in rows) / n, 2) if n else 0.0,
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-local-llm", action="store_true")
    parser.add_argument("--llm-sample", type=int, default=12)
    args = parser.parse_args()

    bench_path = Path(__file__).resolve().parent / "benchmark_200.json"
    cases = json.loads(bench_path.read_text(encoding="utf-8"))

    tmp_dir = tempfile.mkdtemp(prefix="vl_bench_")
    db_path = Path(tmp_dir) / "bench.db"
    subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / "ingest_sources.py"), "--db", str(db_path)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    store = Store(db_path)
    with store.connect() as conn:
        chunk_counts = {
            f"{r['product']} {r['version']}": r["cnt"]
            for r in conn.execute(
                "SELECT product, version, COUNT(*) AS cnt FROM chunks GROUP BY product, version ORDER BY product, version"
            ).fetchall()
        }
        doc_count = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]

    print(f"Corpus: {doc_count} docs, {sum(chunk_counts.values())} chunks across {len(chunk_counts)} product-versions")

    # 1. 3-Arm System Ablation (Hybrid retrieval)
    arms: dict[str, Any] = {}
    for arm in ("A", "B", "C"):
        clear_index_cache()
        settings = Settings(db_path=db_path, retrieval_mode="hybrid")
        arms[arm] = run_arm(store, settings, cases, arm)
        s = arms[arm]["summary"]
        print(
            f"[Arm {arm}] acc={s['correct']}/{s['total']} ({s['accuracy']*100:.1f}%) "
            f"conflict_F1={s['conflict_f1']} P={s['conflict_precision']} R={s['conflict_recall']} "
            f"over_clar={s['over_clarification']} mean_ms={s['mean_ms']}"
        )

    # 2. Retrieval Mode Ablation (BM25 vs Vector vs Hybrid RRF on Arm C)
    retrieval_ablation: dict[str, Any] = {}
    for mode in ("bm25", "vector", "hybrid"):
        clear_index_cache()
        settings = Settings(db_path=db_path, retrieval_mode=mode)
        res = run_arm(store, settings, cases, "C")
        retrieval_ablation[mode] = res["summary"]
        s = res["summary"]
        print(
            f"[Retrieval={mode:6s}] acc={s['correct']}/{s['total']} ({s['accuracy']*100:.1f}%) "
            f"conflict_F1={s['conflict_f1']} mean_ms={s['mean_ms']}"
        )

    report: dict[str, Any] = {
        "benchmark_file": str(bench_path.name),
        "benchmark_sha256": hashlib.sha256(bench_path.read_bytes()).hexdigest(),
        "corpus": {
            "documents": doc_count,
            "total_chunks": sum(chunk_counts.values()),
            "chunks_by_scope": chunk_counts,
        },
        "arms": arms,
        "retrieval_ablation": retrieval_ablation,
    }

    if args.with_local_llm:
        print(f"\nRunning Local Qwen GGUF benchmark on {args.llm_sample} stratified cases...")
        llm_res = run_local_llm_eval(store, db_path, cases, args.llm_sample)
        report["local_llm_eval"] = llm_res
        print(
            f"[Local Qwen] acc={llm_res['accuracy']*100:.1f}% "
            f"model_answered={llm_res['model_answered']}/{llm_res['sample_size']} "
            f"fallback_rate={llm_res['fallback_rate']*100:.1f}% "
            f"version_clean={llm_res['version_clean_rate']*100:.1f}% "
            f"mean_ms={llm_res['mean_ms']}"
        )

    out_path = Path(__file__).resolve().parent / "benchmark_200_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved full report to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
