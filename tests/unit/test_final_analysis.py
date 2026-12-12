from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from experiments.common import canonical_json
from experiments.final_analysis import differential_analysis, performance_analysis


def _config() -> dict[str, Any]:
    return {
        "namespace": "synthetic-analysis-fixture",
        "differential": {"input_bytes": [64], "corpora": ["uniform"]},
        "analysis": {
            "dependency_pairs": [[0, 1]],
            "contrast_families": {"D1-history-feedback": [["left", "right"]]},
        },
    }


def _d1(suite: str, message: str, difference: bytes) -> dict[str, Any]:
    changed = sum(byte.bit_count() for byte in difference)
    return {
        "phase": "D1",
        "message_id": message,
        "status": "success",
        "case_factors": {"suite": suite, "bytes": 64, "corpus": "uniform"},
        "raw_metrics": {
            "projection_bits": 256,
            "projection_changed_bits": changed,
            "normalized_hamming": changed / 256,
            "projection_difference_hex": difference.hex(),
            "native_position_same_index": False,
        },
    }


def test_d1_uses_pairs_and_preserves_unmatched_and_failed_coverage() -> None:
    records = [_d1("left", str(index), bytes(32)) for index in range(3)]
    records += [_d1("right", str(index), bytes([255]) * 32) for index in range(2)]
    failed = _d1("right", "2", bytes(32))
    failed.update(status="timeout", raw_metrics={})
    records.append(failed)
    first = differential_analysis(records, _config())
    second = differential_analysis(records, _config())
    assert first == second
    cells = {row["suite"]: row for row in first["cells"]}
    assert cells["left"]["independent_pairs"] == 3
    assert cells["right"]["independent_pairs"] == 2
    assert cells["right"]["statuses"] == {"success": 2, "timeout": 1}
    contrast = first["paired_contrasts"][0]
    assert contrast["paired_messages"] == 2
    assert contrast["unpaired_left"] == 1
    assert contrast["mean_difference"] == -1
    assert contrast["ci95"] == {"lower": -1, "upper": -1, "level": 0.95}
    assert 0.35 < contrast["p_holm"] < 0.65
    assert first["dependencies"][0]["messages"] == 3


def test_d1_rejects_mismatched_distance_and_duplicate_pair() -> None:
    record = _d1("left", "pair", bytes(32))
    bad = copy.deepcopy(record)
    bad["raw_metrics"]["normalized_hamming"] = 0.5
    with pytest.raises(ValueError, match="distance"):
        differential_analysis([bad], _config())
    with pytest.raises(ValueError, match="duplicate message"):
        differential_analysis([record, record], _config())
    bad = copy.deepcopy(record)
    bad["raw_metrics"]["projection_changed_bits"] = False
    with pytest.raises(ValueError, match="distance"):
        differential_analysis([bad], _config())


def _benchmark(phase: str, backend: str, message: str, elapsed: int) -> dict[str, Any]:
    return {
        "phase": phase,
        "message_id": message,
        "status": "success",
        "case_factors": {"suite": "synthetic", "bytes": 64, "backend": backend},
        "raw_metrics": {"wall_time_ns": elapsed},
    }


def test_performance_excludes_timeout_and_does_not_invent_p95_interval() -> None:
    records = [_benchmark("B1", "serial", str(index), 100) for index in range(5)]
    failed = _benchmark("B1", "serial", "timeout", 100000)
    failed.update(status="timeout", reason="frozen timeout")
    records.append(failed)
    cell = performance_analysis(records, "synthetic-analysis-fixture")["cells"][0]
    assert cell["statuses"] == {"success": 5, "timeout": 1}
    assert cell["metrics"]["wall_time_ns"]["n"] == 5
    assert cell["metrics"]["wall_time_ns"]["mean"] == 100
    assert cell["metrics"]["wall_time_ns"]["p95_ci95"] is None
    assert cell["metrics"]["wall_time_ns"]["p95_interpretation"] == "descriptive only"


def test_backend_speedup_pairs_messages_and_separates_worker_efficiency() -> None:
    records = [
        _benchmark("B6", "serial", "one", 10),
        _benchmark("B6", "serial", "two", 20),
        _benchmark("B6", "process-2", "one", 5),
        _benchmark("B6", "process-2", "two", 10),
        _benchmark("B6", "serial", "unmatched", 1000),
    ]
    row = performance_analysis(records, "synthetic-analysis-fixture")["backend_speedups"][0]
    assert row["paired_messages"] == 2
    assert row["speedup"] == 2
    assert row["efficiency"] == 1
    assert row["ci95"] == {"lower": 2, "upper": 2, "level": 0.95}


