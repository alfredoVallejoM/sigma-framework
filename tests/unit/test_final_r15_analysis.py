from __future__ import annotations

import copy
import json
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

import experiments.final_analysis as analysis
from experiments.common import canonical_json, sha256_file
from experiments.r13_schema import ResourceBudget
from experiments.r15_data import RunKeyV3, atomic_write_record_v3, build_ledger_v3
from experiments.r141_schema import ConfirmatoryRecordR141
from scripts.prepare_r141_confirmatory import prepare_r141_configs


@pytest.fixture
def configs(tmp_path: Path) -> Path:
    root = tmp_path / "configs"
    prepare_r141_configs(root)
    return root


@pytest.fixture(autouse=True)
def small_bootstraps(monkeypatch: pytest.MonkeyPatch) -> None:
    # Synthetic unit fixtures exercise the frozen algorithms with 100 draws.
    for name in (
        "bootstrap_mean_interval_v3",
        "bootstrap_survival_statistic_v3",
        "paired_bootstrap_ratio_interval_v3",
        "bootstrap_scaling_slope_interval_v3",
    ):
        original = getattr(analysis, name)

        def reduced(*args: Any, _original: Any = original, **kwargs: Any) -> Any:
            return _original(*args, **kwargs, replicates=100)

        monkeypatch.setattr(analysis, name, reduced)


def _record(
    configs: Path,
    attack: str,
    index: int,
    metrics: dict[str, Any],
    *,
    status: str = "success",
    replicate: int = 0,
) -> dict[str, Any]:
    fixture = Path(__file__).parents[1] / "fixtures/r15_recovered_identity/branch05-raw.json"
    source = json.loads(fixture.read_text())
    config_path = configs / (attack.lower() + ".json")
    config = json.loads(config_path.read_text())
    cell = config["cells"][index]
    for field in ("schema", "freeze_id", "seed_hex", "phase", "record_sha256"):
        source.pop(field)
    source.update(
        attack_id=attack,
        cell_id=cell["cell_id"],
        replicate_id=replicate,
        claim_ids=tuple(config["claims"]),
        construction=cell["factors"].get("construction", "fixture"),
        declared=ResourceBudget(**cell["budget"]),
        observed=ResourceBudget(0, 0, 0, 0, 0, 0, 1, 0, 1),
        status=status,
        metrics=metrics,
        config_sha256=sha256_file(config_path),
        censor_reason="frozen-budget" if status == "censored" else None,
        error_class="FixtureError" if status == "error" else None,
    )
    return asdict(ConfirmatoryRecordR141.create(**source))


def _dataset(tmp_path: Path, records: list[dict[str, Any]], name: str = "dataset") -> Path:
    root = tmp_path / name
    keys = []
    for record in records:
        key = RunKeyV3(
            record["freeze_id"], record["attack_id"], record["cell_id"], record["replicate_id"]
        )
        atomic_write_record_v3(root, key, record)
        keys.append(key)
    (root / "fixture-ledger.json").write_bytes(canonical_json(build_ledger_v3(root, keys)) + b"\n")
    return root


def _cell(report: dict[str, Any], attack: str, index: int = 0) -> dict[str, Any]:
    return next(
        row
        for row in report["cells"]
        if row["attack_id"] == attack and row["cell_id"] == f"{attack.lower()}-{index:03d}"
    )


