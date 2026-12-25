"""Opt-in native primitive observations, isolated by Python calling context."""

from __future__ import annotations

import ctypes
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Iterator

from sigma import _invocation as invocation
from sigma.spec.ids import AlgorithmId, DomainId


@dataclass(frozen=True)
class OracleInput:
    algorithm: AlgorithmId
    data: bytes


@dataclass(frozen=True)
class PrimitiveCount:
    algorithm: AlgorithmId
    domain: DomainId
    calls: int
    input_bytes: int
    output_bytes: int


def _counts(rows):
    return tuple(PrimitiveCount(AlgorithmId(algorithm), DomainId(domain), calls,
        input_bytes, output_bytes) for algorithm, domain, calls, input_bytes, output_bytes in rows)


def _merge(target, counts):
    for item in counts:
        key = item.algorithm, item.domain
        previous = target.get(key, PrimitiveCount(*key, 0, 0, 0))
        target[key] = PrimitiveCount(*key, previous.calls + item.calls,
            previous.input_bytes + item.input_bytes, previous.output_bytes + item.output_bytes)


class PrimitiveCounters:
    """Compatibility counts and actual provider work, without message storage."""

    def __init__(self) -> None:
        self._counts = {}
        self._physical = {}
        self._owner = None

    @property
    def counts(self) -> tuple[PrimitiveCount, ...]:
        result = dict(self._counts)
        if self._owner is not None:
            _merge(result, _counts(invocation.snapshot(self._owner)[0]))
        return tuple(result[key] for key in sorted(result))

    @property
    def physical_counts(self) -> tuple[PrimitiveCount, ...]:
        result = dict(self._physical)
        if self._owner is not None:
            _merge(result, _counts(invocation.snapshot(self._owner)[1]))
        return tuple(result[key] for key in sorted(result))

    def merge(self, counts: tuple[PrimitiveCount, ...]) -> None:
        _merge(self._counts, counts)

    def _merge_physical(self, counts: tuple[PrimitiveCount, ...]) -> None:
        _merge(self._physical, counts)


_COUNTERS = ContextVar('sigma_primitive_counts', default=None)
_CAPTURE = ContextVar('sigma_oracle_capture', default=None)


def active_counters() -> PrimitiveCounters | None:
    return _COUNTERS.get()


def record_primitive_call(algorithm: AlgorithmId, domain: DomainId,
        input_bytes: int, output_bytes: int) -> None:
    target = active_counters()
    if target is not None:
        target.merge((PrimitiveCount(algorithm, domain, 1, input_bytes, output_bytes),))


@contextmanager
def count_primitives() -> Iterator[PrimitiveCounters]:
    counters = PrimitiveCounters()
    counters._owner = invocation.observer(2)
    token = _COUNTERS.set(counters)
    try:
        with invocation.observation(invocation._COUNTER_OWNER, counters._owner):
            yield counters
    finally:
        _COUNTERS.reset(token)


_LIST_METHODS = frozenset(('append', 'clear', 'copy', 'count', 'extend', 'index',
    'insert', 'pop', 'remove', 'reverse', 'sort'))


class _CaptureRecords(list):
    """A list whose explicit reads copy only snapshots the caller requests."""

    def __init__(self, owner):
        super().__init__()
        self._owner, self._seen, self._dirty = owner, 0, False

    def _refresh(self):
        if self._dirty:
            captured = invocation.snapshot(self._owner)[2]
            if len(captured) < self._seen:
                raise RuntimeError('native capture snapshot lost existing records')
            list.extend(self, (OracleInput(AlgorithmId(algorithm), data)
                for algorithm, data in captured[self._seen:]))
            self._seen, self._dirty = len(captured), False

    def __getattribute__(self, name):
        if name in _LIST_METHODS:
            object.__getattribute__(self, '_refresh')()
        return super().__getattribute__(name)

    def __iter__(self):
        self._refresh()
        return list.__iter__(self)

    def __len__(self):
        self._refresh()
        return list.__len__(self)

    def __getitem__(self, key):
        self._refresh()
        return list.__getitem__(self, key)

    def __setitem__(self, key, value):
        self._refresh()
        return list.__setitem__(self, key, value)

    def __delitem__(self, key):
        self._refresh()
        return list.__delitem__(self, key)

    def __repr__(self):
        self._refresh()
        return list.__repr__(self)

    def __contains__(self, value):
        self._refresh()
        return list.__contains__(self, value)

    def __eq__(self, value):
        self._refresh()
        if isinstance(value, _CaptureRecords):
            value._refresh()
        return list.__eq__(self, value)

    def __ne__(self, value):
        return not self == value

    def __lt__(self, value):
        self._refresh()
        if isinstance(value, _CaptureRecords): value._refresh()
        return list.__lt__(self, value)

    def __le__(self, value):
        self._refresh()
        if isinstance(value, _CaptureRecords): value._refresh()
        return list.__le__(self, value)

    def __gt__(self, value):
        self._refresh()
        if isinstance(value, _CaptureRecords): value._refresh()
        return list.__gt__(self, value)

    def __ge__(self, value):
        self._refresh()
        if isinstance(value, _CaptureRecords): value._refresh()
        return list.__ge__(self, value)

    def __add__(self, value):
        self._refresh()
        if isinstance(value, _CaptureRecords): value._refresh()
        return list.__add__(self, value)

    def __radd__(self, value):
        self._refresh()
        return value + list.copy(self) if isinstance(value, list) else NotImplemented

    def __mul__(self, value):
        self._refresh()
        return list.__mul__(self, value)

    __rmul__ = __mul__

    def __iadd__(self, value):
        self._refresh()
        return list.__iadd__(self, value)

    def __imul__(self, value):
        self._refresh()
        return list.__imul__(self, value)

    def __reversed__(self):
        self._refresh()
        return list.__reversed__(self)

    def __reduce_ex__(self, protocol):
        self._refresh()
        return list, (list.copy(self),)


def active_capture() -> list[OracleInput] | None:
    return _CAPTURE.get()


def record_oracle_input(algorithm: AlgorithmId, data: bytes) -> None:
    target = active_capture()
    if target is not None:
        target.append(OracleInput(algorithm, data))


def extend_oracle_inputs(records: list[OracleInput]) -> None:
    target = active_capture()
    if target is not None:
        target.extend(records)


@contextmanager
def capture_oracle_inputs() -> Iterator[list[OracleInput]]:
    owner = invocation.observer(4, (1 << (8 * ctypes.sizeof(ctypes.c_size_t))) - 1)
    records = _CaptureRecords(owner)
    token = _CAPTURE.set(records)
    native = invocation._CAPTURE_RECORDS.set(records)
    try:
        with invocation.observation(invocation._CAPTURE_OWNER, owner):
            yield records
    finally:
        try:
            records._refresh()
        finally:
            invocation._CAPTURE_RECORDS.reset(native)
            _CAPTURE.reset(token)