def test_native_diffusion_summarizes_at_message_level_and_keeps_window_condition() -> None:
    record = _d1("left", "one", bytes(32))
    record["raw_metrics"].update(
        native_by_position=[{"bits": 512, "changed_bits": 256, "normalized": 0.5}] * 4,
        native_position_same_index=True,
        anchor_changed=False,
        matched_trace=[{"normalized": 0.25}] * 32,
        branch_distances=[[{"normalized": 0.75}] * 4] * 32,
    )
    cell = differential_analysis([record], _config())["cells"][0]
    assert cell["secondary_message_metrics"]["matched_branch_mean_hamming"] == {
        "messages": 1,
        "mean": 0.75,
        "ci95": {"lower": 0.75, "upper": 0.75, "level": 0.95},
    }
    assert (
        cell["secondary_message_metrics"]["native_same_window_normalized_hamming"]["messages"] == 1
    )
    assert cell["anchor_change"]["messages"] == 1
    assert cell["anchor_change"]["zero_event_upper99"] == pytest.approx(0.99)


def test_cost_matching_retains_real_sigma_bytes_and_unmeasured_coverage() -> None:
    record = _benchmark("CONTROL", "serial", "one", 20)
    record["raw_metrics"].update(
        control_wall_time_ns=10,
        primitive_calls={"SHA512": 2},
        primitive_bytes={"SHA512": 256},
        primitive_output_bytes={"SHA512": 128},
    )
    first = performance_analysis([record], "synthetic")
    assert first["cost_controls"][0]["sigma_over_control_ratio"] == 2
    assert (
        first["cells"][0]["primitive_metrics"]["primitive_bytes"]["algorithms"]["SHA512"]["mean"]
        == 256
    )
    record["raw_metrics"]["primitive_bytes"]["SHA512"] = 999999
    second = performance_analysis([record], "synthetic")
    assert second != first
    unmeasured = _benchmark("CONTROL", "serial", "two", 20)
    unmeasured["raw_metrics"]["control_wall_time_ns"] = 10
    third = performance_analysis([record, unmeasured], "synthetic")
    measured = third["cells"][0]["primitive_metrics"]["primitive_bytes"]
    assert measured["measured_messages"] == 1
    assert measured["unmeasured_successful_messages"] == 1
    assert measured["algorithms"]["SHA512"]["mean"] == 999999


def test_depth_cost_uses_observed_parameters_without_calling_it_marginal_cost() -> None:
    record = _benchmark("B8", "serial", "selected-one", 80)
    record["raw_metrics"].update(target_round=2, state_count=4)
    row = performance_analysis([record], "synthetic")["depth_window_cost"][0]
    assert row["metrics"]["wall_ns_per_round"]["mean"] == 40
    assert row["metrics"]["wall_ns_per_output_state"]["mean"] == 20
    assert "not marginal cost" in row["interpretation"]


def test_loader_keeps_nested_conformance_checks_and_distinguishes_file_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from experiments import final_suite
    from experiments.final_analysis import supplemental_analysis
    from experiments.r15_data import RunKeyV3, record_path_v3

    config = _config()
    case = {"phase": "C1", "case_id": "cell", "replicate_id": 0}
    workspace = tmp_path / "data"
    path = record_path_v3(workspace, RunKeyV3(config["namespace"], "C1", "cell", 0))
    path.parent.mkdir(parents=True)
    path.write_text(
        json.dumps(
            {
                "phase": "C1",
                "status": "success",
                "case_factors": {"suite": "synthetic"},
                "raw_metrics": {
                    "checks": {
                        "memory_file": True,
                        "independent": True,
                        "chunk-1": "not-applicable: frozen bound",
                    },
                    "checkpoint_provisional": True,
                },
            }
        )
    )
    (workspace / "environment.json").write_text("{}\n")
    config_path, manifest_path = tmp_path / "config.json", tmp_path / "manifest.json"
    config_path.write_bytes(canonical_json(config) + b"\n")
    manifest = {"source_commit": "a" * 40, "artifact_sha256": "b" * 64}
    manifest_path.write_bytes(canonical_json(manifest) + b"\n")
    monkeypatch.setattr(final_suite, "load_config", lambda _path: config)
    monkeypatch.setattr(final_suite, "iter_cases", lambda _config: iter([case]))
    monkeypatch.setattr(
        final_suite, "audit_suite", lambda *_args, **_kwargs: {"ledger_root": "c" * 64}
    )
    result = supplemental_analysis(workspace, config_path, manifest_path)
    checks = result["conformance"][0]["checks"]
    assert checks == {
        "memory_file/true": 1,
        "independent/true": 1,
        "chunk-1/not-applicable: frozen bound": 1,
    }
    assert (
        result["bindings"]["manifest_sha256"]
        == hashlib.sha256(canonical_json(manifest)).hexdigest()
    )
    assert result["bindings"]["manifest_file_sha256"] != result["bindings"]["manifest_sha256"]


