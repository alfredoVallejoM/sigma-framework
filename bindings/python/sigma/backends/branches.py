"""Scheduling facades; Rust evaluates and checks every native component."""

from __future__ import annotations

import ctypes as C
import os
import multiprocessing
from abc import ABC, abstractmethod
from collections.abc import Iterator
from concurrent.futures import Executor, ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import get_ident

from sigma import _native as n
from sigma.spec.ids import AlgorithmId, DomainId
from sigma.crypto.primitives import hash_bytes
from sigma.instrumentation import (OracleInput, PrimitiveCount, active_capture, active_counters,
    capture_oracle_inputs, count_primitives, extend_oracle_inputs)

MAX_DEEP_WORKERS = 64
_DEFAULT_THREAD_POOL_EXECUTOR = ThreadPoolExecutor
_DEFAULT_PROCESS_POOL_EXECUTOR = ProcessPoolExecutor


@dataclass(frozen=True)
class DeepBranchTask:
    position: int
    algorithm: AlgorithmId
    frame: bytes
    domain: DomainId = DomainId.HISTORY_DEEP_BRANCH_FRAME

    def __post_init__(self) -> None:
        if isinstance(self.position, bool) or not isinstance(self.position, int):
            raise TypeError('position must be int')
        if not 0 <= self.position <= 0xffff:
            raise ValueError('position out of range')
        if not isinstance(self.algorithm, AlgorithmId):
            raise TypeError('algorithm must be AlgorithmId')
        if not isinstance(self.frame, bytes) or not self.frame:
            raise ValueError('frame must be non-empty bytes')
        if not isinstance(self.domain, DomainId):
            raise TypeError('domain must be DomainId')


@dataclass(frozen=True)
class DeepBranchResult:
    position: int
    value: bytes
    primitive_counts: tuple[PrimitiveCount, ...] = ()
    oracle_inputs: tuple[OracleInput, ...] = ()

    def __post_init__(self) -> None:
        if isinstance(self.position, bool) or not isinstance(self.position, int):
            raise TypeError('position must be int')
        if not 0 <= self.position <= 0xffff:
            raise ValueError('position out of range')
        if not isinstance(self.value, bytes) or not self.value:
            raise ValueError('value must be non-empty bytes')


class DeepBranchExecutionError(RuntimeError):
    """A backend failed or returned an invalid component set."""


class DeepBranchBackend(ABC):
    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        raise NotImplementedError


def _evaluate_task(task: DeepBranchTask) -> DeepBranchResult:
    return DeepBranchResult(task.position, hash_bytes(task.algorithm, task.domain, task.frame))


def _evaluate_observed_task(payload: tuple[DeepBranchTask, bool, bool]) -> DeepBranchResult:
    task, collect_counts, collect_inputs = payload
    with ExitStack() as stack:
        counters = stack.enter_context(count_primitives()) if collect_counts else None
        captured = stack.enter_context(capture_oracle_inputs()) if collect_inputs else None
        result = _evaluate_task(task)
        result = DeepBranchResult(result.position, result.value,
            counters.counts if counters is not None else (),
            tuple(captured) if captured is not None else ())
        object.__setattr__(result, '_physical_counts',
            counters.physical_counts if counters is not None else ())
        return result


def _observed_tasks(
    tasks: tuple[DeepBranchTask, ...],
) -> tuple[tuple[DeepBranchTask, bool, bool], ...]:
    return tuple((task, active_counters() is not None, active_capture() is not None)
        for task in tasks)


class SerialDeepBranchBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return 'serial'

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        return tuple(_evaluate_task(task) for task in tasks)


def _validate_workers(workers: int) -> int:
    if isinstance(workers, bool) or not isinstance(workers, int):
        raise TypeError('workers must be int')
    selected = workers or min(os.cpu_count() or 1, MAX_DEEP_WORKERS)
    if not 1 <= selected <= MAX_DEEP_WORKERS:
        raise ValueError('workers out of range')
    return selected