def test_original_record_pairs_bind_bytes_ledger_configs_and_partial_coverage(
    tmp_path: Path, configs: Path
) -> None:
    fixture = Path(__file__).parents[1] / "fixtures/r15_recovered_identity"
    records = [
        json.loads((fixture / name).read_text()) for name in ("branch05-raw.json", "red02-raw.json")
    ]
    root = _dataset(tmp_path, records)
    report = analysis.r15_analysis([root], configs)
    assert report["coverage"]["observed_runkeys"] == 2
    assert report["coverage"]["expected_runkeys"] == 145_088
    assert report["coverage"]["complete"] is False
    assert report["dataset_bindings"][0]["ledger_sha256"] == sha256_file(
        root / "fixture-ledger.json"
    )
    assert _cell(report, "BRANCH-05")["budget"] == records[0]["declared"]
    assert len(report["figures"]) == 15 and len(report["tables"]) == 9
    assert report["figures"]["F04"]["cell_refs"] == ["RED-02/red-02-000"]
    assert _cell(report, "RED-02")["survival"]["tau"] == 32
    assert _cell(report, "RED-02")["survival"]["tau_predeclared"] is False
    json.dumps(report, allow_nan=False)


@pytest.mark.parametrize("mutation", ["bytes", "receipt", "ledger", "orphan"])
def test_rejects_tampered_dataset_evidence(tmp_path: Path, configs: Path, mutation: str) -> None:
    record = _record(
        configs,
        "RED-02",
        0,
        {"queries_to_first_window_collision": 5, "censored": False, "state_count": 1},
    )
    root = _dataset(tmp_path, [record])
    raw = next((root / "raw").rglob("*.json"))
    if mutation == "bytes":
        raw.write_bytes(raw.read_bytes() + b" ")
    elif mutation == "receipt":
        receipt = next((root / "receipts").rglob("*.json"))
        value = json.loads(receipt.read_text())
        value["record_path"] = "raw/other.json"
        receipt.write_bytes(canonical_json(value) + b"\n")
    elif mutation == "ledger":
        ledger = root / "fixture-ledger.json"
        value = json.loads(ledger.read_text())
        value["entries"][0]["chain_sha256"] = "0" * 64
        ledger.write_bytes(canonical_json(value) + b"\n")
    else:
        (raw.parent / "orphan.json").write_bytes(raw.read_bytes())
    with pytest.raises(ValueError):
        analysis.r15_analysis([root], configs)


def test_rejects_duplicate_runkey_across_distinct_datasets(tmp_path: Path, configs: Path) -> None:
    record = _record(configs, "BRANCH-05", 0, {"collision_pairs": 1})
    roots = [_dataset(tmp_path, [record], name) for name in ("one", "two")]
    with pytest.raises(ValueError, match="duplicate R15 RunKey"):
        analysis.r15_analysis(roots, configs)


@pytest.mark.parametrize("counts", [(0, 0, 0), (1000, 0, 0)])
def test_rare_collision_bounds_count_replicates_and_exclude_execution_errors(
    tmp_path: Path, configs: Path, counts: tuple[int, ...]
) -> None:
    rows = [
        _record(configs, "BRANCH-05", 0, {"collision_pairs": count}, replicate=index)
        for index, count in enumerate(counts)
    ]
    rows.append(_record(configs, "BRANCH-05", 0, {}, status="error", replicate=3))
    report = analysis.r15_analysis([_dataset(tmp_path, rows)], configs)
    probability = _cell(report, "BRANCH-05")["replicates_with_any_collision"]
    assert probability["replicates"] == 3
    assert probability["events"] == int(any(counts))
    assert probability["rate"] == int(any(counts)) / 3
    if any(counts):
        assert probability["zero_event_upper99"] is None
    else:
        assert probability["zero_event_upper99"] == pytest.approx(1 - 0.01 ** (1 / 3))


def test_config_hash_is_checked_even_with_consistent_raw_receipt_ledger(
    tmp_path: Path, configs: Path
) -> None:
    record = _record(configs, "BRANCH-05", 0, {"collision_pairs": 1})
    root = _dataset(tmp_path, [record])
    path = configs / "branch-05.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="config/budget/claims"):
        analysis.r15_analysis([root], configs)


