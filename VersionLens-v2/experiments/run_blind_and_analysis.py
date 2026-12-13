"""Run the 40-question hand-written blind test, apples-to-apples Offline vs Local Qwen
comparison, and BM25 vs Hybrid RRF diff analysis.

Usage:
    python experiments/run_blind_and_analysis.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
EXP = ROOT / "experiments"
for p in (BACKEND, EXP):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import run_benchmark as rb  # noqa: E402
from core import answer as answer_mod  # noqa: E402
from core.config import Settings  # noqa: E402
from core.db import Store  # noqa: E402
from core.retrieval import clear_index_cache  # noqa: E402


def main() -> int:
    blind_path = EXP / "blind_test.json"
    bench_path = EXP / "benchmark_200.json"
    blind_cases = json.loads(blind_path.read_text(encoding="utf-8"))
    bench_cases = json.loads(bench_path.read_text(encoding="utf-8"))

    tmp_dir = tempfile.mkdtemp(prefix="vl_blind_")
    db_path = Path(tmp_dir) / "blind.db"
    subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / "ingest_sources.py"), "--db", str(db_path)],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    store = Store(db_path)

    # 1. Run 40-question hand-written blind test (Arm C, Hybrid RRF)
    clear_index_cache()
    settings_hybrid = Settings(db_path=db_path, retrieval_mode="hybrid")
    blind_res = rb.run_arm(store, settings_hybrid, blind_cases, "C")
    bs = blind_res["summary"]
    print(
        f"[Blind 40] acc={bs['correct']}/{bs['total']} ({bs['accuracy']*100:.1f}%) "
        f"conflict_F1={bs['conflict_f1']} P={bs['conflict_precision']} R={bs['conflict_recall']} "
        f"mean_ms={bs['mean_ms']}"
    )
    for cat, stats in bs["by_category"].items():
        print(f"  {cat:26s} {stats['correct']:2d}/{stats['total']:2d} ({stats['accuracy']*100:5.1f}%)")

    # 2. BM25 vs Hybrid diff on benchmark_200.json (exact cases where Hybrid != BM25)
    clear_index_cache()
    bm25_rows = {
        r["id"]: r
        for r in [
            rb._eval_case(store, Settings(db_path=db_path, retrieval_mode="bm25"), c, arm="C")
            for c in bench_cases
        ]
    }
    clear_index_cache()
    hyb_rows = {
        r["id"]: r
        for r in [
            rb._eval_case(store, Settings(db_path=db_path, retrieval_mode="hybrid"), c, arm="C")
            for c in bench_cases
        ]
    }
    case_by_id = {c["id"]: c for c in bench_cases}
    hybrid_wins = [
        {"id": cid, "category": case_by_id[cid]["category"], "product": case_by_id[cid]["product"], "question": case_by_id[cid]["question"]}
        for cid in case_by_id
        if hyb_rows[cid]["ok"] and not bm25_rows[cid]["ok"]
    ]
    bm25_wins = [
        {"id": cid, "category": case_by_id[cid]["category"], "product": case_by_id[cid]["product"], "question": case_by_id[cid]["question"]}
        for cid in case_by_id
        if bm25_rows[cid]["ok"] and not hyb_rows[cid]["ok"]
    ]
    print(f"\n[BM25 vs Hybrid Diff] hybrid_wins={len(hybrid_wins)} bm25_wins={len(bm25_wins)}")
    for w in hybrid_wins:
        print("  HYBRID WIN:", w["id"], w["category"], w["product"], "|", w["question"])

    # 3. Apples-to-apples Offline (Extractive) vs Local Qwen GGUF on the EXACT same 15 blind cases
    a2a_sample = [c for c in blind_cases if c["version"] is not None and c["expected_status"] == "answered"][:15]
    a2a_rows: list[dict[str, Any]] = []
    old_flag = os.environ.get("VL_LOCAL_QWEN")
    try:
        for case in a2a_sample:
            # Offline extractive
            os.environ["VL_LOCAL_QWEN"] = "0"
            t0 = time.perf_counter()
            r_off = answer_mod.answer_question(
                store, settings_hybrid, question=case["question"], product=case["product"], version=case["version"]
            )
            ms_off = round((time.perf_counter() - t0) * 1000.0, 2)
            ok_off = (
                r_off["status"] == "answered"
                and all(e["version"] == case["version"] for e in r_off["evidence"])
                and rb._phrase_ok(r_off["answer"], case["expected_phrase"])
            )

            # Local Qwen GGUF
            os.environ["VL_LOCAL_QWEN"] = "1"
            t1 = time.perf_counter()
            r_llm = answer_mod.answer_question(
                store, settings_hybrid, question=case["question"], product=case["product"], version=case["version"]
            )
            ms_llm = round((time.perf_counter() - t1) * 1000.0, 2)
            ok_llm = (
                r_llm["status"] == "answered"
                and all(e["version"] == case["version"] for e in r_llm["evidence"])
                and rb._phrase_ok(r_llm["answer"], case["expected_phrase"])
            )
            a2a_rows.append(
                {
                    "id": case["id"],
                    "product": case["product"],
                    "version": case["version"],
                    "question": case["question"],
                    "expected": case["expected_phrase"],
                    "offline_ok": ok_off,
                    "offline_ms": ms_off,
                    "llm_ok": ok_llm,
                    "llm_mode": r_llm["mode"],
                    "llm_ms": ms_llm,
                    "llm_answer": r_llm["answer"][:180],
                }
            )
    finally:
        if old_flag is None:
            os.environ.pop("VL_LOCAL_QWEN", None)
        else:
            os.environ["VL_LOCAL_QWEN"] = old_flag

    n_a2a = len(a2a_rows)
    a2a_summary = {
        "sample_size": n_a2a,
        "offline_correct": sum(r["offline_ok"] for r in a2a_rows),
        "offline_accuracy": round(sum(r["offline_ok"] for r in a2a_rows) / n_a2a, 4),
        "offline_mean_ms": round(sum(r["offline_ms"] for r in a2a_rows) / n_a2a, 2),
        "local_qwen_correct": sum(r["llm_ok"] for r in a2a_rows),
        "local_qwen_accuracy": round(sum(r["llm_ok"] for r in a2a_rows) / n_a2a, 4),
        "local_qwen_fallbacks": sum(1 for r in a2a_rows if r["llm_mode"] != "model"),
        "local_qwen_mean_ms": round(sum(r["llm_ms"] for r in a2a_rows) / n_a2a, 2),
    }
    print("\n[Apples-to-Apples 15-Case Comparison]", a2a_summary)

    report = {
        "blind_40": blind_res,
        "bm25_vs_hybrid_diff": {"hybrid_wins": hybrid_wins, "bm25_wins": bm25_wins},
        "apples_to_apples_offline_vs_local_qwen": {"summary": a2a_summary, "rows": a2a_rows},
    }
    out = EXP / "blind_and_analysis_report.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Saved report to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