@dataclass(frozen=True)
class ThreadDeepBranchBackend(DeepBranchBackend):
    workers: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, 'workers', _validate_workers(self.workers))

    @property
    def name(self) -> str:
        return 'thread'

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        return _execute_parallel(self, tasks)


@dataclass(frozen=True)
class ProcessDeepBranchBackend(DeepBranchBackend):
    workers: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, 'workers', _validate_workers(self.workers))

    @property
    def name(self) -> str:
        return 'process'

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        return _execute_parallel(self, tasks)


class _NativePoolExecutor(Executor):
    def __init__(self, backend):
        kind = 2 if isinstance(backend, ThreadDeepBranchBackend) else 3
        self._owner = n.create('backend_session', 'sigma_py_v1_backend_session_new',
            kind, backend.workers, free=n.fn('sigma_py_v1_backend_session_free'))

    def execute(self, tasks, *, canonical=False):
        tasks = tuple(tasks)
        frames, descriptors = _task_arguments(tasks)
        with n.create('private_response', 'sigma_py_v1_backend_session_execute', self._owner,
                int(canonical), descriptors, len(tasks), free=n.fn('sigma_py_v1_free')) as response:
            return _project_results(*n.response_values(response, operation=500))

    def shutdown(self, wait=True, *, cancel_futures=False):
        if not self._owner.closed:
            try:
                n.call('sigma_py_v1_backend_session_close', self._owner)
            finally:
                self._owner.close()


@dataclass
class _PoolSession:
    backend: ThreadDeepBranchBackend | ProcessDeepBranchBackend
    pid: int = field(default_factory=os.getpid)
    thread: int = field(default_factory=get_ident)
    executor: Executor | None = None
    closed: bool = False

    def accepts(self, backend: DeepBranchBackend) -> bool:
        return (not self.closed and self.backend is backend and self.pid == os.getpid()
            and self.thread == get_ident())

    def _ensure_executor(self):
        if self.closed:
            raise RuntimeError('backend session is closed')
        if self.executor is None:
            if isinstance(self.backend, ThreadDeepBranchBackend):
                self.executor = (_NativePoolExecutor(self.backend)
                    if ThreadPoolExecutor is _DEFAULT_THREAD_POOL_EXECUTOR
                    else ThreadPoolExecutor(max_workers=self.backend.workers))
            else:
                self.executor = (_NativePoolExecutor(self.backend)
                    if ProcessPoolExecutor is _DEFAULT_PROCESS_POOL_EXECUTOR
                    else ProcessPoolExecutor(max_workers=self.backend.workers,
                        mp_context=multiprocessing.get_context('spawn')))
        return self.executor

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        executor = self._ensure_executor()
        if isinstance(executor, _NativePoolExecutor):
            return executor.execute(tasks)
        return tuple(executor.map(_evaluate_observed_task, _observed_tasks(tasks)))

    def close(self) -> None:
        self.closed = True
        executor, self.executor = self.executor, None
        if executor is not None:
            executor.shutdown(wait=True, cancel_futures=True)


_POOL_SESSION: ContextVar[_PoolSession | None] = ContextVar('sigma_deep_pool_session', default=None)


def _uses_foreign_scheduler(backend):
    return ((type(backend) is ThreadDeepBranchBackend
            and ThreadPoolExecutor is not _DEFAULT_THREAD_POOL_EXECUTOR)
        or (type(backend) is ProcessDeepBranchBackend
            and ProcessPoolExecutor is not _DEFAULT_PROCESS_POOL_EXECUTOR))


@contextmanager
def _backend_evaluation(backend: DeepBranchBackend) -> Iterator[None]:
    if type(backend) not in (ThreadDeepBranchBackend, ProcessDeepBranchBackend):
        yield
        return
    session = _PoolSession(backend)
    token = _POOL_SESSION.set(session)
    try:
        yield
    finally:
        _POOL_SESSION.reset(token)
        session.close()


