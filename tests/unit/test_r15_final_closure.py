from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from experiments.common import sha256_file
from experiments.r15_data import RunKeyV3, record_path_v3
from experiments.r15_final_closure import (
    ENGINEERING_ATTACKS,
    MANDATORY_EXPECTED_ATTACKS,
    MANDATORY_EXPECTED_RUN_UNITS,
    _analysis_surface,
    _cell_analysis,
    _config_cells,
    _expected_runkeys,
    close_r15,
)
from scripts.prepare_r141_confirmatory import prepare_r141_configs


def test_final_mandatory_runkeys_are_exact_and_exclude_engineering(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    keys = _expected_runkeys(configs)
    assert len(keys) == MANDATORY_EXPECTED_RUN_UNITS == 145_088
    assert len(keys) == len(set(keys))
    attacks = {key.attack_id for key in keys}
    assert len(attacks) == MANDATORY_EXPECTED_ATTACKS == 18
    assert not (attacks & ENGINEERING_ATTACKS)
    assert {"STAT-01", "RED-04", "PARAM-02"}.issubset(attacks)


def test_auxiliary_json_does_not_change_frozen_coverage(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    expected = _expected_runkeys(configs)
    cells = _config_cells(configs)
    (configs / "source-freeze.json").write_text('{"schema":"metadata"}')
    (configs / "tool-index.json").write_text('["NIST", "PractRand"]')
    assert _expected_runkeys(configs) == expected
    assert _config_cells(configs) == cells


@pytest.mark.parametrize("count", [4, 6])
def test_final_requires_exactly_five_datasets(tmp_path: Path, count: int) -> None:
    with pytest.raises(ValueError, match="exactly five"):
        close_r15(
            dataset_roots=[tmp_path / str(index) for index in range(count)],
            config_root=tmp_path / "configs",
            output_root=tmp_path / "final",
        )


def test_execution_failures_are_not_scientific_censoring() -> None:
    cell = {
        "analysis": {"primary_metric": "queries", "estimator": "KM", "interval": "95%"},
        "factors": {},
        "region": "estimable",
    }
    records = [
        {"status": "success", "metrics": {"queries": 5}},
        {"status": "censored", "metrics": {"queries": 10}},
        {"status": "timeout", "metrics": {"queries": 100}},
        {"status": "error", "metrics": {"queries": 0}},
    ]
    summary = _cell_analysis("RED-02", "fixture", cell, records)
    assert summary["numeric_primary_records"] == 2
    assert summary["mean"] == 7.5
    assert summary["km_tau"] == 10
    assert summary["km_q50"] == 5
    assert summary["excluded_execution_statuses"] == {"error": 1, "timeout": 1}
    assert summary["statuses"] == {"censored": 1, "error": 1, "success": 1, "timeout": 1}


def test_integrity_surface_does_not_inflate_hist01_sample_size_from_internal_trials() -> None:
    cell = {
        "analysis": {
            "primary_metric": "next_state_match_rate",
            "estimator": "replicate rate",
            "interval": "95%",
        },
        "factors": {},
        "region": "estimable",
    }
    records = [
        {
            "status": "success",
            "metrics": {"trials": 1000, "next_state_matches": 0, "next_state_match_rate": 0.0},
        }
    ]
    summary = _cell_analysis("HIST-01", "fixture", cell, records)
    assert summary["records"] == 1
    assert summary["aggregate_trials"] == 1000
    assert "ci95" not in summary
    assert "zero_event_upper_99" not in summary
    assert "mean" not in summary
    assert "replicate-level" in str(summary["inference_source"])


def test_integrity_surface_does_not_emit_global_tmto_frontier(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    surface = _analysis_surface(config_root=configs, records={})
    assert surface["tmto_pareto_frontier"] is None
    assert "comparable widths" in str(surface["tmto_inference_source"])


@pytest.mark.parametrize("changed_during_copy", [False, True])
def test_final_merge_preserves_and_checks_verified_stat_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, changed_during_copy: bool
) -> None:
    from experiments import r15_final_closure as closure
    from experiments import r15_stat_dataset

    roots = [tmp_path / f"input-{i}" for i in range(5)]
    for root in roots:
        root.mkdir()
    key = RunKeyV3("synthetic-final-merge", "STAT-01", "cell", 0)
    raw = record_path_v3(roots[0], key)
    raw.parent.mkdir(parents=True)
    raw.write_text("verified by the loader stub")
    evidence = tuple(roots[0] / name for name in ("stream.json", "nist.txt", "practrand.txt"))
    fields = ("stream_hashes_sha256", "nist_log_sha256", "practrand_log_sha256")
    for index, path in enumerate(evidence):
        path.write_text(f"original evidence {index}")
    record: dict[str, Any] = {
        "status": "success",
        "metrics": {field: sha256_file(path) for field, path in zip(fields, evidence, strict=True)},
    }
    monkeypatch.setattr(closure, "_expected_runkeys", lambda _root: (key,))
    monkeypatch.setattr(closure, "_config_cells", lambda _root: {("STAT-01", "cell"): {}})
    monkeypatch.setattr(closure, "_load_verified_record", lambda _path: (record, key))
    monkeypatch.setattr(closure, "_analysis_surface", lambda **_kwargs: {})
    monkeypatch.setattr(r15_stat_dataset, "_verified_evidence", lambda *_args: evidence)
    if changed_during_copy:
        evidence[0].write_text("changed after verification")
        with pytest.raises(RuntimeError, match="changed during final merge"):
            closure.close_r15(
                dataset_roots=roots, config_root=tmp_path, output_root=tmp_path / "output"
            )
        assert not (tmp_path / "output/r15-final-summary.json").exists()
    else:
        closure.close_r15(
            dataset_roots=roots, config_root=tmp_path, output_root=tmp_path / "output"
        )
        assert all(
            (tmp_path / "output/logs/cell" / path.name).read_bytes() == path.read_bytes()
            for path in evidence
        )
