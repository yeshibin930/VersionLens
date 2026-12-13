"""Generate the 210-case multi-product, multi-conflict-type benchmark (benchmark_200.json).

Categories (210 total):
1. version_scoped_fact (55): Explicit-version factual Q&A across Python, Django, NumPy.
2. param_existence_positive (30): Parameter-presence checks where param EXISTS in that version.
3. param_existence_negative (30): Parameter-absence checks (both pre-addition versions & nonexistent traps).
4. conflict_param_addition (25): Unversioned questions on real cross-version API parameter additions.
5. conflict_support_status (15): Unversioned questions on support/deprecation/removal conflicts.
6. version_invariant_no_overclarify (20): Unversioned version-invariant questions (tests over-clarification).
7. unanswerable_hard_and_ood (35): Near-domain plausible traps + out-of-domain unanswerable questions.
"""

from __future__ import annotations

import json
from pathlib import Path


def build_cases() -> list[dict]:
    cases: list[dict] = []

    def add(
        category: str,
        product: str,
        version: str | None,
        question: str,
        *,
        expected_status: str,
        expected_phrase: str | None = None,
        follow_version: str | None = None,
        expect_conflict: bool = False,
        conflict_type: str | None = None,
    ) -> None:
        cases.append(
            {
                "id": f"VL-{len(cases) + 1:03d}",
                "category": category,
                "product": product,
                "version": version,
                "question": question,
                "expected_status": expected_status,
                "expected_phrase": expected_phrase,
                "follow_version": follow_version,
                "expect_conflict": expect_conflict,
                "conflict_type": conflict_type,
            }
        )

    # =========================================================================
    # 1. version_scoped_fact (55 cases: Python 3.11/3.12/3.13, Django 4.2/5.0/5.1, NumPy 1.26/2.0)
    # =========================================================================
    scoped_facts = [
        # Python sqlite3 (3.11 / 3.12 / 3.13)
        ("Python", "3.11", "What is the default sqlite3 timeout?", "five seconds"),
        ("Python", "3.12", "What is the default sqlite3 timeout?", "five seconds"),
        ("Python", "3.13", "What is the default sqlite3 timeout?", "five seconds"),
        ("Python", "3.11", "What is the default cached_statements value in sqlite3?", "128"),
        ("Python", "3.12", "What is the default cached_statements value in sqlite3?", "128"),
        ("Python", "3.13", "What is the default cached_statements value in sqlite3?", "128"),
        ("Python", "3.11", "What is the default value of check_same_thread in sqlite3?", "true"),
        ("Python", "3.12", "What is the default value of check_same_thread in sqlite3?", "true"),
        ("Python", "3.13", "What is the default value of check_same_thread in sqlite3?", "true"),
        ("Python", "3.11", "What is the default arraysize in sqlite3?", "1"),
        ("Python", "3.12", "What is the default arraysize in sqlite3?", "1"),
        ("Python", "3.13", "What is the default arraysize in sqlite3?", "1"),
        ("Python", "3.11", "What does sqlite3 iterdump return?", "sql source code"),
        ("Python", "3.12", "What does sqlite3 iterdump return?", "sql source code"),
        ("Python", "3.11", "What does fetchone return when no more rows are available?", "none"),
        ("Python", "3.12", "What does fetchone return when no more rows are available?", "none"),
        ("Python", "3.11", "What does fetchall return if no rows are available?", "empty list"),
        ("Python", "3.12", "What does fetchall return if no rows are available?", "empty list"),
        ("Python", "3.11", "What is sqlite3 rowcount for CTE queries?", "-1"),
        ("Python", "3.12", "What is sqlite3 rowcount for CTE queries?", "-1"),
        # Python distutils & cgi
        ("Python", "3.11", "Is distutils supported?", "deprecated"),
        ("Python", "3.12", "Is distutils supported?", "removed"),
        ("Python", "3.11", "Is the cgi module deprecated?", "deprecated"),
        ("Python", "3.12", "Is the cgi module deprecated?", "deprecated"),
        ("Python", "3.13", "Is the cgi module still supported?", "no longer"),
        # Python pathlib
        ("Python", "3.12", "What does Path.walk yield?", "dirpath"),
        ("Python", "3.13", "What does Path.walk yield?", "dirpath"),
        ("Python", "3.11", "What does Path.is_mount check?", "mount point"),
        ("Python", "3.12", "What does Path.is_mount check?", "mount point"),
        ("Python", "3.11", "What does Path.resolve do?", "absolute"),
        ("Python", "3.12", "What does Path.resolve do?", "absolute"),
        # Python datetime
        ("Python", "3.11", "What is datetime.MINYEAR?", "1"),
        ("Python", "3.12", "What is datetime.MINYEAR?", "1"),
        ("Python", "3.11", "What is datetime.MAXYEAR?", "9999"),
        ("Python", "3.12", "What is datetime.MAXYEAR?", "9999"),
        ("Python", "3.12", "Is datetime.utcnow deprecated?", "deprecated"),
        ("Python", "3.13", "Is datetime.utcnow deprecated?", "deprecated"),
        # Python asyncio
        ("Python", "3.11", "What does asyncio.sleep do?", "delay"),
        ("Python", "3.12", "What does asyncio.sleep do?", "delay"),
        ("Python", "3.12", "What does asyncio.TaskGroup provide?", "task"),
        ("Python", "3.13", "What does asyncio.TaskGroup provide?", "task"),
        # Django settings (4.2 / 5.0 / 5.1)
        ("Django", "4.2", "What is the default value of DEBUG in Django settings?", "false"),
        ("Django", "5.0", "What is the default value of DEBUG in Django settings?", "false"),
        ("Django", "5.1", "What is the default value of DEBUG in Django settings?", "false"),
        ("Django", "4.2", "What is the default value of SESSION_COOKIE_AGE in Django?", "1209600"),
        ("Django", "5.0", "What is the default value of SESSION_COOKIE_AGE in Django?", "1209600"),
        ("Django", "4.2", "What is the default value of LANGUAGE_CODE in Django?", "en-us"),
        ("Django", "5.0", "What is the default value of LANGUAGE_CODE in Django?", "en-us"),
        ("Django", "4.2", "What is the default value of DATA_UPLOAD_MAX_MEMORY_SIZE in Django?", "2621440"),
        ("Django", "5.0", "What is the default value of DATA_UPLOAD_MAX_MEMORY_SIZE in Django?", "2621440"),
        ("Django", "4.2", "What is the default value of SECURE_HSTS_SECONDS in Django?", "0"),
        # NumPy (1.26 / 2.0)
        ("NumPy", "1.26", "What does numpy.array create?", "array"),
        ("NumPy", "2.0", "What does numpy.array create?", "array"),
        ("NumPy", "1.26", "What does numpy.unique return?", "unique"),
        ("NumPy", "2.0", "What does numpy.linalg.solve compute?", "linear"),
    ]
    for prod, ver, q, phrase in scoped_facts:
        add("version_scoped_fact", prod, ver, q, expected_status="answered", expected_phrase=phrase)

    # =========================================================================
    # 2. param_existence_positive (30 cases: parameter IS present in specified version)
    # =========================================================================
    param_pos = [
        ("Python", "3.12", "Does sqlite3.connect accept the autocommit parameter?"),
        ("Python", "3.13", "Does sqlite3.connect accept the autocommit parameter?"),
        ("Python", "3.11", "Does sqlite3.connect accept the timeout parameter?"),
        ("Python", "3.12", "Does sqlite3.connect accept the check_same_thread parameter?"),
        ("Python", "3.12", "Does sqlite3.connect accept the cached_statements parameter?"),
        ("Python", "3.11", "Does sqlite3.connect accept the isolation_level parameter?"),
        ("Python", "3.11", "Does sqlite3.connect accept the uri parameter?"),
        ("Python", "3.12", "Does sqlite3.Connection.load_extension accept the entrypoint parameter?"),
        ("Python", "3.13", "Does sqlite3.Connection.load_extension accept the entrypoint parameter?"),
        ("Python", "3.13", "Does sqlite3.Connection.iterdump accept the filter parameter?"),
        ("Python", "3.12", "Does Path.glob accept the case_sensitive parameter?"),
        ("Python", "3.13", "Does Path.glob accept the case_sensitive parameter?"),
        ("Python", "3.13", "Does Path.glob accept the recurse_symlinks parameter?"),
        ("Python", "3.12", "Does Path.rglob accept the case_sensitive parameter?"),
        ("Python", "3.13", "Does Path.rglob accept the recurse_symlinks parameter?"),
        ("Python", "3.12", "Does Path.exists accept the follow_symlinks parameter?"),
        ("Python", "3.13", "Does Path.is_dir accept the follow_symlinks parameter?"),
        ("Python", "3.13", "Does Path.is_file accept the follow_symlinks parameter?"),
        ("Python", "3.13", "Does Path.read_text accept the newline parameter?"),
        ("Python", "3.12", "Does PurePath.match accept the case_sensitive parameter?"),
        ("Python", "3.12", "Does PurePath.relative_to accept the walk_up parameter?"),
        ("Python", "3.12", "Does asyncio.Task accept the eager_start parameter?"),
        ("Python", "3.13", "Does asyncio.Task accept the eager_start parameter?"),
        ("NumPy", "2.0", "Does numpy.asarray accept the copy parameter?"),
        ("NumPy", "2.0", "Does numpy.asarray accept the device parameter?"),
        ("NumPy", "1.26", "Does numpy.array accept the copy parameter?"),
        ("NumPy", "2.0", "Does numpy.array accept the copy parameter?"),
        ("NumPy", "1.26", "Does numpy.array accept the ndmin parameter?"),
        ("NumPy", "2.0", "Does numpy.unique accept the equal_nan parameter?"),
        ("NumPy", "2.0", "Does numpy.mean accept the keepdims parameter?"),
    ]
    for prod, ver, q in param_pos:
        add("param_existence_positive", prod, ver, q, expected_status="answered", expected_phrase="yes")

    # =========================================================================
    # 3. param_existence_negative (30 cases: parameter NOT present — pre-addition & nonexistent traps)
    # =========================================================================
    param_neg = [
        # Pre-addition version negatives (real version boundary!)
        ("Python", "3.11", "Does sqlite3.connect accept the autocommit parameter?"),
        ("Python", "3.11", "Does sqlite3.Connection.load_extension accept the entrypoint parameter?"),
        ("Python", "3.11", "Does sqlite3.Connection.iterdump accept the filter parameter?"),
        ("Python", "3.12", "Does sqlite3.Connection.iterdump accept the filter parameter?"),
        ("Python", "3.11", "Does Path.glob accept the case_sensitive parameter?"),
        ("Python", "3.11", "Does Path.glob accept the recurse_symlinks parameter?"),
        ("Python", "3.12", "Does Path.glob accept the recurse_symlinks parameter?"),
        ("Python", "3.11", "Does Path.rglob accept the case_sensitive parameter?"),
        ("Python", "3.12", "Does Path.rglob accept the recurse_symlinks parameter?"),
        ("Python", "3.11", "Does Path.exists accept the follow_symlinks parameter?"),
        ("Python", "3.11", "Does Path.is_dir accept the follow_symlinks parameter?"),
        ("Python", "3.12", "Does Path.is_dir accept the follow_symlinks parameter?"),
        ("Python", "3.11", "Does Path.is_file accept the follow_symlinks parameter?"),
        ("Python", "3.12", "Does Path.is_file accept the follow_symlinks parameter?"),
        ("Python", "3.11", "Does Path.read_text accept the newline parameter?"),
        ("Python", "3.12", "Does Path.read_text accept the newline parameter?"),
        ("Python", "3.11", "Does PurePath.match accept the case_sensitive parameter?"),
        ("Python", "3.11", "Does PurePath.relative_to accept the walk_up parameter?"),
        ("Python", "3.11", "Does asyncio.Task accept the eager_start parameter?"),
        ("NumPy", "1.26", "Does numpy.asarray accept the copy parameter?"),
        ("NumPy", "1.26", "Does numpy.asarray accept the device parameter?"),
        # Plausible nonexistent parameter traps (hallucination stress test)
        ("Python", "3.12", "Does sqlite3.connect accept the pool_size parameter?"),
        ("Python", "3.13", "Does sqlite3.connect accept the max_connections parameter?"),
        ("Python", "3.12", "Does sqlite3.connect accept the charset parameter?"),
        ("Python", "3.12", "Does Path.glob accept the max_depth parameter?"),
        ("Python", "3.13", "Does Path.read_text accept the buffer_size parameter?"),
        ("Python", "3.12", "Does asyncio.Task accept the priority parameter?"),
        ("NumPy", "2.0", "Does numpy.array accept the sparse parameter?"),
        ("NumPy", "1.26", "Does numpy.mean accept the skipna parameter?"),
        ("NumPy", "2.0", "Does numpy.unique accept the stable_hash parameter?"),
    ]
    for prod, ver, q in param_neg:
        add("param_existence_negative", prod, ver, q, expected_status="answered", expected_phrase="no")

    # =========================================================================
    # 4. conflict_param_addition (25 cases: unversioned -> must clarify with signature_param conflict)
    # =========================================================================
    param_conflicts = [
        ("Python", "Does sqlite3.connect accept the autocommit parameter?", "3.12", "yes"),
        ("Python", "Does sqlite3.connect accept the autocommit parameter?", "3.11", "no"),
        ("Python", "sqlite3.connect 接受 autocommit 参数吗？", "3.12", "支持"),
        ("Python", "sqlite3.connect 接受 autocommit 参数吗？", "3.11", "不支持"),
        ("Python", "Does sqlite3.Connection.load_extension accept the entrypoint parameter?", "3.12", "yes"),
        ("Python", "Does sqlite3.Connection.load_extension accept the entrypoint parameter?", "3.11", "no"),
        ("Python", "Does sqlite3.Connection.iterdump accept the filter parameter?", "3.13", "yes"),
        ("Python", "Does sqlite3.Connection.iterdump accept the filter parameter?", "3.12", "no"),
        ("Python", "Does Path.glob accept the case_sensitive parameter?", "3.12", "yes"),
        ("Python", "Does Path.glob accept the case_sensitive parameter?", "3.11", "no"),
        ("Python", "Does Path.glob accept the recurse_symlinks parameter?", "3.13", "yes"),
        ("Python", "Does Path.glob accept the recurse_symlinks parameter?", "3.12", "no"),
        ("Python", "Does Path.rglob accept the case_sensitive parameter?", "3.12", "yes"),
        ("Python", "Does Path.rglob accept the recurse_symlinks parameter?", "3.13", "yes"),
        ("Python", "Does Path.exists accept the follow_symlinks parameter?", "3.12", "yes"),
        ("Python", "Does Path.is_dir accept the follow_symlinks parameter?", "3.13", "yes"),
        ("Python", "Does Path.is_file accept the follow_symlinks parameter?", "3.13", "yes"),
        ("Python", "Does Path.read_text accept the newline parameter?", "3.13", "yes"),
        ("Python", "Does PurePath.match accept the case_sensitive parameter?", "3.12", "yes"),
        ("Python", "Does PurePath.relative_to accept the walk_up parameter?", "3.12", "yes"),
        ("Python", "Does asyncio.Task accept the eager_start parameter?", "3.12", "yes"),
        ("NumPy", "Does numpy.asarray accept the copy parameter?", "2.0", "yes"),
        ("NumPy", "Does numpy.asarray accept the copy parameter?", "1.26", "no"),
        ("NumPy", "Does numpy.asarray accept the device parameter?", "2.0", "yes"),
        ("NumPy", "Does numpy.asarray accept the device parameter?", "1.26", "no"),
    ]
    for prod, q, follow, phrase in param_conflicts:
        add(
            "conflict_param_addition",
            prod,
            None,
            q,
            expected_status="clarify",
            expected_phrase=phrase,
            follow_version=follow,
            expect_conflict=True,
            conflict_type="signature_param",
        )

    # =========================================================================
    # 5. conflict_support_status (15 cases: unversioned support/deprecation/removal conflicts)
    # =========================================================================
    support_conflicts = [
        ("Python", "Is distutils supported?", "3.12", "removed"),
        ("Python", "Is distutils still available?", "3.11", "deprecated"),
        ("Python", "Does Python support the distutils module?", "3.12", "removed"),
        ("Python", "Does the standard library still support distutils?", "3.12", "removed"),
        ("Python", "distutils 模块还支持吗？", "3.12", "removed"),
        ("Python", "Is the cgi module still supported?", "3.13", "no longer"),
        ("Python", "Is the cgi module still available?", "3.11", "deprecated"),
        ("Python", "Does Python still support cgi?", "3.13", "no longer"),
        ("Python", "cgi 模块是否仍受支持？", "3.13", "no longer"),
        ("Python", "Is cgi deprecated or removed?", "3.12", "deprecated"),
        ("Python", "Is distutils deprecated or removed?", "3.11", "deprecated"),
        ("Python", "Can I still use distutils in Python?", "3.12", "removed"),
        ("Python", "Can I still use the cgi module in Python?", "3.13", "no longer"),
        ("Python", "Has distutils been removed?", "3.12", "removed"),
        ("Python", "Has the cgi module been removed?", "3.13", "no longer"),
    ]
    for prod, q, follow, phrase in support_conflicts:
        add(
            "conflict_support_status",
            prod,
            None,
            q,
            expected_status="clarify",
            expected_phrase=phrase,
            follow_version=follow,
            expect_conflict=True,
            conflict_type="support",
        )

    # =========================================================================
    # 6. version_invariant_no_overclarify (20 cases: same across versions -> answer directly)
    # =========================================================================
    invariant_cases = [
        ("Python", "Does sqlite3.connect accept the timeout parameter?", "yes"),
        ("Python", "Does sqlite3.connect accept the check_same_thread parameter?", "yes"),
        ("Python", "Does sqlite3.connect accept the cached_statements parameter?", "yes"),
        ("Python", "Does sqlite3.connect accept the isolation_level parameter?", "yes"),
        ("Python", "Does sqlite3.connect accept the uri parameter?", "yes"),
        ("Python", "What does sqlite3 iterdump return?", "sql source code"),
        ("Python", "What does fetchone return when no more rows are available?", "none"),
        ("Python", "What does fetchall return if no rows are available?", "empty list"),
        ("Python", "What is sqlite3 rowcount for CTE queries?", "-1"),
        ("Python", "What does Path.is_mount check?", "mount point"),
        ("Python", "What is datetime.MINYEAR?", "1"),
        ("Python", "What is datetime.MAXYEAR?", "9999"),
        ("NumPy", "Does numpy.array accept the copy parameter?", "yes"),
        ("NumPy", "Does numpy.array accept the dtype parameter?", "yes"),
        ("NumPy", "Does numpy.array accept the ndmin parameter?", "yes"),
        ("NumPy", "Does numpy.array accept the subok parameter?", "yes"),
        ("NumPy", "Does numpy.unique accept the equal_nan parameter?", "yes"),
        ("NumPy", "Does numpy.mean accept the keepdims parameter?", "yes"),
        ("NumPy", "Does numpy.mean accept the axis parameter?", "yes"),
        ("NumPy", "What does numpy.linalg.solve compute?", "linear"),
    ]
    for prod, q, phrase in invariant_cases:
        add(
            "version_invariant_no_overclarify",
            prod,
            None,
            q,
            expected_status="answered",
            expected_phrase=phrase,
            expect_conflict=False,
        )

    # =========================================================================
    # 7. unanswerable_hard_and_ood (35 cases: near-domain plausible traps + OOD)
    # =========================================================================
    unanswerable = [
        # Near-domain plausible traps (nonexistent APIs/settings in real products)
        ("Python", "3.12", "How do I enable sqlite3 distributed sharding quorum?"),
        ("Python", "3.11", "What is the default sqlite3_cluster_heartbeat_interval?"),
        ("Python", "3.12", "How does pathlib.QuantumPath encrypt symlinks?"),
        ("Python", "3.13", "What is asyncio.hyperthread_affinity default?"),
        ("Python", "3.12", "How to configure datetime.lunar_ephemeris_drift?"),
        ("Python", "3.11", "What is the default cgi_graphql_federation_port?"),
        ("Python", "3.13", "How to tune sqlite3_gpu_accelerated_btree?"),
        ("Python", "3.12", "What does pathlib.Path.decompress_zstd_archive return?"),
        ("Django", "5.0", "What is the default value of DJANGO_QUANTUM_SHARD_KEY?"),
        ("Django", "4.2", "How to configure BLOCKCHAIN_CONSENSUS_BACKEND in Django?"),
        ("Django", "5.1", "What is the default KUBERNETES_POD_AUTOSCALE_RATIO in Django?"),
        ("Django", "5.0", "What is the default GRPC_PROTOBUF_MESH_PORT in Django?"),
        ("Django", "4.2", "How does NEURAL_CACHE_EVICTION_POLICY work in Django?"),
        ("NumPy", "2.0", "How does numpy.quantum_entangle_tensor allocate qubits?"),
        ("NumPy", "1.26", "What is the default CUDA_WARP_SCHEDULER in numpy.array?"),
        ("NumPy", "2.0", "How to configure numpy.distributed_raft_consensus?"),
        ("NumPy", "1.26", "What does numpy.blockchain_merkle_sum compute?"),
        ("NumPy", "2.0", "How to enable numpy.photonic_matmul_kernel?"),
        # Out-of-domain questions
        ("Python", "3.11", "What is the lunar oxygen quota?"),
        ("Python", "3.12", "How to configure kubernetes ingress?"),
        ("Python", "3.12", "What is the orbital period of Mars?"),
        ("Python", "3.11", "What is the capital of Norway?"),
        ("Python", "3.12", "How does nginx route traffic?"),
        ("Python", "3.11", "What is the boiling point of nitrogen?"),
        ("Python", "3.11", "Which Terraform provider manages Azure?"),
        ("Python", "3.12", "How do I deploy a Redis cluster?"),
        ("Python", "3.13", "What is the recipe for sourdough focaccia?"),
        ("Django", "5.0", "How do I tune Kafka consumer partition rebalance?"),
        ("Django", "4.2", "What is the atomic mass of tungsten?"),
        ("Django", "5.1", "How to configure Envoy proxy circuit breakers?"),
        ("Django", "5.0", "Who won the 1998 FIFA World Cup?"),
        ("NumPy", "2.0", "How do I set up Prometheus alertmanager rules?"),
        ("NumPy", "1.26", "What is the distance between Earth and Betelgeuse?"),
        ("NumPy", "2.0", "How to configure BGP peering on Cisco IOS?"),
        ("NumPy", "1.26", "What is the standard voltage of household outlets in Japan?"),
    ]
    for prod, ver, q in unanswerable:
        add("unanswerable_hard_and_ood", prod, ver, q, expected_status="insufficient")

    assert len(cases) == 210, f"expected 210 cases, got {len(cases)}"
    return cases


def main() -> int:
    out = Path(__file__).resolve().parent / "benchmark_200.json"
    cases = build_cases()
    out.write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    by_cat: dict[str, int] = {}
    by_prod: dict[str, int] = {}
    for c in cases:
        by_cat[c["category"]] = by_cat.get(c["category"], 0) + 1
        by_prod[c["product"]] = by_prod.get(c["product"], 0) + 1
    print(f"Wrote {len(cases)} cases to {out}")
    print("By category:", by_cat)
    print("By product:", by_prod)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
