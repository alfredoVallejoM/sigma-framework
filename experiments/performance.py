"""Frozen-lot, fresh-process performance blocks; no campaign dispatch on import.

RSS/child CPU helpers are extracted from final_suite/exp10_memory in the
preserved base. Timings use the clean public core; instrumentation is a separate
operation. Controls and forced continuations are research outputs, not suites.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import multiprocessing
import os
import platform
import resource
import signal
import sys
import tempfile
import time
import traceback
from collections import defaultdict
from pathlib import Path
from queue import Empty
from typing import Any

from experiments.construction import continue_prepared, prepare
from experiments.seeds import (
    SeedStream,
    canonical_json,
    frame,
    index_bytes,
    message_bytes,
    message_chunks,
    paper_context,
)
from sigma import Context, Digest, Hasher, Suite, hash_bytes, verify, verify_structure
from sigma.backends.branches import ProcessDeepBranchBackend, ThreadDeepBranchBackend
from sigma.binding import prepare_anchor, prepare_input
from sigma.instrumentation import count_primitives
from sigma.outputs.digest import digest_from_evaluation
from sigma.rounds.control import EvaluationCancelled
from sigma.rounds.evaluate import evaluate
from sigma.sources import BytesSource, SpoolingStreamSource
from sigma.spec.ids import DomainId

SUITES = {"Sigma-Wide": Suite.WIDE, "Sigma-Deep": Suite.DEEP, "Sigma-DeepVector": Suite.DEEP_VECTOR}
STANDARD = ("SHA-512", "SHA3-512", "BLAKE2b-512", "SHAKE256-512")
TIMED_FACTORS = (
    "battery",
    "suite",
    "bytes",
    "backend",
    "operation",
    "control",
    "t",
    "k",
    "mode",
    "chunk_bytes",
)


class NotApplicable(RuntimeError):
    pass


def calibration_key(job: dict[str, Any]) -> str:
    return hashlib.sha256(
        canonical_json({key: job[key] for key in TIMED_FACTORS if key in job})
    ).hexdigest()


def _raw(name: str, data: bytes, length: int = 64) -> bytes:
    if name == "SHA-512":
        return hashlib.sha512(data).digest()
    if name == "SHA3-512":
        return hashlib.sha3_512(data).digest()
    if name == "BLAKE2b-512":
        return hashlib.blake2b(data, digest_size=64).digest()
    if name == "SHAKE256-512":
        return hashlib.shake_256(data).digest(length)
    raise ValueError("unknown standard primitive")


def _backend(name: str):
    if name == "serial":
        return None
    if name not in {"thread-2", "thread-4", "process-2", "process-4"}:
        raise ValueError("unknown backend")
    workers = int(name.split("-")[1])
    available = (
        len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    )
    if workers > available:
        raise NotApplicable("requested workers exceed available CPUs under the predeclared rule")
    return (
        ThreadDeepBranchBackend(workers)
        if name.startswith("thread-")
        else ProcessDeepBranchBackend(workers)
    )


def _context(seed: bytes, suite: str) -> Context:
    return paper_context(SUITES[suite], SeedStream(seed, "context").read(32))


def _iterated(data: bytes, context: Context, iterations: int, metrics: dict[str, Any]) -> bytes:
    if type(iterations) is not int or iterations < 1:
        raise ValueError("fixed positive control iterations required")
    state = b""
    calls = input_bytes = output_bytes = 0
    for index in range(iterations):
        encoded = frame(
            "sigma-paper/iterated-hash", context.to_bytes(), index_bytes(index), data, state
        )
        state = hashlib.sha512(encoded).digest()
        calls += 1
        input_bytes += len(encoded)
        output_bytes += len(state)
    metrics.update(
        control_primitive_calls=calls,
        control_primitive_input_bytes=input_bytes,
        control_primitive_output_bytes=output_bytes,
    )
    return state


def _baseline(baseline: dict[str, Any] | None, context: Context, fingerprint: str) -> Digest:
    if not isinstance(baseline, dict):
        raise ValueError("matching P1 baseline is required; it must not be reacquired")
    if (
        baseline.get("input_sha256") != fingerprint
        or baseline.get("context_hex") != context.to_bytes().hex()
    ):
        raise ValueError("baseline input/context pairing mismatch")
    digest = Digest.from_bytes(bytes.fromhex(baseline["wire_hex"]))
    if digest.context != context:
        raise ValueError("baseline evidence context mismatch")
    return digest


def _operation(
    job: dict[str, Any],
    seed: bytes,
    scratch: Path,
    calibration: dict[str, Any],
    baseline: dict[str, Any] | None,
):
    battery, suite, size = job["battery"], job["suite"], job["bytes"]
    if battery not in {f"P{i}" for i in range(1, 9)} or type(size) is not int or size < 1:
        raise ValueError("invalid performance cell")
    if suite not in {*SUITES, *STANDARD}:
        raise ValueError("unknown construction")
    context = _context(seed, suite) if suite in SUITES else None
    backend = _backend(job.get("backend", "serial"))
    if suite in STANDARD and backend is not None:
        raise ValueError("standard controls do not accept Sigma backends")
    fingerprint = hashlib.sha256()
    path = scratch / "input.bin"
    metrics: dict[str, Any] = {
        "input_bytes": size,
        "source_read_bytes": None,
        "spool_highwater_bytes": None,
        "rolled_to_disk": None,
    }
    if battery in {"P5", "P6"}:
        with path.open("xb") as writer:
            for block in message_chunks(seed, size):
                writer.write(block)
                fingerprint.update(block)
        data = None
    else:
        data = message_bytes(seed, size)
        fingerprint.update(data)
    metrics["input_sha256"] = fingerprint.hexdigest()
    metrics["context_hex"] = context.to_bytes().hex() if context is not None else None
    if battery in {"P2", "P3", "P4", "P6", "P7", "P8"} and context is None:
        raise ValueError("cell requires a Sigma construction")
    if battery == "P5":
        if context is None and suite != "SHA-512":
            raise ValueError("P5 standard control is SHA-512 only")
        metrics["cache_state"] = "hot after untimed warmups; no cold-cache claim"
        metrics["file_path_mode"] = "read-once spooling with 1MiB RAM ceiling"

        def function():
            if context is not None:
                with (
                    path.open("rb") as reader,
                    SpoolingStreamSource(
                        reader, max_memory_bytes=1 << 20, max_spool_bytes=size, temp_dir=scratch
                    ) as source,
                ):
                    metrics.update(
                        source_read_bytes=source.byte_length,
                        spool_highwater_bytes=source.byte_length,
                        rolled_to_disk=source.rolled_to_disk,
                        spool_ram_ceiling_bytes=1 << 20,
                    )
                    return digest_from_evaluation(
                        evaluate(context, source, retain_trace=False)
                    ).to_bytes()
            engine = hashlib.sha512()
            total = 0
            with path.open("rb") as reader:
                for block in iter(lambda: reader.read(1 << 20), b""):
                    engine.update(block)
                    total += len(block)
            metrics["source_read_bytes"] = total
            return engine.digest()
    elif battery == "P6":
        chunk = job["chunk_bytes"]
        if type(chunk) is not int or chunk not in {4096, 1 << 20}:
            raise ValueError("invalid streaming chunk size")

        def function():
            assert context is not None
            total, highwater, rolled = 0, 0, False
            with Hasher(
                context, max_memory_bytes=1 << 20, max_spool_bytes=max(size, 1 << 20)
            ) as hasher:
                with path.open("rb") as reader:
                    for block in iter(lambda: reader.read(chunk), b""):
                        hasher.update(block)
                        total += len(block)
                        highwater = max(highwater, hasher.offset)
                        rolled |= hasher.rolled_to_disk
                wire = hasher.finalize().to_bytes()
            metrics.update(
                source_read_bytes=total,
                spool_highwater_bytes=highwater,
                rolled_to_disk=rolled,
                spool_ram_ceiling_bytes=1 << 20,
            )
            return wire
    elif battery in {"P2", "P3", "P7"}:
        assert context is not None and data is not None
        digest = _baseline(baseline, context, fingerprint.hexdigest())
        metrics.update(
            baseline_output_sha256=hashlib.sha256(digest.to_bytes()).hexdigest(),
            t=digest.window.parameters.target_round,
            k=digest.window.parameters.state_count,
        )
        if battery == "P2":
            length = sum(map(len, digest.window.states))
            matched = frame("sigma-paper/matched-raw-window", context.to_bytes(), data)

            def function():
                output = _raw("SHAKE256-512", matched, length)
                metrics.update(
                    control_primitive_calls=1,
                    control_primitive_input_bytes=len(matched),
                    control_primitive_output_bytes=len(output),
                )
                return output

            metrics.update(matched_raw_window_bytes=length, control_input_bytes=len(matched))
        elif battery == "P7":
            if job["operation"] == "structure":
                wire = digest.to_bytes()

                def function():
                    return verify_structure(wire).structure_valid

                metrics["verification_guarantee"] = (
                    "canonical syntax only; no message authentication"
                )
            elif job["operation"] == "full":

                def function():
                    return verify(data, digest, expected_context=context)

                metrics["verification_guarantee"] = (
                    "full recomputation with explicit expected context"
                )
            else:
                raise ValueError("unknown verification operation")
        elif job["control"] == "AnchorOnly":

            def function():
                return prepare_anchor(context, BytesSource(data))[0].to_bytes()
        elif job["control"] == "PersistentOnly":

            def function():
                return prepare_input(context, BytesSource(data)).binding.to_bytes()
        elif job["control"] in {"IteratedHash-Calls", "IteratedHash-Time"}:
            iterations = calibration.get("control_iterations")
            if job["control"] == "IteratedHash-Calls":
                counts = baseline.get("primitive_counts") if baseline is not None else None
                if not isinstance(counts, list) or not counts:
                    raise ValueError("actual matched P1 instrumentation counts required")
                iterations = sum(item["calls"] for item in counts)
            if type(iterations) is not int or iterations < 1:
                raise ValueError("missing frozen workload rule for iterated-hash control")

            def function():
                return _iterated(data, context, iterations, metrics)

            metrics["control_iterations"] = iterations
        else:
            raise ValueError("unknown cost control")
    elif battery == "P4":
        assert context is not None and data is not None
        forced = (job["t"], job["k"])

        def function():
            result = continue_prepared(
                prepare(context, BytesSource(data)),
                BytesSource(data),
                forced=forced,
                mode=job.get("mode", "HistoryAdaptive"),
            )
            if result["wire"] is not None or result["canonical"]:
                raise AssertionError(
                    "research-forced parameters must not produce an official digest"
                )
            return b"".join(result["window"])

        metrics.update(forced_t=forced[0], forced_k=forced[1], research_output=True)
    else:
        assert data is not None
        if battery == "P8":
            if suite not in {"Sigma-Deep", "Sigma-DeepVector"}:
                raise ValueError("P8 is defined only for the two Deep suites")
            assert context is not None
            expected = _baseline(baseline, context, fingerprint.hexdigest()).to_bytes()
            metrics["baseline_output_sha256"] = hashlib.sha256(expected).hexdigest()
            metrics["executor_lifecycle"] = (
                "per hash: serial uses no executor; thread/process create one lazy executor "
                "and close it before return"
            )
        function = (
            (lambda: _raw(suite, data))
            if context is None
            else (lambda: hash_bytes(data, context, backend=backend).to_bytes())
        )
    if baseline is not None:
        metrics["baseline_wall_time_ns"] = baseline.get("wall_time_ns")
    return function, metrics


class _PhaseProfile:
    """Exclusive observed Python/native wall intervals, only in untimed passes.

    Observer overhead is included; these are instrumented diagnostic phase times,
    never replacements for ordinary uninstrumented benchmark observations.
    """

    def __init__(self):
        self.stack: list[tuple[Any, str]] = []
        self.times: dict[str, int] = defaultdict(int)
        self.last = 0

    def _callback(self, callframe, event, arg):
        if event not in {"call", "return"}:
            return
        now = time.perf_counter_ns()
        self.times[self.stack[-1][1] if self.stack else "other"] += now - self.last
        self.last = now
        if event == "return":
            if self.stack and self.stack[-1][0] is callframe:
                self.stack.pop()
            return
        category = self.stack[-1][1] if self.stack else "other"
        name = callframe.f_code.co_name
        value = callframe.f_locals.get(
            "domain", getattr(callframe.f_locals.get("self"), "domain", None)
        )
        if value is DomainId.ANCHOR_BRANCH:
            category = "anchor"
        elif value in {DomainId.JOINT_SIGNATURE, DomainId.LENGTH_SIGNATURE}:
            category = "joint-and-length"
        elif name == "derive_trajectory_parameters":
            category = "parameters"
        elif name == "_initial_state":
            category = "init"
        elif name in {"history_seed", "history_step"}:
            category = "history"
        elif name in {
            "derive_layout",
            "derive_history_layout",
            "iter_placed_binding",
            "iter_placed_round_binding",
        }:
            category = "layout"
        elif value is DomainId.HISTORY_DEEP_FOLD:
            category = "fold"
        elif value is DomainId.HISTORY_DEEP_BRANCH_FRAME:
            category = "branches"
        elif value in {DomainId.HISTORY_ROUND_FRAME, DomainId.HISTORY_VECTOR_ROUND_FRAME}:
            category = "rounds"
        elif name == "to_bytes" and type(callframe.f_locals.get("self")).__name__ == "Digest":
            category = "serialization"
        self.stack.append((callframe, category))

    def __enter__(self):
        if sys.getprofile() is not None:
            raise RuntimeError("another profiler is active")
        self.last = time.perf_counter_ns()
        sys.setprofile(self._callback)
        return self

    def __exit__(self, *args):
        sys.setprofile(None)
        now = time.perf_counter_ns()
        self.times[self.stack[-1][1] if self.stack else "other"] += now - self.last


def _cpu_ns() -> int:
    own = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return int(
        (own.ru_utime + own.ru_stime + children.ru_utime + children.ru_stime) * 1_000_000_000
    )


def _io_counters() -> dict[str, int] | None:
    try:
        return {
            key: int(value)
            for key, value in (
                line.split(":", 1) for line in Path("/proc/self/io").read_text().splitlines()
            )
        }
    except (OSError, ValueError):
        return None


def _primitive_phase(domain: DomainId) -> str:
    if domain is DomainId.ANCHOR_BRANCH:
        return "anchor"
    if domain in {DomainId.JOINT_SIGNATURE, DomainId.LENGTH_SIGNATURE}:
        return "joint-and-length"
    if domain is DomainId.PARAMETER_DERIVATION:
        return "parameters"
    if domain is DomainId.INIT_FRAME:
        return "init"
    if domain in {DomainId.HISTORY_SEED, DomainId.HISTORY_STEP}:
        return "history"
    if domain in {DomainId.LAYOUT_INIT, DomainId.HISTORY_LAYOUT_ROUND}:
        return "layout"
    if domain is DomainId.HISTORY_DEEP_BRANCH_FRAME:
        return "branches"
    if domain is DomainId.HISTORY_DEEP_FOLD:
        return "fold"
    return "rounds"


def execute_local(
    job: dict[str, Any],
    seed: bytes,
    cell_calibration: dict[str, Any],
    *,
    scratch: Path,
    baseline: dict[str, Any] | None = None,
    instrumentation: bool = False,
) -> dict[str, Any]:
    """One worker body; the runner uses run_block for actual timing isolation."""
    function, metrics = _operation(job, seed, scratch, cell_calibration, baseline)
    if instrumentation:
        if job["battery"] != "P1" or job["suite"] not in SUITES:
            raise ValueError("only the predeclared P1 Sigma pass is instrumented")
        with count_primitives() as counters, _PhaseProfile() as phases:
            output = function()
        metrics.update(
            primitive_counts=[
                {
                    "algorithm": item.algorithm.name,
                    "domain": item.domain.name,
                    "phase": _primitive_phase(item.domain),
                    "calls": item.calls,
                    "input_bytes": item.input_bytes,
                    "output_bytes": item.output_bytes,
                }
                for item in counters.counts
            ],
            phase_exclusive_instrumented_wall_ns=dict(phases.times),
            instrumentation_outside_timing=True,
            phase_timing_scope="exclusive instrumented wall intervals including observer overhead",
        )
    else:
        iterations = cell_calibration["lot_iterations"]
        if type(iterations) is not int or not 1 <= iterations <= 8192:
            raise ValueError("invalid frozen lot iterations")
        if job["battery"] in {"P5", "P6"} and iterations != 1:
            raise ValueError("file/memory streaming blocks use one operation")
        for _ in range(2):
            function()
        io_before = _io_counters()
        child = resource.getrusage(resource.RUSAGE_CHILDREN)
        child_before = int((child.ru_utime + child.ru_stime) * 1_000_000_000)
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        for _ in range(iterations):
            output = function()
        wall_ns, self_ns = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
        child = resource.getrusage(resource.RUSAGE_CHILDREN)
        child_ns = int((child.ru_utime + child.ru_stime) * 1_000_000_000) - child_before
        metrics.update(
            lot_iterations=iterations,
            warmups=2,
            lot_wall_ns=wall_ns,
            wall_time_ns=wall_ns / iterations,
            lot_cpu_ns=self_ns + child_ns,
            self_cpu_ns=self_ns,
            child_cpu_ns=child_ns,
            throughput_mib_s=job["bytes"] * iterations * 1_000_000_000 / wall_ns / (1 << 20),
            instrumentation_outside_timing=True,
        )
        io_after = _io_counters()
        metrics["process_io_lot_delta"] = (
            {key: io_after[key] - io_before[key] for key in io_before}
            if io_before is not None and io_after is not None
            else None
        )
        metrics["process_io_scope"] = (
            "actual process counters; includes /proc counter read overhead; not source-only bytes"
        )
        baseline_wall = metrics.get("baseline_wall_time_ns")
        if isinstance(baseline_wall, (int, float)) and baseline_wall > 0:
            metrics["control_over_sigma_wall_ratio"] = metrics["wall_time_ns"] / baseline_wall
    if isinstance(output, bool):
        if output is not True:
            raise AssertionError("valid baseline failed verification")
        metrics["verified"] = True
    else:
        metrics.update(output_sha256=hashlib.sha256(output).hexdigest(), output_bytes=len(output))
        if job["battery"] == "P8" and metrics["output_sha256"] != metrics["baseline_output_sha256"]:
            raise AssertionError("backend output differs from paired P1 evidence")
        if job["suite"] in SUITES and job["battery"] in {"P1", "P5", "P6", "P8"}:
            digest = Digest.from_bytes(output)
            metrics.update(
                wire_hex=output.hex(),
                t=digest.window.parameters.target_round,
                k=digest.window.parameters.state_count,
                raw_window_bytes=sum(map(len, digest.window.states)),
            )
    usage = resource.getrusage(resource.RUSAGE_SELF)
    metrics.update(
        rss_peak_bytes=int(
            usage.ru_maxrss if platform.system() == "Darwin" else usage.ru_maxrss * 1024
        ),
        rss_scope="fresh worker process; input preparation included",
        worker_total_cpu_ns=_cpu_ns(),
    )
    return {"status": "completed", "metrics": metrics}


def _proc_tree(pid: int) -> tuple[int | None, int | None]:
    pids, seen, rss, ticks = [pid], set(), [], []
    for current in pids:
        if current in seen:
            continue
        seen.add(current)
        try:
            for line in Path(f"/proc/{current}/status").read_text().splitlines():
                if line.startswith("VmRSS:"):
                    rss.append(int(line.split()[1]) * 1024)
            raw = Path(f"/proc/{current}/stat").read_text()
            fields = raw[raw.rfind(")") + 2 :].split()
            ticks.append(sum(int(fields[position]) for position in (11, 12, 13, 14)))
            pids.extend(
                map(int, Path(f"/proc/{current}/task/{current}/children").read_text().split())
            )
        except (OSError, ValueError):
            pass
    return (
        sum(rss) if rss else None,
        int(sum(ticks) * 1_000_000_000 / os.sysconf("SC_CLK_TCK")) if ticks else None,
    )


def _scratch_sample(directory: Path, worker_pid: int) -> int:
    # SpooledTemporaryFile may unlink its disk file; directory walks miss it.
    files: dict[tuple[int, int], int] = {}
    candidates = list(directory.rglob("*"))
    with contextlib.suppress(OSError):
        for descriptor in Path(f"/proc/{worker_pid}/fd").iterdir():
            with contextlib.suppress(OSError):
                if os.readlink(descriptor).startswith(str(directory) + os.sep):
                    candidates.append(descriptor)
    for candidate in candidates:
        with contextlib.suppress(OSError):
            if candidate.is_file():
                stat = candidate.stat()
                files[(stat.st_dev, stat.st_ino)] = stat.st_size
    return sum(files.values())


def _worker_entry(
    queue, job, seed, calibration, scratch, baseline, instrumentation, managed_process_group
):
    try:
        if os.name == "posix":
            if not managed_process_group:
                os.setsid()

            def cancel(signum, current_frame):
                raise EvaluationCancelled("performance worker received termination")

            signal.signal(signal.SIGTERM, cancel)
        os.environ["TMPDIR"] = str(scratch)
        tempfile.tempdir = None
        result = execute_local(
            job,
            seed,
            calibration,
            scratch=scratch,
            baseline=baseline,
            instrumentation=instrumentation,
        )
    except NotApplicable as exc:
        result = {"status": "not-applicable", "reason": str(exc), "metrics": {}}
    except BaseException as exc:
        result = {
            "status": "error",
            "reason": str(exc),
            "error_class": type(exc).__name__,
            "traceback": traceback.format_exc(),
            "metrics": {},
        }
    result["metrics"]["worker_total_cpu_ns"] = _cpu_ns()
    result["metrics"].update(
        worker_pid=os.getpid(),
        worker_pgid=os.getpgrp() if os.name == "posix" else None,
        managed_process_group=managed_process_group,
    )
    queue.put(result)


def _stop(process, *, managed_process_group: bool):
    if process.is_alive():
        try:
            if os.name == "posix" and not managed_process_group:
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
        except ProcessLookupError:
            process.terminate()
    process.join(1)
    if process.is_alive():
        try:
            if os.name == "posix" and not managed_process_group:
                os.killpg(process.pid, signal.SIGKILL)
            else:
                process.kill()
        except ProcessLookupError:
            process.kill()
        process.join()


def run_block(
    job: dict[str, Any],
    seed: bytes,
    calibration: dict[str, Any],
    *,
    scratch: Path,
    baseline: dict[str, Any] | None = None,
    timeout_seconds: float,
    cpu_limit_ns: int,
    instrumentation: bool = False,
    managed_process_group: bool = False,
) -> dict[str, Any]:
    """Run one bounded fresh worker; no acquisition queue or implicit retry."""
    if (
        not isinstance(seed, bytes)
        or len(seed) != 32
        or type(cpu_limit_ns) is not int
        or cpu_limit_ns <= 0
        or isinstance(timeout_seconds, bool)
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
        or type(managed_process_group) is not bool
    ):
        raise ValueError("explicit positive resource limits and a 256-bit seed required")
    frozen = json.loads(canonical_json(calibration))
    if frozen.get("frozen") is not True:
        raise ValueError("calibration must be frozen before timing")
    cell = frozen["cells"][calibration_key(job)]
    scratch.mkdir(parents=True, exist_ok=True)
    context = multiprocessing.get_context("spawn")
    queue = context.Queue()
    started, driver_cpu = time.perf_counter_ns(), time.process_time_ns()
    reaped_before = resource.getrusage(resource.RUSAGE_CHILDREN)
    reaped_cpu_before = int((reaped_before.ru_utime + reaped_before.ru_stime) * 1_000_000_000)
    peak, samples, consumed, scratch_peak = 0, 0, 0, 0
    result: dict[str, Any] | None = None
    try:
        with tempfile.TemporaryDirectory(prefix="paper-performance-", dir=scratch) as name:
            directory = Path(name)
            process = context.Process(
                target=_worker_entry,
                args=(
                    queue,
                    job,
                    seed,
                    cell,
                    directory,
                    baseline,
                    instrumentation,
                    managed_process_group,
                ),
            )
            process.start()
            assert process.pid is not None
            worker_pid = process.pid
            try:
                while True:
                    rss, cpu = _proc_tree(worker_pid)
                    if rss is not None:
                        peak = max(peak, rss)
                        samples += 1
                    if cpu is not None:
                        consumed = max(consumed, cpu)
                    with contextlib.suppress(OSError):
                        scratch_peak = max(
                            scratch_peak,
                            _scratch_sample(directory, worker_pid),
                        )
                    if (
                        time.perf_counter_ns() - started > timeout_seconds * 1_000_000_000
                        or consumed + time.process_time_ns() - driver_cpu >= cpu_limit_ns
                    ):
                        result = {
                            "status": "timeout",
                            "reason": "frozen wall/CPU limit",
                            "metrics": {},
                        }
                        break
                    try:
                        result = queue.get(timeout=0.01)
                        break
                    except Empty:
                        if not process.is_alive():
                            try:
                                result = queue.get(timeout=0.1)
                            except Empty:
                                result = {
                                    "status": "error",
                                    "reason": f"worker exited {process.exitcode} without terminal record",
                                    "metrics": {},
                                }
                            break
            except KeyboardInterrupt:
                result = {"status": "error", "reason": "operator cancellation", "metrics": {}}
            finally:
                if result is not None and result["status"] in {
                    "completed",
                    "not-applicable",
                    "error",
                }:
                    process.join(1)
                _stop(process, managed_process_group=managed_process_group)
        metrics = result["metrics"]
        driver_elapsed = time.process_time_ns() - driver_cpu
        reaped_after = resource.getrusage(resource.RUSAGE_CHILDREN)
        reaped_cpu_ns = (
            int((reaped_after.ru_utime + reaped_after.ru_stime) * 1_000_000_000) - reaped_cpu_before
        )
        cpu_consumed = (
            max(consumed, reaped_cpu_ns, metrics.get("worker_total_cpu_ns", 0)) + driver_elapsed
        )
        elapsed = time.perf_counter_ns() - started
        metrics.update(
            rss_aggregate_sample_peak_bytes=peak if samples else None,
            rss_aggregate_samples=samples,
            aggregate_rss_method="sampled worker and recursive descendants; not an exact peak",
            scratch_sample_peak_bytes=scratch_peak,
            scratch_sampling_scope="directory files plus Linux worker descriptors, including unlinked spools; sampled logical sizes",
            sampled_cpu_ns=consumed,
            driver_cpu_ns=driver_elapsed,
            reaped_worker_cpu_ns=reaped_cpu_ns,
            block_total_cpu_ns=cpu_consumed,
            block_wall_ns=elapsed,
        )
        if result["status"] == "completed" and (
            cpu_consumed > cpu_limit_ns or elapsed > timeout_seconds * 1_000_000_000
        ):
            result.update(
                status="timeout", reason="frozen wall/CPU limit", observed_worker_status="completed"
            )
        return result
    finally:
        queue.close()
        queue.join_thread()


def calibrate_lot(
    job: dict[str, Any], observed_single_operation_ns: int, *, control_iterations: int | None = None
) -> dict[str, Any]:
    """Deterministic pilot rule; observations/calibration sources are retained by runner."""
    if type(observed_single_operation_ns) is not int or observed_single_operation_ns <= 0:
        raise ValueError("positive measured pilot duration required")
    iterations = (
        1
        if job["battery"] in {"P5", "P6"}
        else min(8192, max(1, math.ceil(100_000_000 / observed_single_operation_ns)))
    )
    result = {
        "lot_iterations": iterations,
        "target_lot_ns": 100_000_000,
        "pilot_single_operation_ns": observed_single_operation_ns,
        "warmups": 2,
    }
    if control_iterations is not None:
        if type(control_iterations) is not int or control_iterations < 1:
            raise ValueError("invalid fixed control workload")
        result["control_iterations"] = control_iterations
    return result


def calibrate_time_control(sigma_ns: int, one_iteration_ns: int) -> int:
    """Freeze a linear pilot workload rule; retain actual measured time ratios later."""
    if any(type(value) is not int or value <= 0 for value in (sigma_ns, one_iteration_ns)):
        raise ValueError("positive pilot timings required")
    return max(1, math.ceil(sigma_ns / one_iteration_ns))
