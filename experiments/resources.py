"""Persistent, conservative resource accounting for canonical S3 subprocesses.

This is a sequential supervisor, not a scheduler or an OS security boundary.
Workers must remain in their new process group and reap their children. Linux
/proc observations include waited-child CPU and are reconciled with wait4.
Sampling has finite resolution: stop margins precede the caps; detected overruns
or unauditable leases block further dispatch rather than hiding consumed work.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import resource
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .seeds import canonical_json

PHASE_MINUTES = {"pilot": 20, "C": 15, "T": 15, "W": 120, "D": 90, "A": 25, "P": 160, "report": 35}
SECOND_NS = 1_000_000_000
POLL_SECONDS = 0.05
TERM_GRACE_SECONDS = 0.2
STOP_MARGIN_NS = SECOND_NS
_HZ = os.sysconf("SC_CLK_TCK")


class BudgetBlocked(RuntimeError):
    """Evidence or an earlier attempt requires explicit review before dispatch."""


class BudgetExceeded(BudgetBlocked):
    """A resource cap or the conservative stop margin prevents more work."""


@dataclass(frozen=True)
class Job:
    command: tuple[str, ...]
    phase: str
    output: Path
    log: Path
    workers: int = 1
    section: str = ""
    cwd: Path | None = None

    def __post_init__(self) -> None:
        if self.phase not in PHASE_MINUTES:
            raise ValueError("unknown resource phase")
        if not self.command or any(
            not isinstance(part, str) or not part or "\0" in part for part in self.command
        ):
            raise ValueError("a nonempty argv without NUL is required")
        if type(self.workers) is not int or not 1 <= self.workers <= 4:
            raise ValueError("jobs may reserve one to four workers")

    @property
    def exclusive(self) -> bool:
        return self.phase == "P" or (self.phase == "A" and self.section in {"A1", "A2"})


def _proc(pid: int) -> dict[str, Any] | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
        tail = raw[raw.rfind(")") + 2 :].split()
        return {
            "pid": pid,
            "state": tail[0],
            "ppid": int(tail[1]),
            "pgrp": int(tail[2]),
            "start_ticks": tail[19],
            "cpu_ns": sum(int(tail[index]) for index in (11, 12, 13, 14)) * SECOND_NS // _HZ,
        }
    except (OSError, ValueError, IndexError):
        return None


def _boot_id() -> str:
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def _identity() -> dict[str, Any]:
    proc = _proc(os.getpid())
    if proc is None:
        raise BudgetBlocked("Linux process identity is unavailable")
    return {"pid": proc["pid"], "start_ticks": proc["start_ticks"], "boot_id": _boot_id()}


def _alive(identity: Mapping[str, Any]) -> bool:
    if identity.get("boot_id") != _boot_id():
        return False
    proc = _proc(int(identity["pid"]))
    return (
        proc is not None
        and proc["start_ticks"] == identity.get("start_ticks")
        and proc["state"] != "Z"
    )


def _self_cpu_ns() -> int:
    usage = resource.getrusage(resource.RUSAGE_SELF)
    return round((usage.ru_utime + usage.ru_stime) * SECOND_NS)


def _group(pgrp: int) -> list[dict[str, Any]]:
    members = []
    for path in Path("/proc").iterdir():
        if path.name.isdigit():
            proc = _proc(int(path.name))
            if proc is not None and proc["pgrp"] == pgrp:
                members.append(proc)
    # Avoid counting a reaped process twice when its CPU has moved to its parent.
    return [
        member
        for member in members
        if (current := _proc(member["pid"])) is not None
        and current["start_ticks"] == member["start_ticks"]
    ]


def _no_symlinks(path: Path) -> None:
    for part in (path, *path.parents):
        if part.is_symlink():
            raise BudgetBlocked(f"symlink in resource workspace path: {part}")


def _hash_artifact(path: Path) -> str:
    _no_symlinks(path)
    if not path.exists():
        raise BudgetBlocked("expected worker output is absent")
    if path.is_file():
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()
    if not path.is_dir():
        raise BudgetBlocked("worker output must be a regular file or directory")
    entries = []
    for child in sorted(path.rglob("*")):
        _no_symlinks(child)
        if child.is_file():
            entries.append((child.relative_to(path).as_posix(), _hash_artifact(child)))
        elif not child.is_dir():
            raise BudgetBlocked("nonregular member in worker output")
    return hashlib.sha256(canonical_json(entries)).hexdigest()


class BudgetLedger:
    """Persistent leases and accounting; constructing it does not start S3."""

    def __init__(self, root: Path, plan: Mapping[str, Any]) -> None:
        if ".." in Path(root).parts:
            raise BudgetBlocked("workspace must not contain parent traversal")
        self.root = Path(root).absolute()
        _no_symlinks(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        budget = plan["budgets"]
        expected = {
            "cpu_minutes": PHASE_MINUTES,
            "cpu_total_minutes": 480,
            "wall_minutes": 240,
            "max_workers": 4,
            "retained_bytes": 2 << 30,
        }
        if any(budget.get(key) != value for key, value in expected.items()):
            raise ValueError("resource limits differ from the approved immutable plan")
        self.limits: dict[str, Any] = {
            "phase_cpu_ns": {
                phase: minutes * 60 * SECOND_NS for phase, minutes in PHASE_MINUTES.items()
            },
            "total_cpu_ns": 480 * 60 * SECOND_NS,
            "wall_ns": 240 * 60 * SECOND_NS,
            "max_workers": 4,
            "retained_bytes": 2 << 30,
            "scratch_bytes": 2 << 30,
        }
        self._original_limits = json.loads(canonical_json(self.limits))
        self.plan_hash = hashlib.sha256(canonical_json(plan)).hexdigest()
        self.identity = _identity()
        self.owner_key = (
            f"{self.identity['boot_id']}:{self.identity['pid']}:{self.identity['start_ticks']}"
        )
        self.parent_baseline = _self_cpu_ns()
        self.path = self.root / "resource-ledger.json"
        self.lock_path = self.root / "resource-ledger.lock"
        self.phase = "pilot"
        with self._locked():
            pass

    def _automatic_limits(self) -> dict[str, Any]:
        return {
            **self._original_limits,
            "phase_cpu_ns": dict.fromkeys(PHASE_MINUTES, self._original_limits["total_cpu_ns"]),
        }

    def _authorization_receipt(self, receipt: Any, state: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(receipt, Mapping):
            raise BudgetBlocked("explicit user authorization receipt is required")
        try:
            checked = json.loads(canonical_json(dict(receipt)))
        except (TypeError, ValueError) as exc:
            raise BudgetBlocked("invalid automatic campaign authorization receipt") from exc
        if (
            checked.get("schema") != "sigma-paper-automatic-campaign-authorization-v1"
            or checked.get("authority") != "user"
            or checked.get("global_limits_preserved") is not True
            or checked.get("plan_hash") != self.plan_hash
            or type(checked.get("original_started_wall_ns")) is not int
            or checked["original_started_wall_ns"] != state["started_wall_ns"]
            or state["started_wall_ns"] is None
            or any(
                not isinstance(checked.get(key), str) or not checked[key].strip()
                for key in ("instruction", "request_reference")
            )
            or any(
                not isinstance(checked.get(key), str)
                or len(checked[key]) != 64
                or any(c not in "0123456789abcdef" for c in checked[key])
                for key in ("source_hash", "previous_pilot_manifest_hash")
            )
        ):
            raise BudgetBlocked("authorization does not preserve the original ledger identity")
        timestamp = checked.get("authorized_at_utc")
        try:
            if not isinstance(timestamp, str) or not timestamp.endswith("Z"):
                raise ValueError("UTC timestamp required")
            if datetime.fromisoformat(timestamp[:-1] + "+00:00").tzinfo != timezone.utc:
                raise ValueError("UTC timestamp required")
        except ValueError as exc:
            raise BudgetBlocked("authorization requires a valid UTC timestamp") from exc
        return checked

    def _validate_limits(self, state: dict[str, Any]) -> None:
        authorization = state.get("automatic_campaign_authorization")
        expected = self._original_limits
        if authorization is not None:
            if not isinstance(authorization, dict):
                raise BudgetBlocked("invalid persisted automatic campaign authorization")
            receipt = self._authorization_receipt(authorization.get("receipt"), state)
            if (
                authorization.get("receipt_sha256")
                != hashlib.sha256(canonical_json(receipt)).hexdigest()
                or authorization.get("previous_limits") != self._original_limits
                or not (
                    authorization.get("previous_blocked_reason") is None
                    or isinstance(authorization["previous_blocked_reason"], str)
                )
            ):
                raise BudgetBlocked("persisted authorization hash or original limits changed")
            expected = self._automatic_limits()
        if state.get("limits") != expected:
            raise BudgetBlocked("ledger identity/limits changed; never reset it")
        self.limits = expected

    def authorize_automatic_campaign(self, receipt: Mapping[str, Any]) -> dict[str, Any]:
        """Record the user's phase-cap override without restarting or refunding S3."""
        with self._locked() as state:
            checked = self._authorization_receipt(receipt, state)
            if any(attempt["status"] == "active" for attempt in state["attempts"]):
                raise BudgetBlocked("cannot authorize while a resource attempt is active")
            previous = state.get("automatic_campaign_authorization")
            if previous is not None:
                if previous["receipt"] != checked:
                    raise BudgetBlocked("a different authorization cannot replace the original")
                return json.loads(canonical_json(previous))
            authorization = {
                "receipt": checked,
                "receipt_sha256": hashlib.sha256(canonical_json(checked)).hexdigest(),
                "previous_limits": self._original_limits,
                "previous_blocked_reason": state["blocked_reason"],
            }
            state["automatic_campaign_authorization"] = authorization
            state["limits"] = self._automatic_limits()
            obsolete_phase_blocks = {
                reason
                for phase in PHASE_MINUTES
                for reason in (
                    f"CPU limit reached for {phase}; all dispatch blocked",
                    f"CPU limit/stop margin for {phase}",
                )
            }
            if state["blocked_reason"] in obsolete_phase_blocks:
                state["blocked_reason"] = None
            result = json.loads(canonical_json(authorization))
        self.limits = self._automatic_limits()
        return result

    def _checked_path(self, path: Path) -> Path:
        path = Path(path)
        if ".." in path.parts:
            raise BudgetBlocked("job paths must not contain parent traversal")
        candidate = path.absolute() if path.is_absolute() else self.root / path
        _no_symlinks(candidate)
        if not candidate.is_relative_to(self.root) or candidate == self.root:
            raise BudgetBlocked("job output/log must be inside the resource workspace")
        if candidate.relative_to(self.root).parts[0] in {
            "scratch",
            self.path.name,
            self.lock_path.name,
        }:
            raise BudgetBlocked("job output/log overlaps reserved resource paths")
        return candidate

    @contextmanager
    def _locked(self) -> Iterator[dict[str, Any]]:
        _no_symlinks(self.root)
        _no_symlinks(self.lock_path)
        descriptor = os.open(self.lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            _no_symlinks(self.path)
            if self.path.exists():
                state = json.loads(self.path.read_bytes())
                if (
                    state.get("schema") != "sigma-paper-resource-ledger-v1"
                    or state.get("plan_hash") != self.plan_hash
                ):
                    raise BudgetBlocked("ledger identity/limits changed; never reset it")
                self._validate_limits(state)
            else:
                state = {
                    "schema": "sigma-paper-resource-ledger-v1",
                    "plan_hash": self.plan_hash,
                    "limits": self.limits,
                    "started_wall_ns": None,
                    "started_monotonic_ns": None,
                    "started_boot_id": None,
                    "last_wall_ns": None,
                    "elapsed_wall_ns": 0,
                    "phase_cpu_ns": dict.fromkeys(PHASE_MINUTES, 0),
                    "owners": {},
                    "attempts": [],
                    "blocked_reason": None,
                }
            if set(state["phase_cpu_ns"]) != set(PHASE_MINUTES) or any(
                type(value) is not int or value < 0 for value in state["phase_cpu_ns"].values()
            ):
                raise BudgetBlocked("invalid persisted resource accounting")
            try:
                yield state
            finally:
                temporary_fd, name = tempfile.mkstemp(prefix=".resource-ledger-", dir=self.root)
                try:
                    with os.fdopen(temporary_fd, "wb") as handle:
                        handle.write(canonical_json(state) + b"\n")
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(name, self.path)
                    directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(directory)
                    finally:
                        os.close(directory)
                finally:
                    if os.path.exists(name):
                        os.unlink(name)
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _account(self, state: dict[str, Any], phase: str) -> None:
        if state["started_wall_ns"] is None:
            return
        now = time.time_ns()
        if now < state["last_wall_ns"]:
            state["blocked_reason"] = (
                "wall clock moved backwards; absolute deadline cannot be extended"
            )
        state["last_wall_ns"] = max(now, state["last_wall_ns"])
        elapsed = now - state["started_wall_ns"]
        if state["started_boot_id"] == _boot_id():
            elapsed = max(elapsed, time.monotonic_ns() - state["started_monotonic_ns"])
        state["elapsed_wall_ns"] = max(state["elapsed_wall_ns"], elapsed)
        cpu = _self_cpu_ns()
        previous = state["owners"].get(self.owner_key, 0)
        state["phase_cpu_ns"][phase] += max(0, cpu - previous)
        state["owners"][self.owner_key] = cpu
        for attempt in state["attempts"]:
            if attempt["status"] == "active" and not _alive(attempt["owner"]):
                state["blocked_reason"] = (
                    f"unauditable active lease after supervisor loss: {attempt['id']}"
                )

    def _disk_usage(self) -> tuple[int, int]:
        def unreadable(error: OSError) -> None:
            # fwalk raises root errors directly; child cleanup can race descent.
            if not isinstance(error, FileNotFoundError):
                raise error

        _no_symlinks(self.root)
        retained = scratch = 0
        # Check every entry through its open parent, without restatting all ancestors.
        for directory, directories, files, descriptor in os.fwalk(
            self.root, follow_symlinks=False, onerror=unreadable
        ):
            relative = Path(directory).relative_to(self.root)
            for name in (*directories, *files):
                try:
                    info = os.stat(name, dir_fd=descriptor, follow_symlinks=False)
                except FileNotFoundError:
                    continue  # An atomic rename/removal can occur between samples.
                if stat.S_ISREG(info.st_mode):
                    if (*relative.parts, name)[0] == "scratch":
                        scratch += info.st_size
                    else:
                        retained += info.st_size
                elif not stat.S_ISDIR(info.st_mode):
                    raise BudgetBlocked("nonregular member in resource workspace")
        _no_symlinks(self.root)
        if not self.root.is_dir():
            raise BudgetBlocked("resource workspace disappeared during scan")
        return retained, scratch

    def _reason(self, state: dict[str, Any], phase: str, *, margin: bool) -> str | None:
        if state["blocked_reason"]:
            return state["blocked_reason"]
        for exhausted_phase, used in state["phase_cpu_ns"].items():
            if used >= self.limits["phase_cpu_ns"][exhausted_phase]:
                state["blocked_reason"] = (
                    f"CPU limit reached for {exhausted_phase}; all dispatch blocked"
                )
                return state["blocked_reason"]
        reserve = STOP_MARGIN_NS if margin else 0
        if state["phase_cpu_ns"][phase] + reserve >= self.limits["phase_cpu_ns"][phase]:
            return f"CPU limit/stop margin for {phase}"
        if sum(state["phase_cpu_ns"].values()) + reserve >= self.limits["total_cpu_ns"]:
            return "total CPU limit/stop margin"
        if state["elapsed_wall_ns"] + reserve >= self.limits["wall_ns"]:
            return "absolute wall limit/stop margin"
        try:
            retained, scratch = self._disk_usage()
        except (OSError, BudgetBlocked) as exc:
            state["blocked_reason"] = f"workspace is not auditable: {exc}"
            return state["blocked_reason"]
        state["retained_bytes"], state["scratch_bytes"] = retained, scratch
        if retained > self.limits["retained_bytes"] or scratch > self.limits["scratch_bytes"]:
            return "retention/scratch byte limit"
        return None

    def start(self) -> None:
        """Call at the first real pilot, never during S1/S2 development."""
        with self._locked() as state:
            if state["started_wall_ns"] is None:
                state["started_wall_ns"] = state["last_wall_ns"] = time.time_ns()
                state["started_monotonic_ns"] = time.monotonic_ns()
                state["started_boot_id"] = _boot_id()
                state["owners"][self.owner_key] = _self_cpu_ns()
            self._account(state, "pilot")
            reason = self._reason(state, "pilot", margin=True)
            if reason:
                raise BudgetExceeded(reason)

    def checkpoint(self, phase: str) -> dict[str, Any]:
        if phase not in PHASE_MINUTES:
            raise ValueError("unknown resource phase")
        self.phase = phase
        with self._locked() as state:
            self._account(state, phase)
            reason = (
                self._reason(state, phase, margin=True)
                if state["started_wall_ns"] is not None
                else None
            )
            if reason:
                raise BudgetExceeded(reason)
            return json.loads(canonical_json(state))

    def snapshot(self) -> dict[str, Any]:
        with self._locked() as state:
            self._account(state, self.phase)
            return json.loads(canonical_json(state))

    def _observe(self, attempt_id: str, phase: str, cpu_ns: int) -> str | None:
        with self._locked() as state:
            self._account(state, phase)
            attempt = next(item for item in state["attempts"] if item["id"] == attempt_id)
            delta = max(0, cpu_ns - attempt["charged_child_cpu_ns"])
            state["phase_cpu_ns"][phase] += delta
            attempt["charged_child_cpu_ns"] += delta
            return self._reason(state, phase, margin=True)

    def run(self, job: Job) -> dict[str, Any]:
        """Run one canonical job; a validated completed job is reused, not run."""
        output, log = self._checked_path(job.output), self._checked_path(job.log)
        if output == log or log.is_relative_to(output) or output.is_relative_to(log):
            raise BudgetBlocked("output and log paths must be separate")
        effective_cwd = Path(job.cwd if job.cwd is not None else self.root).absolute()
        _no_symlinks(effective_cwd)
        if not effective_cwd.is_dir():
            raise BudgetBlocked("worker cwd must exist")
        effective_cwd = effective_cwd.resolve(strict=True)
        if self.snapshot()["started_wall_ns"] is None:
            if job.phase != "pilot":
                raise BudgetBlocked("pilot must start before other S3 phases")
            self.start()
        self.phase = job.phase
        identity = {
            "command": list(job.command),
            "cwd": str(effective_cwd),
            "phase": job.phase,
            "section": job.section,
            "workers": job.workers,
            "output": str(output),
            "log": str(log),
        }
        attempt_id = hashlib.sha256(canonical_json(identity)).hexdigest()
        with self._locked() as state:
            self._account(state, job.phase)
            reason = self._reason(state, job.phase, margin=True)
            if reason:
                raise BudgetExceeded(reason)
            for old in state["attempts"]:
                if old["id"] == attempt_id:
                    if old["status"] != "completed":
                        raise BudgetBlocked(
                            "earlier attempt requires review; no automatic scientific retry"
                        )
                    if (
                        _hash_artifact(output) != old["output_sha256"]
                        or _hash_artifact(log) != old["log_sha256"]
                    ):
                        state["blocked_reason"] = (
                            "completed evidence changed; no automatic reacquisition"
                        )
                        raise BudgetBlocked(state["blocked_reason"])
                    self._account(state, job.phase)
                    return {**old, "reused": True}
                if old["status"] == "active":
                    raise BudgetBlocked(
                        "sequential supervisor has an active lease; exclusive jobs cannot overlap"
                    )
                if old["output"] == str(output) or old["log"] == str(log):
                    raise BudgetBlocked("another attempt owns this evidence path")
            if output.exists() or log.exists():
                raise BudgetBlocked("unregistered evidence exists; do not overwrite or reacquire")
            attempt = {
                **identity,
                "id": attempt_id,
                "status": "active",
                "owner": self.identity,
                "exclusive": job.exclusive,
                "charged_child_cpu_ns": 0,
                "pid": None,
                "started_wall_ns": time.time_ns(),
            }
            state["attempts"].append(attempt)
        output.parent.mkdir(parents=True, exist_ok=True)
        log.parent.mkdir(parents=True, exist_ok=True)
        scratch = self.root / "scratch" / attempt_id
        _no_symlinks(scratch)
        scratch.mkdir(parents=True, exist_ok=True)
        result: dict[str, Any] = {"status": "error", "reason": "worker did not launch"}
        process: subprocess.Popen[bytes] | None = None
        final_cpu = 0
        try:
            self._checked_path(output)
            self._checked_path(log)
            with log.open("xb") as handle:
                handle.write(
                    canonical_json(
                        {
                            "command": list(job.command),
                            "cwd": str(effective_cwd),
                            "phase": job.phase,
                        }
                    )
                    + b"\n"
                )
                handle.flush()
                process = subprocess.Popen(
                    job.command,
                    cwd=effective_cwd,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    env={**os.environ, "TMPDIR": str(scratch)},
                )
                with self._locked() as state:
                    entry = next(item for item in state["attempts"] if item["id"] == attempt_id)
                    entry["pid"] = process.pid
                    child = _proc(process.pid)
                    entry["child_start_ticks"] = child["start_ticks"] if child else None
                result, final_cpu = self._supervise(process, job, attempt_id)
        except BaseException as exc:
            result = {
                "status": "cancelled" if isinstance(exc, KeyboardInterrupt) else "error",
                "reason": f"supervision exception: {type(exc).__name__}: {exc}",
            }
        finally:
            if process is not None and process.returncode is None:
                self._signal(process.pid, signal.SIGKILL)
                _pid, wait_status, usage = os.wait4(process.pid, 0)
                process.returncode = os.waitstatus_to_exitcode(wait_status)
                final_cpu = round((usage.ru_utime + usage.ru_stime) * SECOND_NS)
            self._observe(attempt_id, job.phase, final_cpu)
        try:
            if result["status"] == "completed":
                result["output_sha256"] = _hash_artifact(output)
            result["log_sha256"] = _hash_artifact(log) if log.exists() else None
            if result["status"] == "completed":
                _no_symlinks(scratch)
                shutil.rmtree(scratch)
        except BudgetBlocked as exc:
            result = {"status": "unverifiable", "reason": str(exc)}
        with self._locked() as state:
            self._account(state, job.phase)
            entry = next(item for item in state["attempts"] if item["id"] == attempt_id)
            reason = self._reason(state, job.phase, margin=False)
            if reason and result["status"] == "completed":
                result.update(status="cancelled", reason=reason)
            entry.update(
                result,
                finished_wall_ns=time.time_ns(),
                final_wait4_cpu_ns=final_cpu,
                reused=False,
                process_completion_is_scientific_success=False,
            )
            if result["status"] == "unverifiable" or reason:
                state["blocked_reason"] = result.get("reason", reason)
            return json.loads(canonical_json(entry))

    @staticmethod
    def _signal(pgrp: int, sig: int) -> None:
        with suppress(ProcessLookupError):
            os.killpg(pgrp, sig)

    def _supervise(
        self, process: subprocess.Popen[bytes], job: Job, attempt_id: str
    ) -> tuple[dict[str, Any], int]:
        stop_reason = None
        term_at = None
        while True:
            pid, wait_status, usage = os.wait4(process.pid, os.WNOHANG)
            if pid:
                process.returncode = os.waitstatus_to_exitcode(wait_status)
                cpu = round((usage.ru_utime + usage.ru_stime) * SECOND_NS)
                reason = self._observe(attempt_id, job.phase, cpu)
                if _group(process.pid):
                    self._signal(process.pid, signal.SIGKILL)
                    return {
                        "status": "unverifiable",
                        "reason": "worker exited with uncollected process-group members",
                    }, cpu
                if stop_reason or reason:
                    reason = stop_reason or reason
                    assert reason is not None
                    return {
                        "status": "timeout" if "wall" in reason else "cancelled",
                        "reason": reason,
                        "returncode": process.returncode,
                    }, cpu
                return {
                    "status": "completed" if process.returncode == 0 else "error",
                    "reason": "worker exited",
                    "returncode": process.returncode,
                }, cpu
            members = _group(process.pid)
            cpu = sum(member["cpu_ns"] for member in members)
            reason = self._observe(attempt_id, job.phase, cpu)
            if reason and term_at is None:
                stop_reason, term_at = reason, time.monotonic()
                self._signal(process.pid, signal.SIGTERM)
            if term_at is not None and time.monotonic() - term_at >= TERM_GRACE_SECONDS:
                self._signal(process.pid, signal.SIGKILL)
            time.sleep(POLL_SECONDS)
