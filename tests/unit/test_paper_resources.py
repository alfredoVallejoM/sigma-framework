from __future__ import annotations

import fcntl
import json
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from experiments import resources
from experiments.resources import BudgetBlocked, BudgetExceeded, BudgetLedger, Job

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux /proc/wait4 contract")
PLAN_PATH = Path(__file__).parents[2] / "experiments" / "plan.json"


def _plan() -> dict:
    return json.loads(PLAN_PATH.read_text())


def _job(root: Path, code: str | None = None, *, phase: str = "pilot", name: str = "one") -> Job:
    script = code or "from pathlib import Path; import sys; Path(sys.argv[1]).write_text('done')"
    return Job(
        (sys.executable, "-B", "-c", script, str(root / f"{name}.json")),
        phase,
        root / f"{name}.json",
        root / f"{name}.log",
    )


def test_development_is_exempt_and_absolute_start_survives_resume(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    assert ledger.snapshot()["started_wall_ns"] is None
    assert sum(ledger.snapshot()["phase_cpu_ns"].values()) == 0
    with pytest.raises(BudgetBlocked):
        ledger.run(_job(tmp_path, phase="C"))
    ledger.start()
    original = ledger.snapshot()["started_wall_ns"]
    resumed = BudgetLedger(tmp_path, _plan())
    assert resumed.snapshot()["started_wall_ns"] == original
    with resumed._locked() as state:
        state["started_wall_ns"] -= 240 * 60 * resources.SECOND_NS
        state["started_monotonic_ns"] -= 240 * 60 * resources.SECOND_NS
    with pytest.raises(BudgetExceeded, match="wall"):
        resumed.run(_job(tmp_path))
    assert not (tmp_path / "one.json").exists()


def test_completed_evidence_is_reused_and_tampering_never_reacquires(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    job = _job(tmp_path)
    first = ledger.run(job)
    assert first["status"] == "completed"
    assert first["process_completion_is_scientific_success"] is False
    before = ledger.snapshot()
    second = BudgetLedger(tmp_path, _plan()).run(job)
    assert second["reused"] is True
    assert second["pid"] == first["pid"]
    after = ledger.snapshot()
    assert len(after["attempts"]) == len(before["attempts"]) == 1
    assert after["phase_cpu_ns"]["pilot"] >= before["phase_cpu_ns"]["pilot"]
    job.output.write_text("tampered")
    with pytest.raises(BudgetBlocked, match="evidence changed"):
        ledger.run(job)
    assert job.output.read_text() == "tampered"


def test_new_supervisor_resume_charges_its_full_cpu_lifetime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    with ledger._locked() as state:
        state["phase_cpu_ns"]["pilot"] = 123
    monkeypatch.setattr(resources, "_self_cpu_ns", lambda: 400_000_000)
    resumed = BudgetLedger(tmp_path, _plan())
    resumed.owner_key = "synthetic-new-supervisor"
    assert resumed.snapshot()["phase_cpu_ns"]["pilot"] == 400_000_123
    assert resumed.snapshot()["phase_cpu_ns"]["pilot"] == 400_000_123


def test_effective_canonical_cwd_is_part_of_resume_identity(tmp_path: Path) -> None:
    root = tmp_path / "ledger"
    other = tmp_path / "other"
    other.mkdir()
    ledger = BudgetLedger(root, _plan())
    job = _job(
        root, "from pathlib import Path; import sys; Path(sys.argv[1]).write_text(str(Path.cwd()))"
    )
    first = ledger.run(job)
    assert first["cwd"] == str(root.resolve())
    assert job.output.read_text() == first["cwd"]
    assert json.loads(job.log.read_text().splitlines()[0])["cwd"] == first["cwd"]
    equivalent = ledger.run(replace(job, cwd=root / "."))
    assert equivalent["reused"] is True and equivalent["id"] == first["id"]
    with pytest.raises(BudgetBlocked, match="owns this evidence path"):
        ledger.run(replace(job, cwd=other))
    assert len(ledger.snapshot()["attempts"]) == 1


def test_worker_and_reaped_child_cpu_are_charged_with_parent_overhead(tmp_path: Path) -> None:
    script = """
import subprocess,sys
from pathlib import Path
subprocess.run([sys.executable,'-c','import time; end=time.process_time()+0.06\\nwhile time.process_time()<end: pass'], check=True)
Path(sys.argv[1]).write_text('joined')
"""
    ledger = BudgetLedger(tmp_path, _plan())
    result = ledger.run(_job(tmp_path, script))
    assert result["status"] == "completed"
    assert result["final_wait4_cpu_ns"] >= 50_000_000
    assert result["charged_child_cpu_ns"] >= result["final_wait4_cpu_ns"]
    assert ledger.snapshot()["phase_cpu_ns"]["pilot"] >= result["charged_child_cpu_ns"]
    assert list((tmp_path / "scratch").iterdir()) == []


def test_cpu_stop_is_orderly_and_never_a_scientific_no_match(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Reserve almost the whole immutable pilot cap: a brief synthetic process
    # exercises cancellation without changing production limits or running a pilot.
    monkeypatch.setattr(resources, "STOP_MARGIN_NS", 20 * 60 * resources.SECOND_NS - 150_000_000)
    marker = tmp_path / "term-seen"
    script = f"""
import signal,time
from pathlib import Path
def stop(*args):
    Path({str(marker)!r}).write_text('TERM')
    raise SystemExit(0)
signal.signal(signal.SIGTERM,stop)
while True: pass
"""
    ledger = BudgetLedger(tmp_path, _plan())
    result = ledger.run(_job(tmp_path, script))
    assert result["status"] == "cancelled"
    assert "CPU" in result["reason"]
    assert marker.read_text() == "TERM"
    assert result["returncode"] == 0
    with pytest.raises(BudgetBlocked):
        ledger.run(_job(tmp_path, script))


def test_failed_attempt_is_preserved_and_not_automatically_retried(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    job = _job(tmp_path, "raise SystemExit(7)")
    result = ledger.run(job)
    assert result["status"] == "error"
    assert result["returncode"] == 7
    assert job.log.exists()
    with pytest.raises(BudgetBlocked, match="earlier attempt"):
        ledger.run(job)
    assert len(ledger.snapshot()["attempts"]) == 1


def test_lost_active_lease_blocks_without_resetting_accounting(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    with ledger._locked() as state:
        state["phase_cpu_ns"]["T"] = 123456789
        state["attempts"].append(
            {
                "id": "lost",
                "status": "active",
                "owner": {"pid": 999999999, "start_ticks": "0", "boot_id": resources._boot_id()},
            }
        )
    resumed = BudgetLedger(tmp_path, _plan())
    with pytest.raises(BudgetExceeded, match="unauditable active lease"):
        resumed.checkpoint("T")
    snapshot = resumed.snapshot()
    assert snapshot["phase_cpu_ns"]["T"] >= 123456789
    assert snapshot["attempts"][0]["status"] == "active"
    assert snapshot["blocked_reason"]


def test_live_lease_prevents_parallel_dispatch_and_exclusive_overlap(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    with ledger._locked() as state:
        state["attempts"].append(
            {
                "id": "live",
                "status": "active",
                "owner": ledger.identity,
                "workers": 4,
                "exclusive": True,
            }
        )
    with pytest.raises(BudgetBlocked, match="active lease"):
        ledger.run(_job(tmp_path, phase="T"))
    assert not (tmp_path / "one.json").exists()


def test_limits_cannot_be_extended_or_phase_usage_reset(tmp_path: Path) -> None:
    plan = _plan()
    plan["budgets"]["wall_minutes"] += 1
    with pytest.raises(ValueError, match="immutable plan"):
        BudgetLedger(tmp_path, plan)
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    with ledger._locked() as state:
        state["phase_cpu_ns"]["W"] = state["limits"]["phase_cpu_ns"]["W"]
    with pytest.raises(BudgetExceeded, match="CPU"):
        BudgetLedger(tmp_path, _plan()).checkpoint("W")
    with pytest.raises(ValueError):
        Job((sys.executable, "-c", "pass"), "P", tmp_path / "a", tmp_path / "b", workers=5)
    assert Job((sys.executable, "-c", "pass"), "P", tmp_path / "a", tmp_path / "b").exclusive
    assert Job(
        (sys.executable, "-c", "pass"), "A", tmp_path / "a", tmp_path / "b", section="A2"
    ).exclusive


def test_exhausted_phase_persistently_blocks_a_different_phase(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    with ledger._locked() as state:
        state["phase_cpu_ns"]["pilot"] = state["limits"]["phase_cpu_ns"]["pilot"]
    with pytest.raises(BudgetExceeded, match="pilot; all dispatch blocked"):
        ledger.checkpoint("pilot")
    resumed = BudgetLedger(tmp_path, _plan())
    with pytest.raises(BudgetExceeded, match="pilot; all dispatch blocked"):
        resumed.checkpoint("C")
    with pytest.raises(BudgetExceeded, match="pilot; all dispatch blocked"):
        resumed.run(_job(tmp_path, phase="C"))
    snapshot = resumed.snapshot()
    assert snapshot["phase_cpu_ns"]["pilot"] >= snapshot["limits"]["phase_cpu_ns"]["pilot"]
    assert snapshot["blocked_reason"]
    assert not snapshot["attempts"] and not (tmp_path / "one.json").exists()


@pytest.mark.parametrize("scratch", [False, True])
def test_retention_and_scratch_limits_include_sparse_bytes(tmp_path: Path, scratch: bool) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    path = tmp_path / "scratch" / "large" if scratch else tmp_path / "large"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as handle:
        handle.truncate((2 << 30) + 1)
    with pytest.raises(BudgetExceeded, match="byte limit"):
        ledger.checkpoint("pilot")


def test_output_and_log_cannot_escape_or_traverse_symlinks(tmp_path: Path) -> None:
    workspace = tmp_path / "work"
    ledger = BudgetLedger(workspace, _plan())
    outside = tmp_path / "outside"
    outside.mkdir()
    (workspace / "link").symlink_to(outside, target_is_directory=True)
    for output in (outside / "out", workspace / "link" / "out", Path("../out")):
        with pytest.raises(BudgetBlocked):
            ledger.run(Job((sys.executable, "-c", "pass"), "pilot", output, workspace / "log"))
    assert list(outside.iterdir()) == []


def test_flock_serializes_independent_supervisors(tmp_path: Path) -> None:
    BudgetLedger(tmp_path, _plan())
    entered, done = tmp_path / "entered", tmp_path / "done"
    code = """
import json,sys
from pathlib import Path
from experiments.resources import BudgetLedger
root,plan,entered,done=map(Path,sys.argv[1:])
entered.write_text('before-lock')
BudgetLedger(root,json.loads(plan.read_text())).snapshot()
done.write_text('after-lock')
"""
    with (tmp_path / "resource-ledger.lock").open("r+b") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        process = subprocess.Popen(
            (
                sys.executable,
                "-B",
                "-c",
                code,
                str(tmp_path),
                str(PLAN_PATH),
                str(entered),
                str(done),
            ),
            cwd=PLAN_PATH.parents[1],
        )
        deadline = time.monotonic() + 5
        while not entered.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        try:
            assert entered.exists()
            assert process.poll() is None
            assert not done.exists()
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
            process.wait(timeout=5)
    assert process.returncode == 0
    assert done.exists()
