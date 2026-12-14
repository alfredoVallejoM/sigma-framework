"""Scheduling-only backends for canonical Sigma Deep branch tasks."""

from __future__ import annotations

import hmac
import multiprocessing
import os
from abc import ABC, abstractmethod
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass

from sigma.crypto.primitives import hash_bytes
from sigma.instrumentation import (
    OracleInput,
    PrimitiveCount,
    active_capture,
    active_counters,
    capture_oracle_inputs,
    count_primitives,
    extend_oracle_inputs,
)
from sigma.spec.ids import ALGORITHM_OUTPUT_SIZE, AlgorithmId, DomainId

MAX_DEEP_WORKERS = 64


@dataclass(frozen=True)
class DeepBranchTask:
    position: int
    algorithm: AlgorithmId
    frame: bytes
    domain: DomainId = DomainId.HISTORY_DEEP_BRANCH_FRAME

    def __post_init__(self) -> None:
        if isinstance(self.position, bool) or not isinstance(self.position, int):
            raise TypeError("position must be int")
        if not 0 <= self.position <= 0xFFFF:
            raise ValueError("position out of range")
        if not isinstance(self.algorithm, AlgorithmId):
            raise TypeError("algorithm must be AlgorithmId")
        if not isinstance(self.frame, bytes) or not self.frame:
            raise ValueError("frame must be non-empty bytes")
        if not isinstance(self.domain, DomainId):
            raise TypeError("domain must be DomainId")


@dataclass(frozen=True)
class DeepBranchResult:
    position: int
    value: bytes
    primitive_counts: tuple[PrimitiveCount, ...] = ()
    oracle_inputs: tuple[OracleInput, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.position, bool) or not isinstance(self.position, int):
            raise TypeError("position must be int")
        if not 0 <= self.position <= 0xFFFF:
            raise ValueError("position out of range")
        if not isinstance(self.value, bytes) or not self.value:
            raise ValueError("value must be non-empty bytes")


class DeepBranchExecutionError(RuntimeError):
    """A backend failed or returned an invalid component set."""


class DeepBranchBackend(ABC):
    """Schedule canonical tasks without knowing Sigma binding semantics."""

    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        raise NotImplementedError


def _evaluate_task(task: DeepBranchTask) -> DeepBranchResult:
    return DeepBranchResult(
        task.position,
        hash_bytes(task.algorithm, task.domain, task.frame),
    )


def _evaluate_observed_task(payload: tuple[DeepBranchTask, bool, bool]) -> DeepBranchResult:
    task, collect_counts, collect_inputs = payload
    with ExitStack() as stack:
        counters = stack.enter_context(count_primitives()) if collect_counts else None
        captured = stack.enter_context(capture_oracle_inputs()) if collect_inputs else None
        result = _evaluate_task(task)
        return DeepBranchResult(
            result.position,
            result.value,
            counters.counts if counters is not None else (),
            tuple(captured) if captured is not None else (),
        )


def _observed_tasks(
    tasks: tuple[DeepBranchTask, ...],
) -> tuple[tuple[DeepBranchTask, bool, bool], ...]:
    return tuple(
        (task, active_counters() is not None, active_capture() is not None) for task in tasks
    )


class SerialDeepBranchBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return "serial"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        return tuple(_evaluate_task(task) for task in tasks)


def _validate_workers(workers: int) -> int:
    if isinstance(workers, bool) or not isinstance(workers, int):
        raise TypeError("workers must be int")
    selected = workers or min(os.cpu_count() or 1, MAX_DEEP_WORKERS)
    if not 1 <= selected <= MAX_DEEP_WORKERS:
        raise ValueError("workers out of range")
    return selected


@dataclass(frozen=True)
class ThreadDeepBranchBackend(DeepBranchBackend):
    workers: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "workers", _validate_workers(self.workers))

    @property
    def name(self) -> str:
        return "thread"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            return tuple(executor.map(_evaluate_observed_task, _observed_tasks(tasks)))


@dataclass(frozen=True)
class ProcessDeepBranchBackend(DeepBranchBackend):
    workers: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "workers", _validate_workers(self.workers))

    @property
    def name(self) -> str:
        return "process"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        # A caller may already have active threads. Spawn avoids inheriting
        # their locks and gives the same process contract on supported systems.
        with ProcessPoolExecutor(
            max_workers=self.workers, mp_context=multiprocessing.get_context("spawn")
        ) as executor:
            return tuple(executor.map(_evaluate_observed_task, _observed_tasks(tasks)))


def execute_deep_tasks(
    backend: DeepBranchBackend,
    tasks: tuple[DeepBranchTask, ...],
) -> tuple[bytes, ...]:
    if not isinstance(backend, DeepBranchBackend):
        raise TypeError("backend must be DeepBranchBackend")
    if not isinstance(tasks, tuple) or not tasks:
        raise ValueError("tasks must be a non-empty tuple")
    if any(not isinstance(task, DeepBranchTask) for task in tasks):
        raise TypeError("tasks must contain DeepBranchTask values")
    positions = tuple(task.position for task in tasks)
    if positions != tuple(range(len(tasks))):
        raise ValueError("task positions must be canonical")

    try:
        results = backend.execute(tasks)
    except Exception as exc:
        raise DeepBranchExecutionError(f"{backend.name} branch execution failed") from exc
    if not isinstance(results, tuple):
        raise DeepBranchExecutionError("backend results must be a tuple")
    if len(results) != len(tasks):
        raise DeepBranchExecutionError("backend returned incomplete component set")
    if any(not isinstance(result, DeepBranchResult) for result in results):
        raise DeepBranchExecutionError("backend returned invalid result type")
    if len({result.position for result in results}) != len(results):
        raise DeepBranchExecutionError("backend returned duplicate component")

    ordered = sorted(results, key=lambda result: result.position)
    if tuple(result.position for result in ordered) != positions:
        raise DeepBranchExecutionError("backend returned unexpected component")
    if any(
        not isinstance(result.value, bytes) or len(result.value) != ALGORITHM_OUTPUT_SIZE
        for result in ordered
    ):
        raise DeepBranchExecutionError("backend returned invalid component width")
    if type(backend) in (ThreadDeepBranchBackend, ProcessDeepBranchBackend):
        counters = active_counters()
        for result in ordered:
            if counters is not None:
                counters.merge(result.primitive_counts)
            extend_oracle_inputs(list(result.oracle_inputs))
    elif type(backend) is not SerialDeepBranchBackend:
        # A supplied backend is a trust boundary; built-ins already hash these
        # exact tasks and need no second copy of the same primitive work.
        expected = tuple(_evaluate_task(task).value for task in tasks)
        if any(
            not hmac.compare_digest(result.value, canonical)
            for result, canonical in zip(ordered, expected, strict=True)
        ):
            raise DeepBranchExecutionError("backend returned incorrect component")
    return tuple(result.value for result in ordered)


SERIAL_DEEP_BRANCH_BACKEND = SerialDeepBranchBackend()


__all__ = [
    "MAX_DEEP_WORKERS",
    "SERIAL_DEEP_BRANCH_BACKEND",
    "DeepBranchBackend",
    "DeepBranchExecutionError",
    "DeepBranchResult",
    "DeepBranchTask",
    "ProcessDeepBranchBackend",
    "SerialDeepBranchBackend",
    "ThreadDeepBranchBackend",
    "execute_deep_tasks",
]
