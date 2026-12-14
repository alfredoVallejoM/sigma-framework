from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments import automatic
from experiments.resources import BudgetExceeded


def test_exhausted_budget_prevents_custody_copy(tmp_path, monkeypatch):
    class Exhausted:
        def __init__(self, *args):
            pass

        def checkpoint(self, phase):
            raise BudgetExceeded("total CPU limit/stop margin")

    monkeypatch.setattr(automatic, "BudgetLedger", Exhausted)
    monkeypatch.setattr(automatic, "load_plan", lambda: {})
    mirrors = [tmp_path / "mirror-one", tmp_path / "mirror-two"]
    campaign = automatic._Campaign(
        SimpleNamespace(workspace=tmp_path / "data", runtime=tmp_path / "runtime", mirror=mirrors)
    )
    with pytest.raises(BudgetExceeded, match="total CPU"):
        campaign.preserve("terminal")
    assert campaign.cut == 0
    assert all(not path.exists() for path in mirrors)


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data, runtime = tmp_path / "data", tmp_path / "runtime"
    data.mkdir()
    receipt = tmp_path / "authorization.json"
    receipt.write_text(json.dumps({"source_hash": "a" * 64}))
    argv = [
        "--workspace",
        str(data),
        "--runtime",
        str(runtime),
        "--engineering",
        str(tmp_path / "engineering.json"),
        "--review",
        str(tmp_path / "review.json"),
        "--authorization",
        str(receipt),
        "--mirror",
        str(tmp_path / "mirror-one"),
        "--mirror",
        str(tmp_path / "mirror-two"),
    ]
    events = []
    monkeypatch.setattr(automatic, "_check_mirrors", lambda paths: None)
    monkeypatch.setattr(automatic, "load_plan", lambda: {})

    def prepare(*args):
        events.append("prepare")
        return {
            "authorization": {"receipt_sha256": "b" * 64},
            "pilot_manifest": {"manifest_hash": "c" * 64},
        }

    def pilot(root):
        events.append("pilot")
        return {"passed": False, "violations": ["planning cost only"]}

    def preserve(self, label):
        events.append("preserve:" + label)

    class Ledger:
        def __init__(self, root, plan):
            assert root == data

        def checkpoint(self, phase):
            assert phase == "report"
            events.append("checkpoint")

    monkeypatch.setattr(automatic, "prepare_automatic_campaign", prepare)
    monkeypatch.setattr(automatic, "_pilot", pilot)
    monkeypatch.setattr(automatic._Campaign, "preserve", preserve)
    monkeypatch.setattr(automatic, "BudgetLedger", Ledger)
    return argv, data, runtime, events


def test_automatic_executor_runs_paired_flow_and_finishes_after_custody(setup, monkeypatch):
    argv, data, runtime, events = setup
    results = iter(
        (
            {"status": "incomplete", "dispatched": 256},
            {
                "status": "completed",
                "dispatched": 1,
                "report": {"coverage": {"exact_complete": True}},
            },
        )
    )

    def acquire(root, limit):
        assert root == data and limit == 256
        events.append("acquire")
        return next(results)

    monkeypatch.setattr(automatic, "_acquire", acquire)
    assert automatic.main(argv) == 0
    assert events == [
        "prepare",
        "pilot",
        "preserve:pilot-complete",
        "acquire",
        "preserve:batch-1",
        "checkpoint",
        "acquire",
        "preserve:batch-2",
        "checkpoint",
    ]
    state = json.loads((runtime / "automatic-campaign-progress.json").read_bytes())
    assert state["status"] == "completed" and state["batch"] == 2
    assert state["planning_projection_passed"] is False


def test_second_executor_cannot_overwrite_progress_or_enter_science(setup, monkeypatch):
    argv, data, runtime, events = setup
    runtime.mkdir()
    progress = runtime / "automatic-campaign-progress.json"
    progress.write_bytes(b"first owner's progress")
    with automatic._exclusive(data):
        assert automatic.main(argv) == 2
    assert not events
    assert progress.read_bytes() == b"first owner's progress"


def test_global_guard_blocks_completed_status_after_custody(setup, monkeypatch):
    argv, _data, runtime, events = setup
    monkeypatch.setattr(automatic, "_acquire", lambda *args: {"status": "completed"})

    class Exhausted:
        def __init__(self, *args):
            pass

        def checkpoint(self, phase):
            events.append("global-stop")
            raise BudgetExceeded("total CPU limit/stop margin")

    monkeypatch.setattr(automatic, "BudgetLedger", Exhausted)
    assert automatic.main(argv) == 2
    state = json.loads((runtime / "automatic-campaign-progress.json").read_bytes())
    assert state["status"] == "stopped" and "total CPU" in state["reason"]
    assert events[-3:] == ["preserve:batch-1", "global-stop", "preserve:terminal"]


def test_scientific_failure_stops_without_retry(setup, monkeypatch):
    argv, _data, runtime, events = setup

    def failure(*args):
        events.append("failed-acquire")
        raise RuntimeError("retained failed attempt")

    monkeypatch.setattr(automatic, "_acquire", failure)
    assert automatic.main(argv) == 2
    assert events.count("failed-acquire") == 1
    state = json.loads((runtime / "automatic-campaign-progress.json").read_bytes())
    assert state["status"] == "stopped" and state["reason"] == "retained failed attempt"