def _execute_parallel(
    backend: ThreadDeepBranchBackend | ProcessDeepBranchBackend,
    tasks: tuple[DeepBranchTask, ...],
) -> tuple[DeepBranchResult, ...]:
    session = _POOL_SESSION.get()
    if session is not None and session.accepts(backend):
        return session.execute(tasks)
    temporary = _PoolSession(backend)
    try:
        return temporary.execute(tasks)
    finally:
        temporary.close()


def _execute_parallel_canonical(backend, tasks):
    session = _POOL_SESSION.get()
    temporary = session is None or not session.accepts(backend)
    if temporary:
        session = _PoolSession(backend)
    try:
        executor = session._ensure_executor()
        if isinstance(executor, _NativePoolExecutor):
            return executor.execute(tasks, canonical=True)
        supplied = session.execute(tasks)
        if any(not isinstance(result, DeepBranchResult) for result in supplied):
            raise DeepBranchExecutionError('backend returned invalid result type')
        counters = active_counters()
        if counters is not None:
            for result in supplied:
                counters._merge_physical(getattr(result, '_physical_counts', ()))
        validated = _native_execute(4, 0, tasks, canonical=True, results=supplied)
        metadata = {result.position: result for result in supplied}
        for result in validated:
            observed = metadata[result.position]
            if counters is not None:
                counters.merge(observed.primitive_counts)
            extend_oracle_inputs(list(observed.oracle_inputs))
        return validated
    finally:
        if temporary:
            session.close()


def _project_results(scalars, blobs):
    words, payloads = iter(scalars), iter(blobs)
    results = []
    try:
        for _ in range(next(words)):
            position, count_count, input_count = next(words), next(words), next(words)
            counts = tuple(PrimitiveCount(AlgorithmId(next(words)), DomainId(next(words)),
                next(words), next(words), next(words)) for _ in range(count_count))
            algorithms = tuple(AlgorithmId(next(words)) for _ in range(input_count))
            value = next(payloads)
            captured = tuple(OracleInput(algorithm, next(payloads)) for algorithm in algorithms)
            results.append(DeepBranchResult(position, value, counts, captured))
        if next(words, None) is not None or next(payloads, None) is not None:
            raise RuntimeError('native backend projection has trailing fields')
    except StopIteration as error:
        raise RuntimeError('native backend projection is incomplete') from error
    return tuple(results)


def _task_arguments(tasks):
    frames = tuple(n.byte_input(task.frame) for task in tasks)
    descriptors = (n.TaskArg * len(tasks))(*(n.TaskArg(task.position, int(task.algorithm),
        int(task.domain), n.BytesArg(C.cast(frame, n.P(n.U8)), len(task.frame)))
        for task, frame in zip(tasks, frames))) if tasks else None
    return frames, descriptors


def _native_execute(kind, workers, tasks, *, canonical=False, results=()):
    # The descriptor arrays only borrow these buffers for this synchronous call.
    tasks = tuple(tasks)
    frames, descriptors = _task_arguments(tasks)
    values = tuple(n.byte_input(result.value) for result in results)
    supplied = (n.ResultArg * len(results))(*(n.ResultArg(result.position,
        n.BytesArg(C.cast(value, n.P(n.U8)), len(result.value)))
        for result, value in zip(results, values))) if results else None
    with n.create('private_response', 'sigma_py_v1_backend_execute', kind, workers,
            int(canonical), descriptors, len(tasks), supplied, len(results),
            free=n.fn('sigma_py_v1_free')) as response:
        return _project_results(*n.response_values(response, operation=500))


def _external_results(backend, tasks):
    try:
        results = backend.execute(tasks)
    except Exception as error:
        raise DeepBranchExecutionError(f'{backend.name} branch execution failed') from error
    if not isinstance(results, tuple):
        raise DeepBranchExecutionError('backend results must be a tuple')
    if any(not isinstance(result, DeepBranchResult) for result in results):
        raise DeepBranchExecutionError('backend returned invalid result type')
    return results


