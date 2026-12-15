import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "paper_unlimited", Path(__file__).with_name("paper_unlimited.py")
)
controller = importlib.util.module_from_spec(spec)
spec.loader.exec_module(controller)


@pytest.fixture
def guard(monkeypatch):
    monkeypatch.setattr(
        controller, "POLICY_HASH", hashlib.sha256(controller.canonical_json({})).hexdigest()
    )
    ledger = object.__new__(controller.UnlimitedLedger)
    ledger.limits = {
        "phase_cpu_ns": {"P": 1},
        "total_cpu_ns": 1,
        "wall_ns": 1,
        "retained_bytes": 50,
        "scratch_bytes": 50,
    }
    ledger._disk_usage = lambda: (0, 0)
    state = {
        "unlimited_execution_policy": {
            "sha256": hashlib.sha256(controller.canonical_json({})).hexdigest(),
            "receipt": {},
        },
        "blocked_reason": None,
        "phase_cpu_ns": {"P": 10**30},
        "elapsed_wall_ns": 10**30,
        "limits": ledger.limits,
    }
    return ledger, state


def test_expired_time_and_cpu_are_unlimited_without_reset_or_infinite_json(guard):
    ledger, state = guard
    original = copy.deepcopy(state)
    limits = ledger.limits
    assert ledger._reason(state, "P", margin=True) is None
    assert ledger.limits is limits
    assert state["phase_cpu_ns"] == original["phase_cpu_ns"]
    assert state["elapsed_wall_ns"] == original["elapsed_wall_ns"]
    assert state["limits"] == original["limits"]
    json.dumps(state, allow_nan=False)


def test_disk_limits_and_integrity_blocks_still_apply(guard):
    ledger, state = guard
    ledger._disk_usage = lambda: (51, 0)
    assert ledger._reason(state, "P", margin=False) == "retention/scratch byte limit"
    state["blocked_reason"] = "completed evidence changed; no automatic reacquisition"
    assert ledger._reason(state, "P", margin=True) == state["blocked_reason"]
    assert ledger.limits["wall_ns"] == 1


def test_unrecorded_override_is_rejected(guard):
    ledger, state = guard
    state["unlimited_execution_policy"]["sha256"] = "other"
    with pytest.raises(controller.resources.BudgetBlocked):
        ledger._reason(state, "P", margin=True)


def test_driver_finishes_despite_one_nanosecond_administrative_caps(tmp_path):
    driver = controller.unlimited_performance_driver()
    job = {"battery": "P1", "suite": "SHA-512", "bytes": 128}
    calibration = {
        "frozen": True,
        "cells": {controller.performance.calibration_key(job): {"lot_iterations": 1}},
    }
    result = driver(
        job, b"S" * 32, calibration, scratch=tmp_path, timeout_seconds=1e-9, cpu_limit_ns=1
    )
    assert result["status"] == "completed", result
    assert result["metrics"]["block_wall_ns"] > 1
    assert result["metrics"]["worker_total_cpu_ns"] > 1


@pytest.mark.parametrize("bad", [{"seed": b""}, {"cpu_limit_ns": 0}, {"timeout_seconds": -1}])
def test_original_input_validation_remains(tmp_path, bad):
    driver = controller.unlimited_performance_driver()
    args = {"seed": b"S" * 32, "scratch": tmp_path, "timeout_seconds": 1, "cpu_limit_ns": 1}
    args.update(bad)
    with pytest.raises(ValueError):
        driver({}, calibration={}, **args)
