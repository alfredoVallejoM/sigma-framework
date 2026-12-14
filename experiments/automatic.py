"""Run the explicitly authorized campaign through acquisition and its final report."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import signal
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .resources import BudgetLedger, _no_symlinks
from .runner import _acquire, _pilot, load_plan, prepare_automatic_campaign
from .seeds import canonical_json

ROOT = Path(__file__).resolve().parents[1]


def _save(path: Path, data: bytes) -> None:
    _no_symlinks(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + str(os.getpid()))
    try:
        with temporary.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        descriptor = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)
    if path.read_bytes() != data:
        raise RuntimeError("custody readback differs")


def _identity(pid: int) -> dict[str, Any]:
    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    return {
        "pid": pid,
        "state": fields[0],
        "start_ticks": fields[19],
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
    }


def _same_process(actual: dict[str, Any], expected: dict[str, Any]) -> bool:
    return all(actual[key] == expected[key] for key in ("pid", "boot_id", "start_ticks"))


@contextmanager
def _exclusive(runtime: Path) -> Iterator[None]:
    _no_symlinks(runtime)
    runtime.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(
        runtime / "automatic-campaign.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
    )
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


def _check_mirrors(mirrors: list[Path]) -> None:
    for path in mirrors:
        _no_symlinks(path)
        path.mkdir(parents=True, exist_ok=True)
    if len(mirrors) != 2 or len({p.stat().st_dev for p in mirrors}) != 2:
        raise ValueError("exactly two custody mirrors on distinct devices are required")


class _Campaign:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.data, self.runtime = args.workspace, args.runtime
        self.progress_path = self.runtime / "automatic-campaign-progress.json"
        self.mirrors = args.mirror
        self.cache: dict[str, tuple[tuple[int, int, int], str]] = {}
        self.cut = 0
        self.paused_backup: dict[str, Any] | None = None
        self.state: dict[str, Any] = {
            "schema": "sigma-paper-automatic-execution-progress-v1",
            "owner": _identity(os.getpid()),
            "source": str(ROOT),
            "data": str(self.data),
            "status": "preparing",
            "old_STAT_resume_authorized": False,
            "started_utc": time.strftime("%FT%TZ", time.gmtime()),
        }

    def progress(self, status: str, **extra: Any) -> None:
        self.state.update(
            status=status, updated_utc=time.strftime("%FT%TZ", time.gmtime()), **extra
        )
        data = canonical_json(self.state)
        _save(self.progress_path, data)
        for mirror in self.mirrors:
            if mirror.is_dir():
                _save(mirror / self.progress_path.name, data)
        print(json.dumps({"status": status, **extra}, sort_keys=True), flush=True)

    def preserve(self, label: str) -> None:
        ledger = BudgetLedger(self.data, load_plan())
        ledger.checkpoint("report")
        next_check = time.monotonic() + 0.25
        self.cut += 1
        paths: list[Path] = []
        for phase in ("pilot", "confirmatory"):
            pointer = self.data / ("active-" + phase + ".json")
            if pointer.exists():
                path = Path(json.loads(pointer.read_bytes())["manifest"])
                _no_symlinks(path)
                if not path.absolute().is_relative_to(self.data):
                    raise RuntimeError("custody manifest escapes the workspace")
                if json.loads(path.read_bytes()).get("source_hash") == self.state["source_hash"]:
                    paths.extend(path.parent.rglob("*"))
        for directory in (self.data / "report", self.data / "authorization-history"):
            if directory.is_dir():
                paths.extend(directory.rglob("*"))
        if (self.data / "report.log").exists():
            paths.append(self.data / "report.log")
        copied = 0
        for path in sorted(set(paths)):
            if time.monotonic() >= next_check:
                ledger.checkpoint("report")
                next_check = time.monotonic() + 0.25
            _no_symlinks(path)
            if path.is_dir():
                continue
            if not path.is_file():
                raise RuntimeError("unsafe custody member")
            relative = path.relative_to(self.data).as_posix()
            info = path.stat()
            stamp = (info.st_ino, info.st_size, info.st_mtime_ns)
            if self.cache.get(relative, (None,))[0] == stamp:
                continue
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if relative in self.cache and self.cache[relative][1] != digest:
                raise RuntimeError("immutable scientific evidence changed")
            for mirror in self.mirrors:
                target = mirror / "data" / relative
                _no_symlinks(target)
                if target.exists():
                    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                        raise RuntimeError("custody differs; do not overwrite")
                else:
                    _save(target, data)
            self.cache[relative] = (stamp, digest)
            copied += 1
        accounting = ledger.checkpoint("report")
        metadata = {
            p.name: p.read_bytes()
            for p in self.data.iterdir()
            if p.is_file() and not p.is_symlink() and p.suffix == ".json"
        }
        metadata["automatic-campaign-user-authorization.json"] = (
            self.args.authorization.read_bytes()
        )
        metadata[self.progress_path.name] = self.progress_path.read_bytes()
        metadata["custody.json"] = canonical_json(
            {
                "cut": self.cut,
                "label": label,
                "new_files": copied,
                "files": {key: value[1] for key, value in self.cache.items()},
                "state": self.state,
                "limits": accounting["limits"],
                "phase_cpu_ns": accounting["phase_cpu_ns"],
            }
        )
        for mirror in self.mirrors:
            for name, data in metadata.items():
                _save(mirror / "checkpoints" / f"{self.cut:04d}-{label}" / name, data)
        self.progress(self.state["status"], custody_cut=self.cut, custody_files=len(self.cache))

    def pause_backup(self) -> None:
        if self.args.owned_backup_pid is None:
            return
        expected = {
            "pid": self.args.owned_backup_pid,
            "boot_id": self.args.owned_backup_boot,
            "start_ticks": self.args.owned_backup_startticks,
        }
        current = _identity(expected["pid"])
        if not _same_process(current, expected):
            raise RuntimeError("owned backup identity differs")
        if current["state"] == "T":
            return  # An existing pause belongs to its original owner.
        self.paused_backup = expected
        os.kill(expected["pid"], signal.SIGSTOP)
        deadline = time.monotonic() + 5
        while True:
            current = _identity(expected["pid"])
            if not _same_process(current, expected):
                raise RuntimeError("owned backup identity changed while pausing")
            if current["state"] == "T":
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("owned backup did not stop")
            time.sleep(0.01)
        self.progress("pilot", paused_owned_backup=expected)

    def resume_backup(self) -> None:
        if self.paused_backup is None:
            return
        try:
            current = _identity(self.paused_backup["pid"])
            if _same_process(current, self.paused_backup):
                os.kill(current["pid"], signal.SIGCONT)
                self.paused_backup = None
                self.progress(self.state["status"], owned_backup_resumed=True)
            else:
                self.paused_backup = None
        except (ProcessLookupError, FileNotFoundError):
            self.paused_backup = None

    def run(self) -> int:
        try:
            self.progress("preparing")
            _check_mirrors(self.mirrors)
            receipt = json.loads(self.args.authorization.read_bytes())
            self.state["source_hash"] = receipt["source_hash"]
            prepared = prepare_automatic_campaign(
                self.data, self.args.engineering, self.args.review, receipt
            )
            self.progress(
                "pilot",
                authorization_sha256=prepared["authorization"]["receipt_sha256"],
                pilot_manifest_hash=prepared["pilot_manifest"]["manifest_hash"],
            )
            self.pause_backup()
            projection = _pilot(self.data)
            self.progress(
                "acquiring",
                planning_projection_passed=projection["passed"],
                planning_violations=projection["violations"],
            )
            self.preserve("pilot-complete")
            batch = 0
            while True:
                batch += 1
                result = _acquire(self.data, 256)
                self.progress("acquiring", batch=batch, last_result=result)
                self.preserve("batch-" + str(batch))
                if result["status"] == "completed":
                    self.resume_backup()
                BudgetLedger(self.data, load_plan()).checkpoint("report")
                if result["status"] == "completed":
                    self.progress("completed")
                    return 0
                if result["status"] != "incomplete" or result.get("dispatched", 0) == 0:
                    raise RuntimeError("no scientific progress; automatic retry forbidden")
        except BaseException as exc:
            self.progress("stopped", reason=str(exc), error_class=type(exc).__name__)
            try:
                self.resume_backup()
                if "source_hash" in self.state:
                    self.preserve("terminal")
            except BaseException as preservation_error:
                self.progress("stopped", preservation_error=str(preservation_error))
            return 2
        finally:
            self.resume_backup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "runtime", "engineering", "review", "authorization"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--mirror", type=Path, action="append", required=True)
    parser.add_argument("--owned-backup-pid", type=int)
    parser.add_argument("--owned-backup-boot")
    parser.add_argument("--owned-backup-startticks")
    args = parser.parse_args(argv)
    ownership = (args.owned_backup_pid, args.owned_backup_boot, args.owned_backup_startticks)
    if any(value is not None for value in ownership) and not all(
        value is not None for value in ownership
    ):
        parser.error("owned backup requires pid, boot and startticks together")
    if len(args.mirror) != 2:
        parser.error("exactly two --mirror arguments are required")
    args.workspace, args.runtime = args.workspace.absolute(), args.runtime.absolute()
    args.mirror = [path.absolute() for path in args.mirror]

    def terminate(signum: int, _frame: Any) -> None:
        raise KeyboardInterrupt(f"signal {signum}")

    previous = signal.signal(signal.SIGTERM, terminate)
    try:
        with _exclusive(args.workspace):
            return _Campaign(args).run()
    except (OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"status": "stopped", "reason": str(exc)}), file=sys.stderr)
        return 2
    finally:
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