def execute_deep_tasks(
    backend: DeepBranchBackend,
    tasks: tuple[DeepBranchTask, ...],
) -> tuple[bytes, ...]:
    if not isinstance(backend, DeepBranchBackend):
        raise TypeError('backend must be DeepBranchBackend')
    if not isinstance(tasks, tuple) or not tasks:
        raise ValueError('tasks must be a non-empty tuple')
    if any(not isinstance(task, DeepBranchTask) for task in tasks):
        raise TypeError('tasks must contain DeepBranchTask values')
    if tuple(task.position for task in tasks) != tuple(range(len(tasks))):
        raise ValueError('task positions must be canonical')
    if type(backend) is SerialDeepBranchBackend:
        results = _native_execute(1, 0, tasks, canonical=True)
    elif type(backend) in (ThreadDeepBranchBackend, ProcessDeepBranchBackend):
        try:
            results = _execute_parallel_canonical(backend, tasks)
        except DeepBranchExecutionError:
            raise
        except Exception as error:
            raise DeepBranchExecutionError(f'{backend.name} branch execution failed') from error
    else:
        supplied = _external_results(backend, tasks)
        results = _native_execute(0, 0, tasks, canonical=True, results=supplied)
    return tuple(result.value for result in results)


def _read_tasks(batch):
    count = n.Z()
    n.call('tasks_len', batch, C.byref(count))
    tasks = []
    for index in range(count.value):
        position, algorithm, domain, needed = n.U16(), n.U16(), n.U16(), n.Z()
        prefix = (batch, index, C.byref(position), C.byref(algorithm), C.byref(domain))
        n.call('task_get', *prefix, None, 0, C.byref(needed))
        capacity = needed.value
        data = (n.U8 * capacity)()
        n.call('task_get', *prefix, data, capacity, C.byref(needed))
        if needed.value != capacity:
            raise RuntimeError('immutable native task changed its length')
        tasks.append(DeepBranchTask(position.value, AlgorithmId(algorithm.value), bytes(data),
            DomainId(domain.value)))
    return tuple(tasks)


def _configure_options(owner, backend):
    if not isinstance(backend, DeepBranchBackend):
        raise TypeError('backend must be DeepBranchBackend')
    if type(backend) is SerialDeepBranchBackend:
        n.call('options_backend', owner, 1, 0)
        return
    foreign_builtin = _uses_foreign_scheduler(backend)
    if type(backend) in (ThreadDeepBranchBackend, ProcessDeepBranchBackend) and not foreign_builtin:
        n.call('options_backend', owner,
            2 if type(backend) is ThreadDeepBranchBackend else 3, backend.workers)
        return
    errors = n.CallbackState()

    @n.RUN
    def run(user, batch):
        try:
            tasks = _read_tasks(batch)
            results = (tuple(DeepBranchResult(task.position, value)
                for task, value in zip(tasks, execute_deep_tasks(backend, tasks)))
                if foreign_builtin else _external_results(backend, tasks))
            for result in results:
                value = n.byte_input(result.value)
                n.call('task_submit', batch, result.position, value, len(result.value))
            return n.OK
        except BaseException as error:
            return errors.retain(error)

    owner.keepalive = (*owner.keepalive, backend, run)
    owner.callbacks = (*owner.callbacks, errors)
    n.call('sigma_py_v1_options_builtin_scheduler' if foreign_builtin else 'options_custom',
        owner, run, None)


SERIAL_DEEP_BRANCH_BACKEND = SerialDeepBranchBackend()

__all__ = ['MAX_DEEP_WORKERS', 'SERIAL_DEEP_BRANCH_BACKEND', 'DeepBranchBackend',
    'DeepBranchExecutionError', 'DeepBranchResult', 'DeepBranchTask',
    'ProcessDeepBranchBackend', 'SerialDeepBranchBackend', 'ThreadDeepBranchBackend',
    'execute_deep_tasks']
