"""Bounded engineering fixtures for the P protocol, never benchmark evidence."""

import copy
import os
import sys
import tempfile

import pytest

from experiments import performance
from experiments.seeds import message_bytes
from sigma import hash_bytes

SEED = b"p" * 32


def _local(tmp_path, job, baseline=None, instrumentation=False, seed=SEED):
    scratch = tmp_path / str(len(list(tmp_path.iterdir())))
    scratch.mkdir()
    return performance.execute_local(
        job,
        seed,
        {"lot_iterations": 1, "control_iterations": 3},
        scratch=scratch,
        baseline=baseline,
        instrumentation=instrumentation,
    )


@pytest.fixture
def baseline(tmp_path):
    job = {"battery": "P1", "suite": "Sigma-Wide", "bytes": 128}
    plain = _local(tmp_path, job)["metrics"]
    observed = _local(tmp_path, job, instrumentation=True)["metrics"]
    assert plain["output_sha256"] == observed["output_sha256"]
    assert "primitive_counts" not in plain
    assert observed["phase_exclusive_instrumented_wall_ns"]
    assert sum(row["calls"] for row in observed["primitive_counts"]) > 0
    plain["primitive_counts"] = observed["primitive_counts"]
    return plain


def test_frozen_calibration_uses_only_cell_factors():
    job = {"battery": "P1", "suite": "SHA-512", "bytes": 128}
    assert performance.calibration_key(job) == performance.calibration_key({**job, "block": 99})
    assert performance.calibrate_lot(job, 20_000_000)["lot_iterations"] == 5
    assert performance.calibrate_lot(job, 1)["lot_iterations"] == 8192
    assert performance.calibrate_lot({**job, "battery": "P5"}, 1)["lot_iterations"] == 1
    assert performance.calibrate_time_control(101, 10) == 11
    for invalid in (0, -1, True):
        with pytest.raises(ValueError):
            performance.calibrate_lot(job, invalid)


@pytest.mark.parametrize(
    "control", ["AnchorOnly", "PersistentOnly", "IteratedHash-Calls", "IteratedHash-Time"]
)
def test_p3_uses_the_retained_pair_and_actual_control_calls(
    tmp_path, baseline, monkeypatch, control
):
    monkeypatch.setattr(
        performance, "hash_bytes", lambda *a, **k: pytest.fail("recomputed P1 baseline")
    )
    job = {"battery": "P3", "suite": "Sigma-Wide", "bytes": 128, "control": control}
    row = _local(tmp_path, job, baseline)["metrics"]
    assert row["baseline_output_sha256"] == baseline["output_sha256"]
    assert (row["t"], row["k"]) == (baseline["t"], baseline["k"])
    assert row["control_over_sigma_wall_ratio"] > 0
    if control.startswith("Iterated"):
        calls = (
            sum(item["calls"] for item in baseline["primitive_counts"])
            if control.endswith("Calls")
            else 3
        )
        assert row["control_primitive_calls"] == calls
        assert row["control_primitive_output_bytes"] == 64 * calls
        assert row["control_primitive_input_bytes"] > 128 * calls


def test_p2_and_p7_share_evidence_and_expected_context(tmp_path, baseline):
    common = {"suite": "Sigma-Wide", "bytes": 128}
    matched = _local(tmp_path, {**common, "battery": "P2"}, baseline)["metrics"]
    assert matched["output_bytes"] == baseline["raw_window_bytes"]
    assert (matched["t"], matched["k"]) == (baseline["t"], baseline["k"])
    assert matched["control_primitive_calls"] == 1
    for operation in ("structure", "full"):
        row = _local(tmp_path, {**common, "battery": "P7", "operation": operation}, baseline)[
            "metrics"
        ]
        assert row["verified"] is True
        assert (row["t"], row["k"]) == (baseline["t"], baseline["k"])
    broken = copy.deepcopy(baseline)
    broken["context_hex"] = "00"
    with pytest.raises(ValueError, match="pairing"):
        _local(tmp_path, {**common, "battery": "P2"}, broken)
    with pytest.raises(ValueError, match="baseline"):
        _local(tmp_path, {**common, "battery": "P2"})


def test_p4_forces_research_outputs_without_digest(tmp_path):
    for mode in ("HistoryAdaptive", "HistoryFixed", "BindingFixed"):
        row = _local(
            tmp_path,
            {"battery": "P4", "suite": "Sigma-Wide", "bytes": 128, "t": 4, "k": 2, "mode": mode},
        )["metrics"]
        assert row["research_output"] is True
        assert "wire_hex" not in row
        assert row["output_bytes"] == 128


