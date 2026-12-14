"""Opt-in primitive-input capture for conformance audits, inactive by default."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator

from sigma.spec.ids import AlgorithmId, DomainId


@dataclass(frozen=True)
class OracleInput:
    algorithm: AlgorithmId
    data: bytes


_CAPTURE: ContextVar[list[OracleInput] | None] = ContextVar("sigma_oracle_capture", default=None)


@dataclass(frozen=True)
class PrimitiveCount:
    algorithm: AlgorithmId
    domain: DomainId
    calls: int
    input_bytes: int
    output_bytes: int


class PrimitiveCounters:
    """Measured primitive invocations and bytes, without keeping any message."""

    def __init__(self) -> None:
        self._counts: dict[tuple[AlgorithmId, DomainId], PrimitiveCount] = {}

    @property
    def counts(self) -> tuple[PrimitiveCount, ...]:
        return tuple(self._counts[key] for key in sorted(self._counts))

    def merge(self, counts: tuple[PrimitiveCount, ...]) -> None:
        for item in counts:
            key = (item.algorithm, item.domain)
            previous = self._counts.get(key, PrimitiveCount(*key, 0, 0, 0))
            self._counts[key] = PrimitiveCount(
                *key,
                previous.calls + item.calls,
                previous.input_bytes + item.input_bytes,
                previous.output_bytes + item.output_bytes,
            )


_COUNTERS: ContextVar[PrimitiveCounters | None] = ContextVar("sigma_primitive_counts", default=None)


def active_counters() -> PrimitiveCounters | None:
    return _COUNTERS.get()


def record_primitive_call(
    algorithm: AlgorithmId, domain: DomainId, input_bytes: int, output_bytes: int
) -> None:
    target = active_counters()
    if target is not None:
        target.merge((PrimitiveCount(algorithm, domain, 1, input_bytes, output_bytes),))


@contextmanager
def count_primitives() -> Iterator[PrimitiveCounters]:
    counters = PrimitiveCounters()
    token = _COUNTERS.set(counters)
    try:
        yield counters
    finally:
        _COUNTERS.reset(token)


def active_capture() -> list[OracleInput] | None:
    return _CAPTURE.get()


def record_oracle_input(algorithm: AlgorithmId, data: bytes) -> None:
    target = _CAPTURE.get()
    if target is not None:
        target.append(OracleInput(algorithm, data))


def extend_oracle_inputs(records: list[OracleInput]) -> None:
    """Merge worker records into the active coordinator capture."""

    target = _CAPTURE.get()
    if target is not None:
        target.extend(records)


@contextmanager
def capture_oracle_inputs() -> Iterator[list[OracleInput]]:
    records: list[OracleInput] = []
    token = _CAPTURE.set(records)
    try:
        yield records
    finally:
        _CAPTURE.reset(token)