def test_survival_keeps_error_timeout_outside_scientific_censoring() -> None:
    cell = {"factors": {"max_candidates": 10}, "analysis": {"primary_metric": "queries"}}
    rows: list[dict[str, Any]] = [
        {"status": "success", "metrics": {"queries": 5, "censored": False}},
        {"status": "censored", "metrics": {"queries": 10, "censored": True}},
        {"status": "timeout", "metrics": {}},
        {"status": "error", "metrics": {}},
    ]
    result = analysis._r15_survival("RED-03", cell, rows, 8, "fixture/survival")
    assert result["records"] == 2
    assert result["q50"] == 5
    assert result["rmst"] == 6.5
    assert result["event_probability"]["replicates"] == 2
    rows[0]["metrics"]["queries"] = True
    with pytest.raises(ValueError, match="excluding bool"):
        analysis._r15_survival("RED-03", cell, rows, 8, "fixture/survival")


def test_crossing_uses_replicates_and_drops_zero_exposure_rates() -> None:
    rows = [
        {
            "status": "success",
            "metrics": {
                "crossings": 32,
                "candidate_budget": 512,
                "crossing_target": 32,
                "next_state_match_rate": 0.0,
                "full_state_match_rate": 0.0,
            },
        },
        {
            "status": "censored",
            "metrics": {
                "crossings": 0,
                "candidate_budget": 512,
                "crossing_target": 32,
                "next_state_match_rate": 0.0,
                "full_state_match_rate": 0.0,
            },
        },
    ]
    result = analysis._r15_crossing(
        rows,
        {"factors": {"mode": "natural-crossing", "candidate_budget": 512, "crossing_target": 32}},
        "fixture/crossing",
    )
    assert result["zero_denominator_replicates"] == 1
    bound = result["rates"]["next_state_match_rate"]["replicates_with_any_event"]
    assert bound["replicates"] == 1
    assert bound["zero_event_upper99"] == pytest.approx(0.99)


def test_scaling_does_not_promote_stress_or_select_estimable_subset(configs: Path) -> None:
    cells = analysis._config_cells(configs)
    summaries = {
        (attack, cell_id): {
            "survival": {"q50": 10},
            "missing_replicates": 0,
            "excluded_execution_statuses": {},
        }
        for attack, cell_id in cells
    }
    # All k1 curves remain incomplete; k3/k4 never acquire a primary slope.
    for key in summaries:
        if key[0] in {"HIST-02", "RED-02"}:
            summaries[key]["missing_replicates"] = 1
    curves = analysis._r15_scaling(cells, {}, summaries, "fixture")
    k4 = next(row for row in curves if row["attack_id"] == "RED-02" and row["k"] == 4)
    assert len(k4["estimable_cells"]) == 3 and len(k4["stress_cells"]) == 1
    assert not k4["eligible"]
    assert not any(row["eligible"] for row in curves)


def test_tmto_preserves_strategy_width_and_completion_semantics() -> None:
    cells, records = [], {}
    for index, (width, strategy) in enumerate(((8, "direct"), (10, "direct"), (8, "rho"))):
        cell_id = f"fixture-{index}"
        cells.append(
            {
                "attack_id": "TMTO-01",
                "cell_id": cell_id,
                "factors": {
                    "state_bits": width,
                    "history_bits": width,
                    "strategy": strategy,
                    "construction": "r12",
                    "targets": 8,
                },
                "missing_replicates": 0,
                "expected_replicates": 1,
            }
        )
        records[("TMTO-01", cell_id)] = [
            {
                "status": "success",
                "metrics": {
                    "offline_queries": 2,
                    "online_queries": 16,
                    "memory_entries": 2,
                    "history_queries": 0,
                    "reuse_rate": 0.0,
                    "strategy": strategy,
                },
            }
        ]
    groups = analysis._r15_tmto(cells, records, "fixture")
    assert len(groups) == 3
    assert all(
        group["status_interpretation"].startswith("success is measurement completion")
        for group in groups
    )
    assert all(len(group["points"][0]["cost_means"]) == 3 for group in groups)
    assert all(group["points"][0]["reuse_rate_mean"] == 0 for group in groups)