def test_p5_p6_file_resources_and_digest_identity(tmp_path):
    size = 1 << 18
    rows = [
        _local(
            tmp_path,
            {"battery": battery, "suite": "Sigma-Wide", "bytes": size, "chunk_bytes": 4096},
        )["metrics"]
        for battery in ("P5", "P6")
    ]
    expected = (
        hash_bytes(message_bytes(SEED, size), performance._context(SEED, "Sigma-Wide"))
        .to_bytes()
        .hex()
    )
    for row in rows:
        assert row["wire_hex"] == expected
        assert row["source_read_bytes"] == size
        assert row["spool_highwater_bytes"] == size
        assert row["spool_ram_ceiling_bytes"] == 1 << 20
        assert row["rolled_to_disk"] is False
        assert row["lot_iterations"] == 1 and row["warmups"] == 2
        assert row["rss_peak_bytes"] > 0
        assert row["worker_total_cpu_ns"] > 0


@pytest.mark.parametrize("backend", ["serial", "thread-2", "process-2"])
def test_p8_requires_identical_paired_outputs(tmp_path, backend):
    # Short fixed engineering trajectory bounds spawn regression cost; not a study seed.
    seed = bytes(32)
    base = _local(tmp_path, {"battery": "P1", "suite": "Sigma-Deep", "bytes": 128}, seed=seed)[
        "metrics"
    ]
    job = {"battery": "P8", "suite": "Sigma-Deep", "bytes": 128, "backend": backend}
    calibration = {
        "frozen": True,
        "cells": {performance.calibration_key(job): {"lot_iterations": 1}},
    }
    result = performance.run_block(
        job,
        seed,
        calibration,
        scratch=tmp_path,
        baseline=base,
        timeout_seconds=15,
        cpu_limit_ns=10_000_000_000,
    )
    if result["status"] == "not-applicable":
        assert backend != "serial"
        return
    assert result["status"] == "completed", result
    row = result["metrics"]
    assert row["wire_hex"] == base["wire_hex"]
    assert row["output_sha256"] == base["output_sha256"]
    assert row["executor_lifecycle"]


def test_phase_profiler_is_restored_after_error():
    assert sys.getprofile() is None
    with pytest.raises(RuntimeError, match="fixture"), performance._PhaseProfile():
        raise RuntimeError("fixture")
    assert sys.getprofile() is None


def test_scratch_sampler_counts_unlinked_spool_without_duplicate_inode(tmp_path):
    named = tmp_path / "input.bin"
    named.write_bytes(b"a" * 7)
    with named.open("rb"), tempfile.TemporaryFile(dir=tmp_path) as spool:
        spool.write(b"b" * 8192)
        spool.flush()
        if os.path.isdir(f"/proc/{os.getpid()}/fd"):
            assert performance._scratch_sample(tmp_path, os.getpid()) == 8199


@pytest.mark.parametrize("managed", [False, True])
def test_fresh_process_terminal_records_and_limits(tmp_path, managed):
    job = {"battery": "P1", "suite": "SHA-512", "bytes": 128}
    calibration = {
        "frozen": True,
        "cells": {performance.calibration_key(job): {"lot_iterations": 1}},
    }
    untouched = copy.deepcopy(calibration)
    result = performance.run_block(
        job,
        SEED,
        calibration,
        scratch=tmp_path,
        timeout_seconds=10,
        cpu_limit_ns=2_000_000_000,
        managed_process_group=managed,
    )
    assert result["status"] == "completed", result
    assert result["metrics"]["worker_total_cpu_ns"] > 0
    assert result["metrics"]["block_wall_ns"] > 0
    assert result["metrics"]["driver_cpu_ns"] > 0
    assert result["metrics"]["rss_peak_bytes"] > 0
    assert result["metrics"]["managed_process_group"] is managed
    if os.name == "posix":
        expected_group = os.getpgrp() if managed else result["metrics"]["worker_pid"]
        assert result["metrics"]["worker_pgid"] == expected_group
    assert calibration == untouched
    timeout = performance.run_block(
        job,
        SEED,
        calibration,
        scratch=tmp_path,
        timeout_seconds=0.000001,
        cpu_limit_ns=1_000_000_000,
        managed_process_group=managed,
    )
    assert timeout["status"] == "timeout"
    bad = {**job, "suite": "unknown"}
    broken = {"frozen": True, "cells": {performance.calibration_key(bad): {"lot_iterations": 1}}}
    error = performance.run_block(
        bad,
        SEED,
        broken,
        scratch=tmp_path,
        timeout_seconds=10,
        cpu_limit_ns=2_000_000_000,
        managed_process_group=managed,
    )
    assert error["status"] == "error"
    assert error["error_class"] == "ValueError"
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError, match="frozen"):
        performance.run_block(
            job,
            SEED,
            {**calibration, "frozen": False},
            scratch=tmp_path,
            timeout_seconds=1,
            cpu_limit_ns=1,
            managed_process_group=managed,
        )
