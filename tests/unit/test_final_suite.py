from __future__ import annotations

import copy
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from experiments import final_suite as suite
from experiments.common import canonical_json, sha256_file
from experiments.r15_data import atomic_write_record_v3, record_path_v3

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "docs/final-experiments/final-suite-config.json"


@pytest.fixture
def config() -> dict[str, Any]:
    value = suite.load_config(CONFIG)
    value["namespace"] = "sigma-final-test-pilot-v1"
    value["pilot_namespace"] = value["namespace"]
    value["master_seed"] = "synthetic-final-suite-test-only"
    return value


def test_frozen_plan_has_every_required_case_once() -> None:
    config = suite.load_config(CONFIG)
    cases = list(suite.iter_cases(config))
    assert Counter(case["phase"] for case in cases) == config["expected_counts"]
    assert len(cases) == 88_864
    assert len({case["run_key"] for case in cases}) == len(cases)
    assert (
        sum(count for phase, count in config["expected_counts"].items() if phase.startswith("B"))
        == 8_512
    )
    assert config["analysis"]["paired_test"]["replicates"] == 10_000
    assert len(config["analysis"]["dependency_pairs"]) == 6


def test_execution_randomizes_whole_paired_blocks(config: dict[str, Any]) -> None:
    cases = [
        suite._case(config, "D1", {"suite": name, "bytes": size, "corpus": "uniform"}, rep)
        for size in (64, 1024)
        for rep in range(3)
        for name in ("SHA256", "SHA512", "REFERENCE_IAP_V3")
    ]
    ordered = suite.ordered_cases(config, cases)
    assert ordered == suite.ordered_cases(config, list(reversed(cases)))
    assert {case["run_key"] for case in ordered} == {case["run_key"] for case in cases}
    seen = []
    for offset in range(0, len(ordered), 3):
        members = ordered[offset : offset + 3]
        assert (
            len(
                {
                    (case["factors"]["bytes"], case["replicate_id"], case["message_id"])
                    for case in members
                }
            )
            == 1
        )
        assert len({case["factors"]["suite"] for case in members}) == 3
        seen.append((members[0]["factors"]["bytes"], members[0]["replicate_id"]))
    assert len(set(seen)) == 6


@pytest.mark.parametrize(
    "field,value",
    [
        ("workers_max", True),
        ("max_input_bytes", True),
        ("wall_seconds", float("nan")),
        ("rss_sampling_seconds", float("inf")),
    ],
)
def test_config_rejects_bool_and_nonfinite_limits(
    config: dict[str, Any], tmp_path: Path, field: str, value: Any
) -> None:
    config["limits"][field] = value
    path = tmp_path / "bad-config.json"
    path.write_text(json.dumps(config))
    with pytest.raises(ValueError, match=r"bool|finite"):
        suite.load_config(path)


@pytest.mark.parametrize("change", ["planned", "matrix", "namespace"])
def test_config_rejects_changed_counts_or_namespace(config: dict[str, Any], change: str) -> None:
    if change == "planned":
        config["performance_planned"] -= 1
    elif change == "matrix":
        config["differential"]["pairs_per_cell"] += 1
    else:
        config["namespace"] = "r15-confirmatory"
    with pytest.raises(ValueError, match=r"planned|counts|namespace"):
        suite.validate_config(config)


def test_v3_process_primitive_counts_are_explicitly_unavailable(config: dict[str, Any]) -> None:
    def forbidden() -> Any:
        raise AssertionError("a partial parent-only capture must not run")

    result = suite._primitive_counts(
        "DEEP_V3", b"synthetic", config, {"backend": "process-2"}, operation=forbidden
    )
    assert "primitive_calls" not in result
    assert "cross-process" in result["primitive_count_reason"]


@pytest.mark.parametrize("corpus", ("uniform", "counter", "alternating"))
def test_inputs_are_chunk_invariant_and_pair_ids_exclude_suite(
    config: dict[str, Any], corpus: str
) -> None:
    factors: dict[str, Any] = {"suite": "SHA256", "bytes": 100_003, "corpus": corpus}
    first = suite._case(config, "D1", factors, 3)
    second = suite._case(config, "D1", {**factors, "suite": "REFERENCE_IAP_V3"}, 3)
    assert first["message_id"] == second["message_id"]
    assert first["run_key"] != second["run_key"]
    expected = suite.message_bytes(config, first)
    for chunk in (1, 7, 4096, 65536, 1 << 20):
        assert (
            b"".join(
                suite.message_chunks(config, first["message_id"], factors["bytes"], corpus, chunk)
            )
            == expected
        )
    other = suite._case(config, "D1", factors, 4)
    assert suite.message_bytes(config, other) != expected