def test_param02_preserves_5000_permutation_tests_without_averaging_p(
    tmp_path: Path, configs: Path
) -> None:
    metrics = {
        "mutual_information": 0.2,
        "mi_candidate": 0.1,
        "mi_persistent": 0.2,
        "permutation_p_candidate": 1 / 5001,
        "permutation_p_persistent": 2 / 5001,
        "permutations": 5000,
        "samples": 32768,
    }
    root = _dataset(tmp_path, [_record(configs, "PARAM-02", 0, metrics)])
    report = analysis.r15_analysis([root], configs)
    assert report["param02_global_test"] is None
    assert len(report["param02_permutation_tests"]) == 2
    assert report["param02_permutation_tests"][0]["p"] == 1 / 5001
    assert report["param02_permutation_tests"][0]["p_holm"] >= 1 / 5001
    assert report["param02_holm_planned_tests"] == 256
    assert report["param02_holm_resolution"]["minimum_attainable_adjusted_p"] == 256 / 5001
    assert report["param02_holm_resolution"]["resolution_allows_rejection_at_005"] is False
    assert "permutation_p_candidate" not in _cell(report, "PARAM-02")["metrics"]
    bad = copy.deepcopy(metrics)
    bad["permutations"] = 4999
    other = _dataset(tmp_path, [_record(configs, "PARAM-02", 0, bad)], "bad")
    with pytest.raises(ValueError, match="permutation/sample count"):
        analysis.r15_analysis([other], configs)


def test_scaling_fits_full_prespecified_curve_and_never_drops_unestimable_point() -> None:
    cells: dict[tuple[str, str], dict[str, Any]] = {}
    summaries: dict[tuple[str, str], dict[str, Any]] = {}
    records: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for width in range(2, 16, 2):
        key = ("HIST-02", f"fixture-{width}")
        cells[key] = {
            "region": "estimable",
            "factors": {"state_bits": width},
            "analysis": {"primary_metric": "queries"},
        }
        summaries[key] = {
            "survival": {"q50": 2**width},
            "missing_replicates": 0,
            "excluded_execution_statuses": {},
        }
        records[key] = [{"status": "success", "metrics": {"queries": 2**width}}]
    row = analysis._r15_scaling(cells, records, summaries, "synthetic/slope")[0]
    assert row["eligible"] is True
    assert row["slope"] == 1
    assert row["ci95"] == {"lower": 1, "upper": 1, "level": 0.95}
    summaries[("HIST-02", "fixture-2")]["survival"]["q50"] = None
    row = analysis._r15_scaling(cells, records, summaries, "synthetic/slope")[0]
    assert row["eligible"] is False
    assert row["slope"] is None


def test_analysis_seed_identity_is_independent_of_storage_path(
    tmp_path: Path, configs: Path
) -> None:
    first = _dataset(tmp_path, [_record(configs, "BRANCH-05", 0, {"collision_pairs": 1})], "first")
    second = tmp_path / "second"
    shutil.copytree(first, second)
    a = analysis.r15_analysis([first], configs)
    b = analysis.r15_analysis([second], configs)
    assert a["analysis_binding_sha256"] == b["analysis_binding_sha256"]
    assert a["cells"] == b["cells"]


def test_stat_flags_are_per_battery_descriptive_and_never_calibrated_pvalues() -> None:
    row = {
        "status": "success",
        "metrics": {
            "nist_completed": True,
            "practrand_completed": True,
            "nist_flagged_lines": 0,
            "practrand_fail_count": 0,
            "practrand_suspicious_count": 1,
            "raw_anomaly_indicator": False,
        },
    }
    result = analysis._r15_stat([row])
    assert result["batteries"]["PractRand"]["suspicious"] == 1
    assert result["raw_anomaly_probability"]["replicates"] == 1
    assert result["adjusted_anomaly_rate"] is None
