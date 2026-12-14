from __future__ import annotations

import fcntl
import json
import os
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


def test_disk_scan_recounts_nested_files_growth_and_sparse_scratch(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    baseline = ledger.path.stat().st_size + ledger.lock_path.stat().st_size
    retained = tmp_path / "nested" / "deeper" / "record"
    retained.parent.mkdir(parents=True)
    retained.write_bytes(b"abc")
    similarly_named = tmp_path / "scratch-other" / "record"
    similarly_named.parent.mkdir()
    similarly_named.write_bytes(b"12345")
    scratch = tmp_path / "scratch" / "attempt" / "input"
    scratch.parent.mkdir(parents=True)
    with scratch.open("wb") as handle:
        handle.truncate(1 << 20)
    assert ledger._disk_usage() == (baseline + 8, 1 << 20)

    retained.write_bytes(b"x" * 37)
    with scratch.open("r+b") as handle:
        handle.truncate((2 << 30) + 1)
    assert ledger._disk_usage() == (baseline + 42, (2 << 30) + 1)
    retained.unlink()
    scratch.write_bytes(b"s")
    assert ledger._disk_usage() == (baseline + 5, 1)


def test_disk_scan_does_not_repeat_ancestor_checks_per_entry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    baseline = ledger.path.stat().st_size + ledger.lock_path.stat().st_size
    directory = tmp_path
    for level in range(8):
        directory /= str(level)
        directory.mkdir()
        for index in range(4):
            (directory / f"{index}.bin").write_bytes(b"x")
    checked = []
    original = resources._no_symlinks

    def check_root(path: Path) -> None:
        checked.append(path)
        original(path)

    monkeypatch.setattr(resources, "_no_symlinks", check_root)
    assert ledger._disk_usage() == (baseline + 32, 0)
    assert checked == [tmp_path, tmp_path]


@pytest.mark.parametrize("kind", ["file", "directory", "dangling", "fifo"])
def test_disk_scan_rejects_nonregular_entries_without_following_them(
    tmp_path: Path, kind: str
) -> None:
    workspace = tmp_path / "work"
    ledger = BudgetLedger(workspace, _plan())
    ledger.start()
    nested = workspace / "nested"
    nested.mkdir()
    entry = nested / "entry"
    if kind == "fifo":
        os.mkfifo(entry)
    else:
        target = tmp_path / "outside"
        if kind == "directory":
            target.mkdir()
        elif kind == "file":
            target.write_bytes(b"outside")
        entry.symlink_to(target, target_is_directory=kind == "directory")
    with pytest.raises(BudgetExceeded, match="workspace is not auditable"):
        ledger.checkpoint("pilot")
    assert ledger.snapshot()["blocked_reason"]


def test_disk_scan_propagates_unreadable_directory_and_persists_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()

    def unreadable_walk(*_args, **kwargs):
        kwargs["onerror"](PermissionError("unreadable directory"))
        return iter(())

    monkeypatch.setattr(resources.os, "fwalk", unreadable_walk)
    with pytest.raises(BudgetExceeded, match="unreadable directory"):
        ledger.checkpoint("pilot")
    assert "unreadable directory" in ledger.snapshot()["blocked_reason"]


def test_disk_scan_tolerates_child_removed_before_fwalk_descends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    baseline = ledger.path.stat().st_size + ledger.lock_path.stat().st_size
    scratch = tmp_path / "scratch"
    child = scratch / "temporary"
    child.mkdir(parents=True)
    original = resources.os.fwalk

    def removing_walk(*args, **kwargs):
        for entry in original(*args, **kwargs):
            yield entry
            if Path(entry[0]) == scratch:
                child.rmdir()

    monkeypatch.setattr(resources.os, "fwalk", removing_walk)
    assert ledger._disk_usage() == (baseline, 0)
    assert not child.exists()


def test_disk_scan_does_not_ignore_missing_workspace_root(tmp_path: Path) -> None:
    workspace = tmp_path / "work"
    ledger = BudgetLedger(workspace, _plan())
    workspace.rename(tmp_path / "moved")
    with pytest.raises(FileNotFoundError):
        ledger._disk_usage()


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


def _automatic_receipt(ledger: BudgetLedger) -> dict:
    state = json.loads(ledger.path.read_bytes())
    return {
        "schema": "sigma-paper-automatic-campaign-authorization-v1",
        "authority": "user",
        "instruction": "Run scientific campaigns automatically; keep the original global limits.",
        "request_reference": "explicit user request for automatic scientific campaigns",
        "authorized_at_utc": "2026-12-14T20:00:00Z",
        "global_limits_preserved": True,
        "plan_hash": ledger.plan_hash,
        "source_hash": "a" * 64,
        "previous_pilot_manifest_hash": "b" * 64,
        "original_started_wall_ns": state["started_wall_ns"],
    }


def test_automatic_authorization_preserves_all_original_accounting_and_resumes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(resources, "_self_cpu_ns", lambda: 0)
    monkeypatch.setattr(resources.time, "time_ns", lambda: 10_000_000_000)
    monkeypatch.setattr(resources.time, "monotonic_ns", lambda: 10_000)
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    earlier_instance = BudgetLedger(tmp_path, _plan())
    with ledger._locked() as state:
        state["phase_cpu_ns"]["pilot"] = ledger.limits["phase_cpu_ns"]["pilot"] + 17
        state["phase_cpu_ns"]["W"] = 23
        state["owners"]["earlier-supervisor"] = 123
        state["attempts"].append({"id": "retained", "status": "completed", "cost": 456})
        state["blocked_reason"] = "CPU limit reached for pilot; all dispatch blocked"
    before = json.loads(ledger.path.read_bytes())
    receipt = _automatic_receipt(ledger)
    authorization = ledger.authorize_automatic_campaign(receipt)
    after = json.loads(ledger.path.read_bytes())
    assert authorization["previous_limits"] == before["limits"]
    assert authorization["previous_blocked_reason"] == before["blocked_reason"]
    assert after["blocked_reason"] is None
    assert after["limits"]["phase_cpu_ns"] == dict.fromkeys(
        resources.PHASE_MINUTES, before["limits"]["total_cpu_ns"]
    )
    for key in before["limits"].keys() - {"phase_cpu_ns"}:
        assert after["limits"][key] == before["limits"][key]
    for key in before.keys() - {"limits", "blocked_reason"}:
        assert after[key] == before[key]
    assert earlier_instance.snapshot() == after
    assert earlier_instance.limits == after["limits"]
    resumed = BudgetLedger(tmp_path, _plan())
    assert resumed.authorize_automatic_campaign(receipt) == authorization
    assert resumed.snapshot() == after
    with pytest.raises(BudgetBlocked, match="different authorization"):
        resumed.authorize_automatic_campaign({**receipt, "instruction": "different request"})
    assert json.loads(ledger.path.read_bytes()) == after


def test_automatic_authorization_keeps_global_cpu_and_absolute_wall_caps(tmp_path: Path) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    ledger.authorize_automatic_campaign(_automatic_receipt(ledger))
    with ledger._locked() as state:
        state["phase_cpu_ns"]["pilot"] = 21 * 60 * resources.SECOND_NS
        assert ledger._reason(state, "C", margin=True) is None
        state["phase_cpu_ns"]["pilot"] = ledger.limits["total_cpu_ns"] - resources.STOP_MARGIN_NS
        assert ledger._reason(state, "C", margin=True) == "total CPU limit/stop margin"
        state["phase_cpu_ns"]["pilot"] = 0
        state["elapsed_wall_ns"] = ledger.limits["wall_ns"] - resources.STOP_MARGIN_NS
        assert ledger._reason(state, "C", margin=True) == "absolute wall limit/stop margin"


@pytest.mark.parametrize(
    "reason",
    ("total CPU limit/stop margin", "absolute wall limit/stop margin", "unauditable active lease"),
)
def test_automatic_authorization_does_not_clear_global_or_audit_blocks(
    tmp_path: Path, reason: str
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    with ledger._locked() as state:
        state["blocked_reason"] = reason
    ledger.authorize_automatic_campaign(_automatic_receipt(ledger))
    assert ledger.snapshot()["blocked_reason"] == reason


@pytest.mark.parametrize("defect", ("active", "start", "plan", "source", "utc", "global"))
def test_automatic_authorization_rejects_unbound_or_active_requests(
    tmp_path: Path, defect: str
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    receipt = _automatic_receipt(ledger)
    if defect == "active":
        with ledger._locked() as state:
            state["attempts"].append({"id": "active", "status": "active"})
    else:
        key, value = {
            "start": ("original_started_wall_ns", receipt["original_started_wall_ns"] + 1),
            "plan": ("plan_hash", "c" * 64),
            "source": ("source_hash", "missing"),
            "utc": ("authorized_at_utc", "2026-12-14Z"),
            "global": ("global_limits_preserved", False),
        }[defect]
        receipt[key] = value
    before = ledger.path.read_bytes()
    with pytest.raises(BudgetBlocked):
        ledger.authorize_automatic_campaign(receipt)
    assert ledger.path.read_bytes() == before


@pytest.mark.parametrize("defect", ("missing", "hash", "previous-limits", "global-limit"))
def test_automatic_authorization_reload_rejects_incomplete_or_changed_identity(
    tmp_path: Path, defect: str
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    ledger.authorize_automatic_campaign(_automatic_receipt(ledger))
    state = json.loads(ledger.path.read_bytes())
    if defect == "missing":
        del state["automatic_campaign_authorization"]
    elif defect == "hash":
        state["automatic_campaign_authorization"]["receipt"]["instruction"] = "changed"
    elif defect == "previous-limits":
        state["automatic_campaign_authorization"]["previous_limits"]["phase_cpu_ns"]["W"] += 1
    else:
        state["limits"]["wall_ns"] += 1
    ledger.path.write_bytes(resources.canonical_json(state) + b"\n")
    with pytest.raises(BudgetBlocked):
        BudgetLedger(tmp_path, _plan())


def test_automatic_authorization_failed_atomic_replace_keeps_original_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ledger = BudgetLedger(tmp_path, _plan())
    ledger.start()
    receipt = _automatic_receipt(ledger)
    before = ledger.path.read_bytes()
    with monkeypatch.context() as patch:

        def interrupted_replace(*_args) -> None:
            raise OSError("synthetic interruption before commit")

        patch.setattr(resources.os, "replace", interrupted_replace)
        with pytest.raises(OSError, match="synthetic interruption"):
            ledger.authorize_automatic_campaign(receipt)
    assert ledger.path.read_bytes() == before
    assert not list(tmp_path.glob(".resource-ledger-*"))
    resumed = BudgetLedger(tmp_path, _plan())
    assert "automatic_campaign_authorization" not in resumed.snapshot()
    resumed.authorize_automatic_campaign(receipt)
    assert BudgetLedger(tmp_path, _plan()).snapshot()["automatic_campaign_authorization"]