@pytest.mark.parametrize("name", suite.load_config(CONFIG)["differential"]["suites"])
def test_all_seventeen_diffusion_adapters_publish_raw_projection(
    config: dict[str, Any], name: str, tmp_path: Path
) -> None:
    case = suite._case(config, "D1", {"suite": name, "bytes": 64, "corpus": "uniform"}, 0)
    result = suite.execute_case(case, config, tmp_path, tmp_path)
    metrics = result["raw_metrics"]
    assert result["status"] == "success"
    assert metrics["projection_bits"] == 256
    assert len(bytes.fromhex(metrics["projection_difference_hex"])) == 32
    assert metrics["normalized_hamming"] == metrics["projection_changed_bits"] / 256
    assert metrics["output_bytes_left"] >= 32
    if name not in config["suites"]["standard"]:
        assert metrics["matched_trace_coverage"]["matched"] >= 1
        assert metrics["anchor_changed"] is True


@pytest.mark.parametrize("name", suite._sigma_suites(suite.load_config(CONFIG)))
def test_conformance_and_independent_consumers_cover_twelve_suites(
    config: dict[str, Any], name: str, tmp_path: Path
) -> None:
    case = suite._case(config, "C1", {"suite": name, "bytes": 64}, 1)
    result = suite.execute_case(case, config, tmp_path, tmp_path)
    assert result["status"] == "success"
    assert result["raw_metrics"]["checks"]["independent"] is True
    assert result["raw_metrics"]["checks"]["irregular_io"] is True


@pytest.mark.parametrize("name", ("lightweight-v2-2", "REFERENCE_IAP_V3", "DEEP_VECTOR_HISTORY_V3"))
@pytest.mark.parametrize("corruption", ("message", "domain", "state", "wire"))
def test_corruptions_follow_full_verify_guarantees(
    config: dict[str, Any], name: str, corruption: str, tmp_path: Path
) -> None:
    case = suite._case(config, "C2", {"suite": name, "bytes": 64, "corruption": corruption}, 0)
    result = suite.execute_case(case, config, tmp_path, tmp_path)
    assert result["raw_metrics"]["rejected"] is True


@pytest.mark.parametrize(
    "phase,name",
    (
        ("B1", "SHA256"),
        ("B1", "REFERENCE_IAP_V3"),
        ("B2", "SHAKE256-512"),
        ("B3", "simultaneous-v2-2"),
        ("B3", "REFERENCE_IAP_HISTORY_V3"),
        ("B4", "lightweight-v2-2"),
        ("B4", "REFERENCE_IAP_V3"),
        ("B5", "DEEP_HISTORY_V3"),
        ("B7", "REFERENCE_IAP_HISTORY_V3"),
        ("B8", "paranoid-deep-v2-2"),
    ),
)
def test_benchmark_operations_have_separate_native_metrics(
    config: dict[str, Any], phase: str, name: str, tmp_path: Path
) -> None:
    case = suite._case(
        config,
        phase,
        {"suite": name, "bytes": 64, "chunk_bytes": 7, "warmups": 1, "backend": "serial"},
        0,
    )
    metrics = suite.execute_case(case, config, tmp_path, tmp_path)["raw_metrics"]
    assert metrics["wall_time_ns"] > 0
    assert metrics["cpu_time_ns"] >= 0
    assert metrics["cpu_time_ns"] == metrics["worker_cpu_time_ns"] + metrics["child_cpu_time_ns"]
    assert metrics["input_bytes"] == 64
    assert metrics["output_bytes"] >= 32
    if phase == "B3":
        assert "finalize_time_ns" in metrics
        assert "checkpoint_time_ns" in metrics
    if phase == "B7":
        assert metrics["python_peak_bytes"] > 0
        assert "not comparable" in metrics["timing_interpretation"]


