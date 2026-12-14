"""Synthetic dispatch/CLI/projection contracts; no pilot, acquisition or retries."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments import (
    adaptivity,
    conformity,
    dependency,
    figures,
    performance,
    reduced,
    resources,
    runner,
    trajectory,
    windows,
)
from experiments.seeds import canonical_json


@pytest.fixture
def blocks():
    return runner.expand_plan(runner.load_plan())


@pytest.fixture
def manifest(tmp_path):
    return {
        "directory": str(tmp_path),
        "master_seed_hex": bytes(range(32)).hex(),
        "phase": "pilot",
        "manifest_hash": "synthetic-manifest",
    }


def _find(blocks, section, **factors):
    return next(
        block
        for block in blocks
        if block.parameters["section"] == section
        and all(block.parameters.get(key) == value for key, value in factors.items())
    )


def _automatic_setup(tmp_path, monkeypatch):
    ledger = resources.BudgetLedger(tmp_path, runner.load_plan())
    ledger.start()
    sources = {"synthetic-source.py": "a" * 64}
    source_hash = hashlib.sha256(canonical_json(sources)).hexdigest()
    monkeypatch.setattr(runner, "source_manifest", lambda: sources)
    monkeypatch.setattr(runner, "observed_environment", lambda: {})
    monkeypatch.setattr(
        runner.os, "statvfs", lambda root: SimpleNamespace(f_bavail=4 << 30, f_frsize=1)
    )
    gate = {
        "source_hash": source_hash,
        "engineering_report_sha256": "e" * 64,
        "independent_review_sha256": "f" * 64,
    }
    monkeypatch.setattr(runner, "_gate_sources", lambda *args: gate)
    old = {"phase": "pilot", "master_seed_hex": (b"o" * 32).hex(), "retained_old_sources": True}
    raw = canonical_json(old)
    old_hash = hashlib.sha256(raw).hexdigest()
    path = tmp_path / "pilot" / old_hash / "manifest.json"
    runner.atomic_write(path, raw)
    runner.atomic_write(tmp_path / "active-pilot.json", canonical_json({"manifest": str(path)}))
    for name in (
        "readiness.json",
        "calibration.json",
        "provisional-pilot-calibration.json",
        "pilot-outcome.json",
    ):
        runner.atomic_write(tmp_path / name, canonical_json({"original": name}))
    receipt = {
        "schema": "sigma-paper-automatic-campaign-authorization-v1",
        "authority": "user",
        "instruction": "Run automatically, preserve the original global limits.",
        "request_reference": "synthetic development fixture, not user campaign evidence",
        "authorized_at_utc": "2026-12-14T20:00:00Z",
        "global_limits_preserved": True,
        "plan_hash": runner.FROZEN_PLAN_HASH,
        "source_hash": source_hash,
        "previous_pilot_manifest_hash": old_hash,
        "original_started_wall_ns": ledger.snapshot()["started_wall_ns"],
        "pilot_master_seed_hex": (b"p" * 32).hex(),
        "confirmatory_master_seed_hex": (b"c" * 32).hex(),
    }
    return ledger, receipt, path


def test_automatic_prepare_preserves_old_evidence_and_original_ledger(tmp_path, monkeypatch):
    ledger, receipt, old_manifest = _automatic_setup(tmp_path, monkeypatch)
    old_pointer = (tmp_path / "active-pilot.json").read_bytes()
    old_calibration = (tmp_path / "calibration.json").read_bytes()
    old_raw = old_manifest.parent / "retained-record.json"
    old_raw.write_bytes(b"old scientific bytes")
    old_log = tmp_path / "pilot-report.log"
    old_log.write_bytes(b"old cancelled report log")
    started = ledger.snapshot()["started_wall_ns"]
    result = runner.prepare_automatic_campaign(
        tmp_path, tmp_path / "gate", tmp_path / "review", receipt
    )
    history = tmp_path / "authorization-history" / result["authorization"]["receipt_sha256"]
    assert (history / "active-pilot.json").read_bytes() == old_pointer
    assert (history / "calibration.json").read_bytes() == old_calibration
    assert old_raw.read_bytes() == b"old scientific bytes"
    assert old_log.read_bytes() == b"old cancelled report log"
    assert result["pilot_manifest"]["master_seed_hex"] == receipt["pilot_master_seed_hex"]
    assert (
        result["pilot_manifest"]["execution_authorization_sha256"]
        == result["authorization"]["receipt_sha256"]
    )
    state = resources.BudgetLedger(tmp_path, runner.load_plan()).snapshot()
    assert state["started_wall_ns"] == started
    assert state["limits"]["total_cpu_ns"] == 480 * 60 * resources.SECOND_NS
    assert state["limits"]["wall_ns"] == 240 * 60 * resources.SECOND_NS
    again = runner.prepare_automatic_campaign(
        tmp_path, tmp_path / "gate", tmp_path / "review", receipt
    )
    assert again["pilot_manifest"]["manifest_hash"] == result["pilot_manifest"]["manifest_hash"]
    path = Path(result["pilot_manifest"]["directory"]) / "manifest.json"
    assert (
        runner.load_manifest(path)["execution_authorization_sha256"]
        == result["authorization"]["receipt_sha256"]
    )
    envelope = json.loads((tmp_path / "resource-ledger.json").read_bytes())[
        "automatic_campaign_authorization"
    ]
    envelope["receipt"]["source_hash"] = "0" * 64
    state["automatic_campaign_authorization"] = envelope
    (tmp_path / "resource-ledger.json").write_bytes(canonical_json(state))
    with pytest.raises(ValueError, match="authorization differs"):
        runner.load_manifest(path)


@pytest.mark.parametrize(
    "phase,section,command,blocked",
    [
        *(
            ("report", section, ["python", "technical.py"], False)
            for section in sorted(runner.TECHNICAL_REPORT_SECTIONS)
        ),
        ("report", "engineering-validation", ["python", "_report"], True),
        ("report", "unknown", ["python", "technical.py"], True),
        *((phase, "", [], True) for phase in "CTWDAP"),
    ],
)
def test_automatic_reseed_guard_distinguishes_explicit_technical_reports(
    phase, section, command, blocked
):
    assert (
        runner._scientific_attempts([{"phase": phase, "section": section, "command": command}])
        is blocked
    )


def test_automatic_prepare_rejects_scientific_evidence_before_metadata_change(
    tmp_path, monkeypatch
):
    ledger, receipt, _old = _automatic_setup(tmp_path, monkeypatch)
    before = (tmp_path / "active-pilot.json").read_bytes()
    with ledger._locked() as state:
        state["attempts"].append({"id": "scientific", "phase": "C", "status": "completed"})
    with pytest.raises(ValueError, match="forbids another seed"):
        runner.prepare_automatic_campaign(tmp_path, tmp_path / "gate", tmp_path / "review", receipt)
    assert (tmp_path / "active-pilot.json").read_bytes() == before
    assert not ledger.snapshot().get("automatic_campaign_authorization")


@pytest.mark.parametrize(
    "violations,allowed", [(["W CPU", "total serial wall"], True), (["unmeasured cells"], False)]
)
def test_automatic_cost_waiver_retains_fail_and_still_requires_pilot_validation(
    tmp_path, manifest, monkeypatch, violations, allowed
):
    (tmp_path / "calibration.json").write_bytes(canonical_json({"fixture": True}))
    projection = {
        "passed": False,
        "violations": violations,
        "unmeasured": [],
        "pilot_manifest_hash": manifest["manifest_hash"],
        "source_hash": "current",
        "calibration_sha256": runner.sha256_file(tmp_path / "calibration.json"),
    }
    manifest["source_hash"] = "current"
    (tmp_path / "pilot-projection.json").write_bytes(canonical_json(projection))
    monkeypatch.setattr(
        runner, "_automatic_authorization", lambda root: {"receipt_sha256": "a" * 64}
    )
    validated = []
    monkeypatch.setattr(runner, "_validate_authorized_pilot", lambda *args: validated.append(True))
    if allowed:
        assert runner._validated_projection(tmp_path, manifest)["passed"] is False
    else:
        with pytest.raises(ValueError, match="did not pass"):
            runner._validated_projection(tmp_path, manifest)
    assert validated == [True]


def test_automatic_cost_waiver_never_substitutes_for_complete_new_pilot(tmp_path, manifest):
    expected = [
        block.identity(runner.FROZEN_PLAN_HASH)
        for block in runner.pilot_blocks(runner.expand_plan(runner.load_plan()))
    ]
    manifest["execution_authorization_sha256"] = "a" * 64
    projection = {"completed_pilot_block_ids": expected, "execution_authorization_sha256": "a" * 64}
    (tmp_path / "resource-ledger.json").write_bytes(canonical_json({"attempts": []}))
    with pytest.raises(ValueError, match="attempts are incomplete"):
        runner._validate_authorized_pilot(
            tmp_path, manifest, projection, {"receipt_sha256": "a" * 64}
        )


@pytest.mark.parametrize("fixture_status", ["cancelled", "completed"])
def test_automatic_acquisition_still_requires_report_fixture_and_complete_calibration(
    tmp_path, manifest, blocks, monkeypatch, fixture_status
):
    monkeypatch.setattr(runner, "pilot_blocks", lambda blocks: ())
    monkeypatch.setattr(
        runner, "expand_plan", lambda plan: (_find(blocks, "P1", suite="Sigma-Wide", size=128),)
    )
    target = tmp_path / "pilot-report-fixture-artifacts"
    target.mkdir()
    (target / "fixture.json").write_bytes(b"synthetic development fixture")
    log = tmp_path / "pilot-report.log"
    log.write_bytes(b"synthetic fixture log")
    attempt = {
        "id": "fixture",
        "phase": "pilot",
        "status": fixture_status,
        "command": ["python", "_report-fixture", "--manifest", str(tmp_path / "manifest.json")],
        "output": str(target),
        "log": str(log),
        "output_sha256": resources._hash_artifact(target),
        "log_sha256": runner.sha256_file(log),
    }
    (tmp_path / "resource-ledger.json").write_bytes(canonical_json({"attempts": [attempt]}))
    (tmp_path / "calibration.json").write_bytes(canonical_json({"frozen": True, "cells": {}}))
    manifest["execution_authorization_sha256"] = "a" * 64
    projection = {
        "completed_pilot_block_ids": [],
        "execution_authorization_sha256": "a" * 64,
        "report_fixture_attempt_id": "fixture",
    }
    reason = (
        "completed report fixture"
        if fixture_status == "cancelled"
        else "complete frozen calibration"
    )
    with pytest.raises(ValueError, match=reason):
        runner._validate_authorized_pilot(
            tmp_path, manifest, projection, {"receipt_sha256": "a" * 64}
        )


def test_c_dispatch_reconciles_every_reference_and_route_without_evaluation(
    blocks, manifest, monkeypatch
):
    references, routes = [], []

    def reference(*args):
        references.append(args)
        return {"fixture": len(references)}

    def route(vector, name):
        routes.append((vector, name))
        return {"status": "completed", "equal": True}

    monkeypatch.setattr(conformity, "reference_vector", reference)
    monkeypatch.setattr(conformity, "check_route", route)
    results = [
        runner.execute_block(block, manifest)
        for block in blocks
        if block.parameters["section"] == "C1-C2"
    ]
    assert len(references) == len(results) == 102
    assert len(routes) == sum(row["implementation_evaluations"] for row in results) == 814
    assert sum(name == "incremental-1" for _, name in routes) == 66
    assert sum(name.startswith(("thread-", "process-")) for _, name in routes) == 136
    assert all(row["reference_vectors"] == 1 for row in results)


def test_t_and_w_dispatch_share_one_preparation_and_scale_pilot_only(blocks, manifest, monkeypatch):
    calls = []
    monkeypatch.setattr(
        trajectory,
        "trajectory_t1",
        lambda context: calls.append(("T1", context)) or {"status": "completed"},
    )
    monkeypatch.setattr(
        trajectory,
        "trajectory_t2",
        lambda context: calls.append(("T2", context)) or {"status": "completed"},
    )
    runner.execute_block(_find(blocks, "T1"), manifest)
    runner.execute_block(_find(blocks, "T2"), manifest)
    assert calls[0][1] == calls[1][1] and len(calls[0][1]) == 32
    prepared = object()
    lengths = []

    def prepare(context, candidates):
        lengths.append(len(candidates))
        return prepared

    def build(value, *, permutations):
        assert value is prepared
        assert len(permutations) == 16
        assert all(sorted(order) == list(range(lengths[-1])) for order in permutations)
        return {"tables": {}, "fixture": True}

    monkeypatch.setattr(reduced, "prepare_candidates", prepare)
    monkeypatch.setattr(windows, "build_window_block", build)
    monkeypatch.setattr(
        runner,
        "_window_payload",
        lambda result, value: {"status": "completed", "same_preparation": value is prepared},
    )
    block = _find(blocks, "shared-tables")
    assert runner.execute_block(block, manifest, pilot=True)["same_preparation"]
    assert runner.execute_block(block, manifest, pilot=False)["same_preparation"]
    assert lengths == [256, 4096]


def test_d1_to_d3_and_a1_to_a2_consume_receipts_without_reacquisition(
    blocks, manifest, monkeypatch
):
    primary, preparation = {"synthetic": "D1"}, {"synthetic": "A1"}
    loaded = []

    def load(path, source, plan_hash, identity):
        loaded.append((source, path, identity))
        return {
            "status": "completed",
            "data": primary if source.parameters["section"] == "D1-D2" else preparation,
        }

    monkeypatch.setattr(runner, "load_block", load)
    monkeypatch.setattr(dependency, "d1_block", lambda *a, **k: pytest.fail("reacquired D1"))
    monkeypatch.setattr(adaptivity, "a1_block", lambda *a, **k: pytest.fail("reacquired A1"))
    monkeypatch.setattr(
        dependency,
        "d3_block",
        lambda source: {"status": "completed", "same_source": source is primary},
    )
    monkeypatch.setattr(
        adaptivity,
        "a2_block",
        lambda source: {"status": "completed", "same_source": source is preparation},
    )
    assert runner.execute_block(_find(blocks, "D3"), manifest)["same_source"]
    assert runner.execute_block(_find(blocks, "A2", suite="Sigma-Wide"), manifest)["same_source"]
    assert [row[0].parameters["section"] for row in loaded] == ["D1-D2", "A1"]
    assert loaded[0][0].parameters == {"section": "D1-D2", "size": 128, "corpus": "uniform"}
    assert all(row[2] == manifest["manifest_hash"] for row in loaded)


def test_p_controls_merge_only_matching_p1_and_actual_counts(blocks, manifest, monkeypatch):
    baseline = {
        "input_sha256": "input",
        "context_hex": "context",
        "wire_hex": "wire",
        "wall_time_ns": 100,
    }
    counts = [
        {
            "algorithm": "SHA512",
            "domain": "INIT_FRAME",
            "calls": 7,
            "input_bytes": 200,
            "output_bytes": 448,
        }
    ]
    observed = {**baseline, "primitive_counts": counts}

    def load(path, block, *args):
        return {
            "status": "completed",
            "data": {
                "metrics": observed
                if block.parameters["section"] == "instrumentation"
                else baseline
            },
        }

    calls = []
    monkeypatch.setattr(runner, "load_block", load)
    monkeypatch.setattr(
        performance,
        "run_block",
        lambda *args, **kwargs: calls.append((args, kwargs)) or {"status": "completed"},
    )
    calibration = {"synthetic": "frozen"}
    for section in ("P2", "P3", "P7", "P8"):
        suite = "Sigma-Deep" if section == "P8" else "Sigma-Wide"
        runner.execute_block(_find(blocks, section, suite=suite), manifest, calibration=calibration)
    assert all(
        args[2] is calibration and kwargs["managed_process_group"] is True for args, kwargs in calls
    )
    assert calls[1][1]["baseline"]["primitive_counts"] is counts
    assert "primitive_counts" not in baseline
    observed["wire_hex"] = "wrong-pair"
    with pytest.raises(ValueError, match="instrumentation differs"):
        runner.execute_block(
            _find(blocks, "P3", suite="Sigma-Wide"), manifest, calibration=calibration
        )


def test_pilot_d1_is_thirteen_primary_plus_three_other_rows(blocks):
    selected = runner.pilot_blocks(blocks)
    d1 = [b for b in selected if b.parameters["section"] == "D1-D2"]
    primary = [b for b in d1 if b.parameters["size"] == 128 and b.parameters["corpus"] == "uniform"]
    assert len(d1) == 16
    assert [b.block for b in primary] == list(range(13))
    assert {
        (b.parameters["size"], b.parameters["corpus"], b.block) for b in d1 if b not in primary
    } == {(128, "structured", 0), (8192, "uniform", 0), (8192, "structured", 0)}
    assert {b.block for b in selected if b.parameters["section"] == "D3"} <= {
        b.block for b in primary
    }
    assert all(b.block == 0 for b in selected if b.parameters["section"] in {"A1", "A2"})


def test_provisional_time_control_is_measured_before_freezing_workload_and_lot(
    tmp_path, blocks, monkeypatch
):
    p1 = _find(blocks, "P1", suite="Sigma-Wide", size=128)
    control = _find(blocks, "P3", suite="Sigma-Wide", size=128, controls="IteratedHash-Time")
    provisional = runner._calibration_provisional((p1, control))
    key = performance.calibration_key(runner.performance_job(control))
    assert provisional["cells"][key]["lot_iterations"] == 1
    assert provisional["cells"][key]["control_iterations"] == 1
    rows = [
        {
            "block": asdict(block),
            "block_id": str(index),
            "status": "completed",
            "metrics": {"wall_time_ns": wall},
        }
        for index, (block, wall) in enumerate(((p1, 100_000_000), (control, 10_000_000)))
    ]
    monkeypatch.setattr(runner, "expand_plan", lambda plan: (p1, control))
    untouched = copy.deepcopy(provisional)
    frozen_path = runner._freeze_calibration(tmp_path, rows)
    frozen = json.loads(frozen_path.read_bytes())
    assert frozen["schema"] == "sigma-paper-calibration-v1"
    assert frozen["cells"][key]["control_iterations"] == 10
    assert frozen["cells"][key]["lot_iterations"] == 1
    assert provisional == untouched
    rows[0]["metrics"]["wall_time_ns"] *= 2
    with pytest.raises(ValueError, match="already frozen"):
        runner._freeze_calibration(tmp_path, rows)


def test_check_and_acquire_cannot_dispatch_without_s1_s2_evidence(tmp_path, monkeypatch, capsys):
    def blocked(root):
        raise ValueError("S1/S2 evidence absent")

    monkeypatch.setattr(runner, "_load_readiness", blocked)
    monkeypatch.setattr(
        runner, "_active_manifest", lambda *a, **k: pytest.fail("created manifest before gates")
    )
    monkeypatch.setattr(
        resources, "BudgetLedger", lambda *a, **k: pytest.fail("started ledger before gates")
    )
    for command in ("check", "pilot", "acquire"):
        assert runner.main([command, "--workspace", str(tmp_path)]) == 2
        assert "S1/S2 evidence absent" in capsys.readouterr().err
    assert not list(tmp_path.iterdir())


def test_report_cli_is_read_only_for_acquisition(tmp_path, manifest, monkeypatch, capsys):
    pointer = tmp_path / "active-confirmatory.json"
    pointer.write_bytes(canonical_json({"manifest": str(tmp_path / "manifest.json")}))
    monkeypatch.setattr(runner, "load_manifest", lambda path, **kwargs: manifest)
    monkeypatch.setattr(
        runner, "freeze_manifest", lambda *a, **k: pytest.fail("report created study")
    )
    monkeypatch.setattr(
        runner, "execute_block", lambda *a, **k: pytest.fail("report acquired observations")
    )
    monkeypatch.setattr(
        runner, "_dispatch", lambda *a, **k: pytest.fail("report dispatched acquisition")
    )

    class Ledger:
        def __init__(self, root, plan):
            assert root == tmp_path

        def checkpoint(self, phase):
            assert phase == "report"

        def run(self, job):
            assert job.phase == "report"
            assert job.command[3] == "_report"
            assert job.output == tmp_path / "report"
            job.output.mkdir()
            (job.output / "runner-report.json").write_bytes(
                canonical_json({"coverage": {"complete": False}, "synthetic": True})
            )
            return {"status": "completed"}

    monkeypatch.setattr(resources, "BudgetLedger", Ledger)
    assert runner.main(["report", "--workspace", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["coverage"] == {"complete": False}


def test_report_consumer_uses_retained_records_without_changing_them(
    tmp_path, manifest, monkeypatch
):
    records = [{"block_id": "fixture", "status": "completed", "data": {"raw": b"exact"}}]
    before = copy.deepcopy(records)
    monkeypatch.setattr(runner, "audit_records", lambda source: (records, {"complete": False}))
    monkeypatch.setattr(
        runner, "execute_block", lambda *a, **k: pytest.fail("report acquired data")
    )
    monkeypatch.setattr(
        figures,
        "report",
        lambda data, source, output, **kwargs: {
            "coverage": {"complete": False},
            "same_rows": data is records,
        },
    )
    output = tmp_path / "report"
    result = runner._report(manifest, output)
    assert result["same_rows"] is True
    assert records == before
    assert (output / "runner-report.json").exists()


def _projection_row(block, *, cpu=100, wall=200, metrics=None, depth=35):
    return {
        "block": asdict(block),
        "charged_cpu_ns": cpu,
        "block_wall_ns": wall - 1,
        "attempt_wall_ns": wall,
        "retained_bytes": 10,
        "observed_depths": [depth],
        "metrics": metrics or {},
    }


def _project(monkeypatch, blocks, rows, calibration=None, *, pilot_cpu=None):
    monkeypatch.setattr(runner, "expand_plan", lambda plan: tuple(blocks))
    return runner.project_resources(
        rows,
        {"charged_child_cpu_ns": 0, "started_wall_ns": 0, "finished_wall_ns": 0},
        {
            "phase_cpu_ns": {
                "pilot": sum(row["charged_cpu_ns"] for row in rows)
                if pilot_cpu is None
                else pilot_cpu
            },
            "elapsed_wall_ns": 0,
            "retained_bytes": 0,
        },
        calibration or {"cells": {}},
    )


def test_projection_separates_single_instrumentation_from_calibrated_lots(blocks, monkeypatch):
    timing = _find(blocks, "P1", suite="Sigma-Wide", size=128)
    instrumentation = _find(blocks, "instrumentation", suite="Sigma-Wide", size=128)
    rows = [
        _projection_row(
            timing,
            metrics={"lot_iterations": 1, "warmups": 2, "lot_cpu_ns": 10, "wall_time_ns": 20},
        ),
        _projection_row(instrumentation, cpu=40, wall=60),
    ]
    calibration = {
        "cells": {
            performance.calibration_key(runner.performance_job(timing)): {"lot_iterations": 10}
        }
    }
    projection = _project(monkeypatch, (timing, instrumentation), rows, calibration)
    by_section = {row["group"][1]: row for row in projection["cells"]}
    # One-off CPU overhead 100-(1+2)*10=70; frozen lot plus warmups costs 12*10.
    assert by_section["P1"]["cpu_ns"] == 190
    assert by_section["P1"]["wall_ns"] == 380
    assert by_section["instrumentation"]["cpu_ns"] == 40
    assert by_section["instrumentation"]["wall_ns"] == 60
    assert projection["projected_cpu_ns"]["P"] == 230
    assert projection["projected_serial_wall_ns"]["P"] == 440
    assert projection["passed"] is True


def test_projection_scales_time_control_workload_after_provisional_measurement(blocks, monkeypatch):
    control = _find(blocks, "P3", suite="Sigma-Wide", size=128, controls="IteratedHash-Time")
    row = _projection_row(
        control,
        metrics={"lot_iterations": 1, "warmups": 2, "lot_cpu_ns": 10, "wall_time_ns": 20},
    )
    calibration = {
        "cells": {
            performance.calibration_key(runner.performance_job(control)): {
                "lot_iterations": 1,
                "control_iterations": 10,
            }
        }
    }
    projection = _project(monkeypatch, (control,), [row], calibration)
    assert projection["projected_cpu_ns"]["P"] == 70 + 3 * 10 * 10
    assert projection["projected_serial_wall_ns"]["P"] == 140 + 3 * 20 * 10


@pytest.mark.parametrize("section", ("P1", "P5"))
def test_projection_standard_hashes_have_no_sigma_round_multiplier(blocks, monkeypatch, section):
    block = _find(blocks, section, suite="SHA-512")
    row = _projection_row(
        block,
        metrics={"lot_iterations": 1, "warmups": 2, "lot_cpu_ns": 10, "wall_time_ns": 20},
    )
    row["observed_depths"] = []
    calibration = {
        "cells": {performance.calibration_key(runner.performance_job(block)): {"lot_iterations": 1}}
    }
    projection = _project(monkeypatch, (block,), [row], calibration)
    assert projection["cells"][0]["operation_factor"] == 1
    assert projection["projected_cpu_ns"]["P"] == 100
    assert projection["projected_serial_wall_ns"]["P"] == 200


@pytest.mark.parametrize(
    "metadata,factor",
    [
        ({"observed_depths": [6]}, 35 / 3),
        ({"observed_depths": [6, 27]}, 35 / 6),
        ({}, 70),
        ({"observed_depths": None}, 70),
        ({"observed_depths": [6, 99]}, 70),
        ({"observed_depths": [6, True]}, 70),
        ({"observed_depths": [6, 7, 8]}, 70),
    ],
)
def test_projection_a2_covers_two_continuations_and_preserves_unknown_guard(
    blocks, monkeypatch, metadata, factor
):
    block = _find(blocks, "A2", suite="Sigma-Wide")
    row = _projection_row(block)
    row.pop("observed_depths")
    row.update(metadata)
    projection = _project(monkeypatch, (block,), [row])
    assert projection["cells"][0]["operation_factor"] == pytest.approx(factor)
    assert projection["projected_cpu_ns"]["A"] == pytest.approx(100 * factor)
    assert projection["projected_serial_wall_ns"]["A"] == pytest.approx(200 * factor)


def test_projection_a2_group_factor_is_independent_of_summary_order(blocks, monkeypatch):
    block = _find(blocks, "A2", suite="Sigma-Wide")
    single = _projection_row(block, cpu=100, depth=6)
    paired = _projection_row(block, cpu=1000, depth=6)
    paired["observed_depths"] = [6, 27]
    first = _project(monkeypatch, (block,), [single, paired])
    reversed_rows = _project(monkeypatch, (block,), [paired, single])
    assert first["cells"] == reversed_rows["cells"]
    assert first["cells"][0]["operation_factor"] == pytest.approx(35 / 3)
    assert first["projected_cpu_ns"]["A"] == pytest.approx(1000 * 35 / 6)


def test_projection_d3_fixed_rounds_d4_frames_and_worst_case_window_transitions(
    blocks, monkeypatch
):
    d3, d4, window = (_find(blocks, name) for name in ("D3", "D4", "shared-tables"))
    rows = [
        _projection_row(d3, depth=3),
        _projection_row(d4, depth=3),
        _projection_row(window, metrics={"physical_transitions": 54 * 256}),
    ]
    projection = _project(monkeypatch, (d3, d4, window), rows)
    by_section = {row["group"][1]: row for row in projection["cells"]}
    assert by_section["D3"]["operation_factor"] == 1
    assert by_section["D4"]["operation_factor"] == 16
    assert by_section["shared-tables"]["operation_factor"] == 16
    # When the pilot cache saved work, the full run still pays every logical transition.
    rows[-1]["metrics"]["physical_transitions"] = 54
    projection = _project(monkeypatch, (window,), rows[-1:])
    assert projection["cells"][0]["operation_factor"] == 4096


@pytest.mark.parametrize("minutes,passed", ((15, True), (15.001, False), (20, False)))
def test_projection_requires_twenty_five_percent_pilot_cpu_reserve(monkeypatch, minutes, passed):
    projection = _project(monkeypatch, (), [], pilot_cpu=int(minutes * 60_000_000_000))
    assert projection["reserve_fraction"] == 0.25
    assert projection["passed"] is passed
    assert ("pilot CPU" in projection["violations"]) is not passed


def test_started_ledger_allows_confirmatory_freeze_without_replacing_pilot(
    tmp_path, manifest, monkeypatch
):
    (tmp_path / "resource-ledger.json").write_bytes(canonical_json({"started_wall_ns": 123}))
    frozen = []

    def freeze(root, phase, *, master):
        frozen.append((root, phase, master))
        return {**manifest, "phase": phase}

    monkeypatch.setattr(runner, "freeze_manifest", freeze)
    with pytest.raises(ValueError, match="original pilot manifest"):
        runner._active_manifest(tmp_path, "pilot")
    assert not frozen
    assert runner._active_manifest(tmp_path, "confirmatory")["phase"] == "confirmatory"
    assert frozen[0][0:2] == (tmp_path, "confirmatory")
    assert len(frozen[0][2]) == 32


@pytest.mark.parametrize("remaining_evidence", ("manifest-directory", "ledger-attempt"))
def test_missing_confirmatory_pointer_never_replaces_existing_study_seeds(
    tmp_path, monkeypatch, remaining_evidence
):
    ledger = {"started_wall_ns": 123, "attempts": [{"phase": "pilot"}]}
    artifact = tmp_path / "confirmatory" / "existing-seed" / "manifest.json"
    if remaining_evidence == "manifest-directory":
        artifact.parent.mkdir(parents=True)
        artifact.write_bytes(b"retained original manifest, never overwrite")
    else:
        ledger["attempts"].append({"phase": "C"})
    ledger_path = tmp_path / "resource-ledger.json"
    ledger_path.write_bytes(canonical_json(ledger))
    before = ledger_path.read_bytes()
    monkeypatch.setattr(
        runner, "freeze_manifest", lambda *a, **k: pytest.fail("replaced confirmatory seeds")
    )
    with pytest.raises(ValueError, match="original confirmatory identity must be recovered"):
        runner._active_manifest(tmp_path, "confirmatory")
    assert ledger_path.read_bytes() == before
    assert not (tmp_path / "active-confirmatory.json").exists()
    if artifact.exists():
        assert artifact.read_bytes() == b"retained original manifest, never overwrite"


@pytest.mark.parametrize("changed", ("pilot_manifest_hash", "source_hash", "calibration_sha256"))
def test_acquire_rejects_projection_from_other_pilot_before_creating_study(
    tmp_path, manifest, monkeypatch, changed
):
    pilot = {**manifest, "source_hash": "current-source"}
    calibration = tmp_path / "calibration.json"
    calibration.write_bytes(canonical_json({"synthetic": "frozen"}))
    projection = {
        "passed": True,
        "pilot_manifest_hash": pilot["manifest_hash"],
        "source_hash": pilot["source_hash"],
        "calibration_sha256": runner.sha256_file(calibration),
    }
    projection[changed] = "different-study"
    (tmp_path / "pilot-projection.json").write_bytes(canonical_json(projection))
    monkeypatch.setattr(runner, "_load_readiness", lambda root: {})

    def active(root, phase):
        assert phase == "pilot", "confirmatory study created before dependency validation"
        return pilot

    monkeypatch.setattr(runner, "_active_manifest", active)
    monkeypatch.setattr(resources, "BudgetLedger", lambda *a, **k: pytest.fail("started ledger"))
    with pytest.raises(ValueError, match="pilot projection differs"):
        runner._acquire(tmp_path, 0)


@pytest.mark.parametrize("changed", ("pilot_manifest_hash", "source_hash", "calibration_sha256"))
def test_check_never_announces_authorization_for_an_unrelated_projection(
    tmp_path, manifest, monkeypatch, capsys, changed
):
    pilot = {**manifest, "source_hash": "current-source"}
    calibration = tmp_path / "calibration.json"
    calibration.write_bytes(canonical_json({"synthetic": "frozen"}))
    projection = {
        "passed": True,
        "pilot_manifest_hash": pilot["manifest_hash"],
        "source_hash": pilot["source_hash"],
        "calibration_sha256": runner.sha256_file(calibration),
    }
    projection[changed] = "different-study"
    (tmp_path / "pilot-projection.json").write_bytes(canonical_json(projection))
    (tmp_path / "active-pilot.json").write_bytes(
        canonical_json({"manifest": str(tmp_path / "manifest.json")})
    )
    monkeypatch.setattr(runner, "_load_readiness", lambda root: {})
    monkeypatch.setattr(runner, "load_manifest", lambda path, **kwargs: pilot)
    monkeypatch.setattr(resources, "BudgetLedger", lambda *a, **k: pytest.fail("started ledger"))
    assert runner.main(["check", "--workspace", str(tmp_path)]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert "pilot projection differs" in output.err


@pytest.mark.parametrize("state", ("exhausted", "absent", "not-started"))
def test_check_never_announces_authorization_without_live_original_accounting(
    tmp_path, manifest, monkeypatch, capsys, state
):
    pilot = {**manifest, "source_hash": "current-source"}
    (tmp_path / "calibration.json").write_bytes(canonical_json({"synthetic": "frozen"}))
    (tmp_path / "pilot-projection.json").write_bytes(
        canonical_json(
            {
                "passed": True,
                "pilot_manifest_hash": pilot["manifest_hash"],
                "source_hash": pilot["source_hash"],
                "calibration_sha256": runner.sha256_file(tmp_path / "calibration.json"),
            }
        )
    )
    (tmp_path / "active-pilot.json").write_bytes(
        canonical_json({"manifest": str(tmp_path / "manifest.json")})
    )
    started = None if state == "not-started" else 123
    if state != "absent":
        (tmp_path / "resource-ledger.json").write_bytes(
            canonical_json({"started_wall_ns": started})
        )
    monkeypatch.setattr(runner, "_load_readiness", lambda root: {})
    monkeypatch.setattr(runner, "load_manifest", lambda path, **kwargs: pilot)

    class Ledger:
        def __init__(self, root, plan):
            assert root == tmp_path
            assert state != "absent", "check recreated missing accounting"

        def snapshot(self):
            return {"started_wall_ns": started}

        def checkpoint(self, phase):
            assert state == "exhausted"
            raise resources.BudgetExceeded("synthetic exhausted resource ledger")

        def start(self):
            pytest.fail("check started S3")

        def run(self, job):
            pytest.fail("check dispatched a worker")

    monkeypatch.setattr(resources, "BudgetLedger", Ledger)
    assert runner.main(["check", "--workspace", str(tmp_path)]) == 2
    output = capsys.readouterr()
    assert not output.out
    assert {
        "exhausted": "synthetic exhausted resource ledger",
        "absent": "pilot resource accounting is absent",
        "not-started": "pilot resource accounting has not started",
    }[state] in output.err


@pytest.mark.parametrize(
    "defect", ("failed-gate", "short-fuzz", "S1-pending", "S2-pending", "changed-source")
)
def test_real_readiness_checker_rejects_missing_evidence(tmp_path, monkeypatch, defect):
    from scripts import validate_project

    source = tmp_path / "source.py"
    source.write_text("# inert source binding fixture\n")
    sources = {source.name: runner.sha256_file(source)}
    engineering = {"passed": True, "fuzz_iterations_per_codec": 10000, "source_files": sources}
    review = {"S1": "passed", "S2": "passed", "source_files": sources}
    if defect == "failed-gate":
        engineering["passed"] = False
    elif defect == "short-fuzz":
        engineering["fuzz_iterations_per_codec"] = 9999
    elif defect in {"S1-pending", "S2-pending"}:
        review[defect[:2]] = "pending"
    else:
        source.write_text("# changed after engineering validation\n")
    engineering_path, review_path = tmp_path / "engineering.json", tmp_path / "review.json"
    engineering_path.write_bytes(canonical_json(engineering))
    review_path.write_bytes(canonical_json(review))
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    monkeypatch.setattr(validate_project, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(validate_project, "ACTIVE_SCRIPTS", ())
    monkeypatch.setattr(
        runner, "source_manifest", lambda: {source.name: runner.sha256_file(source)}
    )
    expected = (
        "the complete engineering gate must pass first"
        if defect in {"failed-gate", "short-fuzz"}
        else "engineering gate source binding is incomplete or changed"
        if defect == "changed-source"
        else "independent S1/S2 review of these exact sources is required"
    )
    with pytest.raises(ValueError, match=expected):
        runner._gate_sources(engineering_path, review_path)


def test_worker_rejects_nonpilot_block_before_dispatch(tmp_path, blocks, manifest, monkeypatch):
    block = next(b for b in blocks if b.parameters["section"] == "D1-D2" and b.block == 399)
    source = {
        **manifest,
        "blocks": [{**asdict(block), "block_id": block.identity(runner.FROZEN_PLAN_HASH)}],
    }
    monkeypatch.setattr(runner, "load_manifest", lambda path, **kwargs: source)
    monkeypatch.setattr(
        runner, "execute_block", lambda *a, **k: pytest.fail("acquired outside pilot")
    )
    output = tmp_path / "summary.json"
    with pytest.raises(ValueError, match="outside the frozen pilot subset"):
        runner._worker(
            tmp_path / "manifest.json", block.identity(runner.FROZEN_PLAN_HASH), output, None
        )
    assert not output.exists()


@pytest.mark.parametrize("status", ("completed", "error"))
def test_worker_commits_receipt_and_depth_summary_even_on_terminal_error(
    tmp_path, blocks, manifest, monkeypatch, status
):
    block = _find(blocks, "shared-tables")
    identity = block.identity(runner.FROZEN_PLAN_HASH)
    source = {**manifest, "blocks": [{**asdict(block), "block_id": identity}]}
    result = {"status": status, "physical_transitions": 123, "t": 4, "k": 3}
    monkeypatch.setattr(runner, "load_manifest", lambda path, **kwargs: source)
    monkeypatch.setattr(runner, "execute_block", lambda *a, **k: result)
    output = tmp_path / "summary.json"
    if status == "error":
        with pytest.raises(SystemExit) as exc:
            runner._worker(tmp_path / "manifest.json", identity, output, None)
        assert exc.value.code == 1
    else:
        runner._worker(tmp_path / "manifest.json", identity, output, None)
    summary = json.loads(output.read_bytes())
    assert summary["status"] == status
    assert summary["metrics"] == {"physical_transitions": 123}
    assert summary["observed_depths"] == [6]
    record_path = tmp_path / block.battery / identity
    assert summary["receipt_sha256"] == runner.sha256_file(record_path / "receipt.json")
    assert (
        runner.load_block(record_path, block, runner.FROZEN_PLAN_HASH, manifest["manifest_hash"])[
            "data"
        ]
        == result
    )


def test_dispatch_stops_after_one_failed_supervisor_attempt(blocks, manifest, monkeypatch):
    attempts = []

    class Ledger:
        def run(self, job):
            attempts.append(job)
            return {"status": "timeout", "reason": "synthetic ceiling"}

    monkeypatch.setattr(
        runner, "load_block", lambda *a, **k: pytest.fail("read failed attempt as success")
    )
    with pytest.raises(RuntimeError, match="dispatch stopped: timeout"):
        runner._dispatch(Ledger(), manifest, _find(blocks, "T1"), None)
    assert len(attempts) == 1