def test_frozen_fifteen_figures_render_and_bind_actual_pareto_data(tmp_path: Path) -> None:
    from experiments.final_analysis import render_figures

    point = {
        "cell_id": "cell",
        "construction": "baseline",
        "replicates": 2,
        "complete": True,
        "cost_sums": [20, 10, 4],
        "cost_means": [10, 5, 2],
        "cost_ci95": {
            "offline_queries": {"lower": 9, "upper": 11, "level": 0.95},
            "online_queries": {"lower": 4, "upper": 6, "level": 0.95},
        },
    }
    r15 = {
        "cells": [],
        "tmto_groups": [
            {
                "factors": {"attack_id": "TMTO-01", "state_bits": 8, "strategy": "direct"},
                "points": [point],
                "frontier": ["cell"],
                "pareto_available": True,
            }
        ],
    }
    a, b = tmp_path / "first", tmp_path / "second"
    first = render_figures(a, r15, None)
    second = render_figures(b, r15, None)
    assert first == second
    assert {row["figure_id"] for row in first} == {f"F{index:02d}" for index in range(1, 16)}
    assert len(list(a.glob("figures/*"))) == 60
    data = json.loads((a / "figures/F06.json").read_bytes())
    assert data["status"] == "observed"
    assert data["rows"][0]["on_frontier"] is True
    assert data["rows"][0]["cost_means"] == [10, 5, 2]
    assert (
        json.loads((a / "figures/F12.json").read_bytes())["status"]
        == "not-estimable-or-not-acquired"
    )
    assert all(
        (a / row["files"][0]).read_bytes() == (b / row["files"][0]).read_bytes() for row in first
    )


def test_final_figure_metadata_preserves_history_and_labels_actual_endpoints() -> None:
    from experiments.final_analysis import FIGURES_V3
    from experiments.r14_analysis import FIGURES_V3 as historical

    current = {spec.figure_id: spec for spec in FIGURES_V3}
    original = {spec.figure_id: spec for spec in historical}
    assert current.keys() == original.keys()
    assert original["F02"].uncertainty == "exact 95%"
    assert "replicate-bootstrap rates" in current["F02"].uncertainty
    assert "joint multinomial band unavailable" in current["F07"].uncertainty
    assert "means of saved" in current["F07"].transform
    assert "paired ratio of total costs reported separately" in current["F07"].transform
    assert "normalized_hamming_mean" in current["F09"].fields
    assert current["F14"].fields == ("raw_stream_anomaly_rate",)
    assert "without calibrated" in current["F14"].transform
    assert "Local conformance" in current["F15"].title
    assert current["F15"].attack_ids == ()


def test_analysis_cli_preserves_input_and_existing_output(tmp_path: Path) -> None:
    from experiments.final_analysis import main

    dataset = tmp_path / "dataset"
    dataset.mkdir()
    sentinel = dataset / "untouched.json"
    sentinel.write_text("original evidence")
    for output in (dataset, dataset / "derived", tmp_path / "existing-output"):
        if output.name == "existing-output":
            output.mkdir()
            (output / "previous-report.json").write_text("previous report")
        with pytest.raises(SystemExit) as error:
            main(
                [
                    "--dataset",
                    str(dataset),
                    "--configs",
                    str(tmp_path / "configs"),
                    "--output",
                    str(output),
                ]
            )
        assert error.value.code == 2
        assert sentinel.read_text() == "original evidence"
    assert (tmp_path / "existing-output/previous-report.json").read_text() == "previous report"