def test_b8_selection_is_bounded_distinct_and_cached(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    design = next(item for item in config["performance"] if item["id"] == "B8")
    design["repetitions_per_cell"] = 2
    calls: list[int] = []

    def derive(*_args: Any) -> Any:
        index = len(calls)
        calls.append(index)
        return SimpleNamespace(
            target_round=(2, 12, 22)[index % 3], state_count=2 + (index // 3) % 3
        )

    monkeypatch.setattr(suite, "prepare_binding_v3", lambda *_args: None)
    monkeypatch.setattr(suite, "derive_trajectory_parameters", derive)
    first = suite.select_b8_inputs(config, "REFERENCE_IAP_V3", 64, tmp_path)
    assert first["candidates"] == 18
    assert all(len(indices) == 2 for indices in first["selected"].values())
    assert len({index for indices in first["selected"].values() for index in indices}) == 18
    assert suite.select_b8_inputs(config, "REFERENCE_IAP_V3", 64, tmp_path) == first
    assert len(calls) == 18


def test_missing_b8_stratum_has_terminal_na(config: dict[str, Any], tmp_path: Path) -> None:
    config["limits"]["selection_cap"] = 0
    case = suite._case(
        config,
        "B8",
        {"suite": "REFERENCE_IAP_V3", "bytes": 64, "t_bin": [2, 11], "state_count": 2},
        0,
    )
    result = suite.execute_case(case, config, tmp_path, tmp_path)
    assert result["status"] == "not-applicable"
    assert result["raw_metrics"]["selection_candidates"] == 0


def _selection_fixture(
    config: dict[str, Any], workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, Any]:
    calls: list[int] = []

    def derive(*_args: Any) -> Any:
        index = len(calls)
        calls.append(index)
        return SimpleNamespace(
            target_round=(2, 12, 22)[index % 3], state_count=2 + (index // 3) % 3
        )

    monkeypatch.setattr(suite, "prepare_binding_v3", lambda *_: None)
    monkeypatch.setattr(suite, "derive_trajectory_parameters", derive)
    return suite.select_b8_inputs(config, "REFERENCE_IAP_V3", 64, workspace)


@pytest.mark.parametrize(
    "change",
    [
        "suite",
        "bytes",
        "namespace",
        "runner_sha256",
        "candidates",
        "duplicate",
        "cross-stratum",
        "missing-stratum",
        "bool-index",
        "out-of-range",
        "digest",
    ],
)
def test_selector_rejects_resealed_wrong_identity_and_indices(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    value = _selection_fixture(config, tmp_path, monkeypatch)
    keys = sorted(value["selected"])
    if change in {"suite", "namespace", "runner_sha256"}:
        value[change] = "WRONG"
    elif change == "bytes":
        value["bytes"] = 0
    elif change == "candidates":
        value["candidates"] = 0
    elif change == "duplicate":
        value["selected"][keys[0]][:2] = [7, 7]
    elif change == "cross-stratum":
        value["selected"][keys[1]][0] = value["selected"][keys[0]][0]
    elif change == "missing-stratum":
        del value["selected"][keys[0]]
    elif change == "bool-index":
        value["selected"][keys[0]][0] = True
    elif change == "out-of-range":
        value["selected"][keys[0]][-1] = value["candidates"]
    value["selection_sha256"] = "WRONG" if change == "digest" else suite._selection_digest(value)
    path = suite._selection_path(config, "REFERENCE_IAP_V3", 64, tmp_path)
    before = canonical_json(value) + b"\n"
    path.write_bytes(before)
    with pytest.raises(ValueError, match="B8"):
        suite.select_b8_inputs(config, "REFERENCE_IAP_V3", 64, tmp_path)
    assert path.read_bytes() == before


def _selection_record_metrics(
    config: dict[str, Any], selection: dict[str, Any], case: dict[str, Any]
) -> dict[str, Any]:
    f = case["factors"]
    lo, hi = f["t_bin"]
    indices = selection["selected"][f"{lo}-{hi}/{f['state_count']}"]
    return {
        "selection_sha256": selection["selection_sha256"],
        "selection_id": f"{f['suite']}/{f['bytes']}/{suite.config_digest(config)}",
        "selection_candidates": selection["candidates"],
        "selection_available": len(indices),
        "selection_population_estimate": False,
        "selection_time_ns": selection["selection_time_ns"],
        "selection_candidate": indices[case["replicate_id"]],
        "target_round": lo,
        "state_count": f["state_count"],
        "wall_time_ns": 10,
        "worker_cpu_time_ns": 1,
        "child_cpu_time_ns": 0,
        "cpu_time_ns": 1,
        "input_bytes": f["bytes"],
        "output_bytes": 128,
    }


def test_b8_auditor_binds_exact_candidate_and_logical_selection(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection = _selection_fixture(config, tmp_path, monkeypatch)
    case = suite._case(
        config,
        "B8",
        {"suite": "REFERENCE_IAP_V3", "bytes": 64, "t_bin": [2, 11], "state_count": 2},
        0,
    )
    metrics = _selection_record_metrics(config, selection, case)
    case, manifest = _record_fixture(config, tmp_path, case, metrics)
    summary = suite.audit_suite(tmp_path, config, manifest, cases=[case])
    assert summary["selection_bindings"][metrics["selection_id"]] == selection["selection_sha256"]
    metrics["selection_candidate"] = selection["selected"]["2-11/2"][1]
    _rewrite_record(
        tmp_path,
        config,
        case,
        {
            "raw_metrics": metrics,
            "message_id": f"{config['namespace']}/B8-selection/64/{metrics['selection_candidate']}",
        },
    )
    with pytest.raises(ValueError, match="candidate differs"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case])


def test_b8_logical_digest_ignores_timing_but_detects_resealed_selection_change(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    selection = _selection_fixture(config, tmp_path, monkeypatch)
    case = suite._case(
        config,
        "B8",
        {"suite": "REFERENCE_IAP_V3", "bytes": 64, "t_bin": [2, 11], "state_count": 2},
        0,
    )
    case, manifest = _record_fixture(
        config, tmp_path, case, _selection_record_metrics(config, selection, case)
    )
    path = suite._selection_path(config, "REFERENCE_IAP_V3", 64, tmp_path)
    selection["selection_time_ns"] += 1000
    assert suite._selection_digest(selection) == selection["selection_sha256"]
    path.write_bytes(canonical_json(selection) + b"\n")
    assert suite.audit_suite(tmp_path, config, manifest, cases=[case])["integrity_passed"]
    a, b = selection["selected"]["2-11/2"], selection["selected"]["12-21/2"]
    a[0], b[0] = b[0], a[0]
    selection["selection_sha256"] = suite._selection_digest(selection)
    path.write_bytes(canonical_json(selection) + b"\n")
    with pytest.raises(ValueError, match="bind verified selection"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case])


def test_controls_use_real_capture_and_require_frozen_wall_calibration(
    config: dict[str, Any], tmp_path: Path
) -> None:
    factors = {
        "suite": "REFERENCE_IAP_V3",
        "bytes": 64,
        "control": "iterated-sha512",
        "condition": "primitive-calls",
    }
    case = suite._case(config, "CONTROL", factors, 0)
    metrics = suite.execute_case(case, config, tmp_path, tmp_path)["raw_metrics"]
    assert metrics["primitive_calls"]
    assert metrics["call_difference"] == 0
    assert metrics["instrumentation_outside_timing"] is True
    config["cost_controls"]["wall_iterations"] = {}
    wall = suite._case(config, "CONTROL", {**factors, "condition": "wall-budget"}, 0)
    with pytest.raises(ValueError, match="calibration"):
        suite.execute_case(wall, config, tmp_path, tmp_path)


def _record_fixture(
    config: dict[str, Any],
    workspace: Path,
    case: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    case = case or suite._case(
        config, "D1", {"suite": "SHA256", "bytes": 64, "corpus": "uniform"}, 0
    )
    manifest = suite.prepare_manifest(config, None, ROOT / "constraints/r14-v3-py313.txt")
    environment = workspace / "environment.json"
    environment.write_bytes(
        canonical_json(
            suite._capture_acquisition_environment(workspace, config, manifest, pilot=True)
        )
        + b"\n"
    )
    metrics = (
        metrics
        if metrics is not None
        else suite.execute_case(case, config, workspace, workspace)["raw_metrics"]
    )
    record = {
        "schema": suite.RECORD_SCHEMA,
        "namespace": config["namespace"],
        "run_key": case["run_key"],
        "phase": case["phase"],
        "attack_id": case["phase"],
        "cell_id": case["case_id"],
        "replicate_id": case["replicate_id"],
        "case_factors": case["factors"],
        "planned_message_id": case["message_id"],
        "message_id": case["message_id"],
        "status": "success",
        "raw_metrics": metrics,
        **suite._bindings(manifest, sha256_file(environment)),
    }
    if "selection_candidate" in metrics:
        record["message_id"] = (
            f"{config['namespace']}/B8-selection/{case['factors']['bytes']}/{metrics['selection_candidate']}"
        )
    atomic_write_record_v3(workspace, suite._key(case, config), record)
    return case, manifest


def _rewrite_record(
    workspace: Path, config: dict[str, Any], case: dict[str, Any], changes: dict[str, Any]
) -> None:
    path = record_path_v3(workspace, suite._key(case, config))
    record = json.loads(path.read_text())
    record.update(changes)
    path.write_bytes(canonical_json(record) + b"\n")
    receipt = suite.receipt_path_v3(workspace, suite._key(case, config))
    value = json.loads(receipt.read_text())
    value["record_sha256"] = sha256_file(path)
    receipt.write_bytes(canonical_json(value) + b"\n")


@pytest.mark.parametrize(
    "field,value",
    [
        ("attack_id", "WRONG"),
        ("cell_id", "WRONG"),
        ("replicate_id", True),
        ("replicate_id", False),
        ("raw_metrics", {}),
    ],
)
def test_auditor_rejects_resealed_false_identity_or_empty_success(
    config: dict[str, Any], tmp_path: Path, field: str, value: Any
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    _rewrite_record(tmp_path, config, case, {field: value})
    with pytest.raises(ValueError, match=r"identity|metric|projection"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case])
    with pytest.raises(ValueError, match=r"identity|metric|projection"):
        suite.run_suite(tmp_path, config, manifest, pilot_cases=[case])


@pytest.mark.parametrize("field,value", [("schema", "WRONG"), ("record_path", "raw/WRONG.json")])
def test_auditor_rejects_receipt_schema_and_path_even_with_correct_hash(
    config: dict[str, Any], tmp_path: Path, field: str, value: str
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    path = suite.receipt_path_v3(tmp_path, suite._key(case, config))
    receipt = json.loads(path.read_text())
    receipt[field] = value
    path.write_bytes(canonical_json(receipt) + b"\n")
    with pytest.raises(ValueError, match="receipt schema/identity/path"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case])


@pytest.mark.parametrize("change", ["width", "count", "ratio", "bool"])
def test_auditor_rejects_self_inconsistent_resealed_diffusion(
    config: dict[str, Any], tmp_path: Path, change: str
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    metrics = suite.execute_case(case, config, tmp_path, tmp_path)["raw_metrics"]
    if change == "width":
        metrics["projection_difference_hex"] = "00" * 31
    elif change == "count":
        metrics["projection_changed_bits"] += 1
    elif change == "ratio":
        metrics["normalized_hamming"] += 0.1
    else:
        metrics["projection_bits"] = True
    _rewrite_record(tmp_path, config, case, {"raw_metrics": metrics})
    with pytest.raises(ValueError, match=r"D1|projection"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case])


@pytest.mark.parametrize("phase", ["C1", "C2", "B1"])
def test_success_requires_phase_specific_checks_and_measurements(
    config: dict[str, Any], tmp_path: Path, phase: str
) -> None:
    name = "SHA256" if phase == "B1" else "lightweight-v2-2"
    case = suite._case(config, phase, {"suite": name, "bytes": 64, "corruption": "message"}, 1)
    metrics = suite.execute_case(case, config, tmp_path, tmp_path)["raw_metrics"]
    suite._validate_success_metrics(case, config, metrics)
    with pytest.raises(ValueError):
        suite._validate_success_metrics(case, config, {})


@pytest.mark.parametrize("field", ["storage", "affinity"])
def test_resume_rejects_acquisition_invariant_drift(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    original = suite._capture_acquisition_environment

    def drift(*args: Any, **kwargs: Any) -> dict[str, Any]:
        value = original(*args, **kwargs)
        value["resume_invariants"][field] = (
            {"device": "another disk"} if field == "storage" else [999999]
        )
        return value

    monkeypatch.setattr(suite, "_capture_acquisition_environment", drift)
    with pytest.raises(ValueError, match="environment drift"):
        suite.run_suite(tmp_path, config, manifest, pilot_cases=[case])
    assert suite.audit_suite(tmp_path, config, manifest, cases=[case])["integrity_passed"]


def test_copied_dataset_can_be_audited_but_not_extended(
    config: dict[str, Any], tmp_path: Path
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    case, manifest = _record_fixture(config, source)
    copied = tmp_path / "copied"
    shutil.copytree(source, copied)
    assert suite.audit_suite(copied, config, manifest, cases=[case])["integrity_passed"]
    with pytest.raises(ValueError, match="environment drift"):
        suite.run_suite(copied, config, manifest, pilot_cases=[case])


def test_auditor_accepts_exact_cases_and_rejects_tamper(
    config: dict[str, Any], tmp_path: Path
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    summary = suite.audit_suite(tmp_path, config, manifest, cases=[case])
    assert summary["integrity_passed"] is True
    assert summary["observed_records"] == 1
    path = record_path_v3(tmp_path, suite._key(case, config))
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="hash mismatch"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case])


def test_auditor_reports_missing_cases_without_false_pass(
    config: dict[str, Any], tmp_path: Path
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    other = suite._case(config, "D1", {**case["factors"], "suite": "SHA512"}, 0)
    result = suite.audit_suite(
        tmp_path, config, manifest, require_complete=False, cases=[case, other]
    )
    assert result["integrity_passed"] is False
    assert result["missing_run_keys"] == [other["run_key"]]
    with pytest.raises(ValueError, match="incomplete"):
        suite.audit_suite(tmp_path, config, manifest, cases=[case, other])


def test_resume_rejects_environment_from_another_manifest(
    config: dict[str, Any], tmp_path: Path
) -> None:
    case, manifest = _record_fixture(config, tmp_path)
    (tmp_path / "environment.json").write_text("{}\n")
    with pytest.raises(ValueError, match="different config/manifest"):
        suite.run_suite(tmp_path, config, manifest, pilot_cases=[case])


def test_new_workspace_records_openssl_isa_and_storage(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = suite._case(config, "D1", {"suite": "SHA256", "bytes": 64, "corpus": "uniform"}, 0)
    manifest = suite.prepare_manifest(config, None, ROOT / "constraints/r14-v3-py313.txt")
    monkeypatch.setattr(
        suite,
        "_run_isolated",
        lambda case, cfg, workspace: suite.execute_case(case, cfg, workspace, workspace),
    )
    suite.run_suite(tmp_path, config, manifest, pilot_cases=[case])
    environment = json.loads((tmp_path / "environment.json").read_text())
    assert environment["openssl"]["version"] == suite.ssl.OPENSSL_VERSION
    assert environment["cpu_isa"]["architecture"] == suite.platform.machine()
    assert "/proc/cpuinfo" in environment["cpu_isa"]["method"]
    assert "rotational" in environment["storage"]


def test_manifest_cannot_authorize_unreviewed_acquisition(config: dict[str, Any]) -> None:
    manifest = suite.prepare_manifest(config, None, ROOT / "constraints/r14-v3-py313.txt")
    assert manifest["acquisition_approved"] is False
    with pytest.raises(ValueError, match="reviewed frozen manifest"):
        suite.validate_manifest(config, manifest)
    altered = copy.deepcopy(config)
    altered["limits"]["wall_seconds"] += 1
    with pytest.raises(ValueError, match="identity mismatch"):
        suite.validate_manifest(altered, manifest, pilot=True)


def test_manifest_rejects_wrong_installed_dependency(
    config: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest = suite.prepare_manifest(config, None, ROOT / "constraints/r14-v3-py313.txt")
    original = suite.importlib.metadata.version
    monkeypatch.setattr(
        suite.importlib.metadata, "version", lambda name: "0" if name == "numpy" else original(name)
    )
    with pytest.raises(ValueError, match=r"installed dependency.*numpy"):
        suite.validate_manifest(config, manifest, pilot=True)


def test_isolated_worker_retains_error_and_timeout_evidence(
    config: dict[str, Any], tmp_path: Path
) -> None:
    case = suite._case(config, "D1", {"suite": "SHA256", "bytes": 64, "corpus": "uniform"}, 0)
    result = suite._run_isolated(case, config, tmp_path)
    assert result["status"] == "success"
    assert sha256_file(tmp_path / result["driver_log"]) == result["driver_log_sha256"]
    config["limits"]["wall_seconds"] = 0.000001
    result = suite._run_isolated(case, config, tmp_path)
    assert result["status"] == "timeout"
    assert not list((tmp_path / "scratch").iterdir())


def test_resume_verifies_record_and_preserves_failed_data(
    config: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case, manifest = _record_fixture(config, tmp_path)

    def forbidden(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("completed case was executed again")

    monkeypatch.setattr(suite, "_run_isolated", forbidden)
    assert suite.run_suite(tmp_path, config, manifest, pilot_cases=[case])["integrity_passed"]
    path = record_path_v3(tmp_path, suite._key(case, config))
    record = json.loads(path.read_text())
    record.update(status="error", reason="synthetic preserved failure")
    path.write_bytes(canonical_json(record) + b"\n")
    receipt = suite.receipt_path_v3(tmp_path, suite._key(case, config))
    value = json.loads(receipt.read_text())
    value["record_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    receipt.write_bytes(canonical_json(value) + b"\n")
    with pytest.raises(RuntimeError, match="requires review"):
        suite.run_suite(tmp_path, config, manifest, pilot_cases=[case])
    assert path.is_file()
