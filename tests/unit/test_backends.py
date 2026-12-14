from __future__ import annotations

import dataclasses
import multiprocessing
import warnings
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from threading import Barrier, get_ident

import pytest

from sigma import Hasher
from sigma.backends import branches as branch_backends
from sigma.backends.branches import (
    DeepBranchBackend,
    DeepBranchExecutionError,
    DeepBranchResult,
    DeepBranchTask,
    ProcessDeepBranchBackend,
    SerialDeepBranchBackend,
    ThreadDeepBranchBackend,
    _backend_evaluation,
    execute_deep_tasks,
)
from sigma.instrumentation import capture_oracle_inputs, count_primitives
from sigma.outputs.digest import digest_from_evaluation, verify_full
from sigma.rounds.control import CancellationToken, EvaluationCancelled
from sigma.rounds.trajectory import (
    DeepEvaluation,
    DeepVectorEvaluation,
    evaluate_deep_bytes,
    evaluate_deep_vector_bytes,
)
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.ids import ALGORITHM_OUTPUT_SIZE, AlgorithmId, RoundProfileId, Suite


def _context(suite_id: Suite) -> Context:
    return Context.for_suite(
        suite_id,
        salt=b"",
        challenge=b"",
        application_context=b"",
    )


@pytest.mark.parametrize(
    ("suite_id", "message", "evaluator", "evaluation_type", "state_size"),
    (
        (Suite.DEEP, b"24", evaluate_deep_bytes, DeepEvaluation, 64),
        (
            Suite.DEEP_VECTOR,
            b"38",
            evaluate_deep_vector_bytes,
            DeepVectorEvaluation,
            256,
        ),
    ),
)
def test_deep_backends_are_byte_identical(
    suite_id: Suite,
    message: bytes,
    evaluator,
    evaluation_type: type[DeepEvaluation] | type[DeepVectorEvaluation],
    state_size: int,
) -> None:
    context = _context(suite_id)
    serial = evaluator(context, message)
    threaded = evaluator(context, message, ThreadDeepBranchBackend(2))
    processed = evaluator(context, message, ProcessDeepBranchBackend(2))

    assert isinstance(serial, evaluation_type)
    assert serial == threaded == processed
    assert all(len(state) == state_size for state in serial.states)
    assert all(
        len(branches) == len(context.joint_algorithms)
        and all(len(branch) == ALGORITHM_OUTPUT_SIZE for branch in branches)
        for branches in serial.branch_outputs
    )
    assert verify_full(
        BytesSource(message), digest_from_evaluation(serial), expected_context=context
    )


def test_deep_scalar_folds_and_vector_preserves_all_components() -> None:
    scalar = evaluate_deep_bytes(_context(Suite.DEEP), b"24")
    assert scalar.context.round_profile is RoundProfileId.DEEP
    assert all(len(state) == 64 for state in scalar.states)
    assert all(
        successor not in branches
        for successor, branches in zip(scalar.states[1:], scalar.branch_outputs, strict=True)
    )


class _RaisingBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return "raising"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        raise OSError("controlled failure")


class _IncompleteBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return "incomplete"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        return ()


class _DuplicateBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return "duplicate"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        value = b"x" * ALGORITHM_OUTPUT_SIZE
        return tuple(DeepBranchResult(0, value) for _ in tasks)


class _WrongWidthBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return "wrong-width"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        return tuple(DeepBranchResult(task.position, b"short") for task in tasks)


class _WrongValueBackend(DeepBranchBackend):
    @property
    def name(self) -> str:
        return "wrong-value"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        value = b"x" * ALGORITHM_OUTPUT_SIZE
        return tuple(DeepBranchResult(task.position, value) for task in tasks)


@pytest.mark.parametrize(
    "backend",
    (
        _RaisingBackend(),
        _IncompleteBackend(),
        _DuplicateBackend(),
        _WrongWidthBackend(),
        _WrongValueBackend(),
    ),
)
def test_component_failures_are_controlled(backend: DeepBranchBackend) -> None:
    evaluation = evaluate_deep_bytes(_context(Suite.DEEP), b"24")
    with pytest.raises(DeepBranchExecutionError):
        evaluate_deep_bytes(evaluation.context, b"24", backend)


def test_profiles_and_evaluations_cannot_be_confused_or_forged() -> None:
    scalar_context = _context(Suite.DEEP)
    vector_context = _context(Suite.DEEP_VECTOR)
    with pytest.raises(ValueError, match="wrong round profile"):
        evaluate_deep_vector_bytes(scalar_context, b"24")
    with pytest.raises(ValueError, match="wrong round profile"):
        evaluate_deep_bytes(vector_context, b"38")
    with pytest.raises(TypeError, match="created only"):
        DeepEvaluation()
    with pytest.raises(TypeError, match="created only"):
        DeepVectorEvaluation()

    evaluation = evaluate_deep_bytes(scalar_context, b"24")
    with pytest.raises(TypeError, match="created only"):
        dataclasses.replace(evaluation)


def test_process_backend_from_thread_preserves_measurements_and_cleans_workers() -> None:
    tasks = (
        DeepBranchTask(0, AlgorithmId.SHA512, b"first branch"),
        DeepBranchTask(1, AlgorithmId.SHA3_512, b"second branch"),
    )

    def observed(backend):
        with capture_oracle_inputs() as captured, count_primitives() as counters:
            outputs = execute_deep_tasks(backend, tasks)
        return outputs, tuple(captured), counters.counts

    expected = observed(SerialDeepBranchBackend())
    # Forking this caller would emit DeprecationWarning on supported CPython
    # and can inherit locks owned by unrelated threads.
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        with ThreadPoolExecutor(max_workers=1) as executor:
            actual = executor.submit(observed, ProcessDeepBranchBackend(2)).result(timeout=15)
    assert actual == expected
    assert not multiprocessing.active_children()


@pytest.fixture
def pool_probe(monkeypatch):
    """Record executor lifetime while keeping scheduling tests independent of startup cost."""
    pools = []

    class Pool:
        def __init__(self, *, max_workers, mp_context=None):
            self.workers = max_workers
            self.start_method = None if mp_context is None else mp_context.get_start_method()
            self.thread = get_ident()
            self.batches = 0
            self.closed = False
            self.shutdown_calls = 0
            self.after_batch = None
            self.failure = None
            pools.append(self)

        def map(self, function, payloads):
            assert not self.closed
            assert self.thread == get_ident()
            self.batches += 1
            if self.failure is not None:
                raise self.failure
            results = tuple(function(payload) for payload in payloads)
            if self.after_batch is not None:
                self.after_batch(self)
            return iter(results)

        def shutdown(self, wait=True, *, cancel_futures=False):
            assert wait is True and cancel_futures is True
            self.shutdown_calls += 1
            self.closed = True

    monkeypatch.setattr(branch_backends, "ThreadPoolExecutor", Pool)
    monkeypatch.setattr(branch_backends, "ProcessPoolExecutor", Pool)
    return pools, Pool


def _branch_tasks():
    return (
        DeepBranchTask(0, AlgorithmId.SHA512, b"first branch"),
        DeepBranchTask(1, AlgorithmId.SHA3_512, b"second branch"),
    )


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
@pytest.mark.parametrize("retain_trace", (True, False))
@pytest.mark.parametrize(
    ("suite", "message", "evaluator"),
    (
        (Suite.DEEP, b"24", evaluate_deep_bytes),
        (Suite.DEEP_VECTOR, b"38", evaluate_deep_vector_bytes),
    ),
)
def test_one_pool_per_evaluation_preserves_bytes_counts_and_capture(
    pool_probe, backend_type, retain_trace, suite, message, evaluator
):
    pools, _pool_type = pool_probe
    context, backend = _context(suite), backend_type(2)

    def observed(selected):
        with capture_oracle_inputs() as captured, count_primitives() as counters:
            result = evaluator(context, message, selected, retain_trace=retain_trace)
        return result, tuple(captured), counters.counts

    expected = observed(SerialDeepBranchBackend())
    for index in range(2):
        assert observed(backend) == expected
        assert len(pools) == index + 1
        pool = pools[index]
        parameters = expected[0].parameters
        assert pool.batches == parameters.target_round + parameters.state_count - 1
        assert pool.closed and pool.shutdown_calls == 1
        assert pool.workers == 2
        assert pool.start_method == ("spawn" if backend_type is ProcessDeepBranchBackend else None)


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_direct_execute_owns_and_closes_each_call(pool_probe, backend_type):
    pools, _pool_type = pool_probe
    backend, tasks = backend_type(2), _branch_tasks()
    expected = SerialDeepBranchBackend().execute(tasks)
    assert backend.execute(tasks) == expected
    assert backend.execute(tasks) == expected
    assert len(pools) == 2
    assert all(pool.closed and pool.batches == pool.shutdown_calls == 1 for pool in pools)


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
@pytest.mark.parametrize("failure", ("worker", "invalid-result", "cancel"))
def test_evaluation_failure_and_cancellation_close_pool(
    pool_probe, monkeypatch, backend_type, failure
):
    pools, pool_type = pool_probe
    original_init = pool_type.__init__
    original_map = pool_type.map
    token = CancellationToken()

    def configure(pool, **kwargs):
        original_init(pool, **kwargs)
        if failure == "worker":
            pool.failure = OSError("controlled worker failure")
        elif failure == "cancel":
            pool.after_batch = lambda _pool: token.cancel()

    monkeypatch.setattr(pool_type, "__init__", configure)
    if failure == "invalid-result":

        def malformed(pool, function, payloads):
            return iter(
                DeepBranchResult(result.position, b"short")
                for result in original_map(pool, function, payloads)
            )

        monkeypatch.setattr(pool_type, "map", malformed)
    expected = EvaluationCancelled if failure == "cancel" else DeepBranchExecutionError
    with pytest.raises(expected):
        evaluate_deep_bytes(_context(Suite.DEEP), b"24", backend_type(2), cancellation=token)
    assert len(pools) == 1
    assert pools[0].closed and pools[0].shutdown_calls == 1


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_cancel_before_evaluation_never_opens_pool(pool_probe, backend_type):
    pools, _pool_type = pool_probe
    token = CancellationToken()
    token.cancel()
    with pytest.raises(EvaluationCancelled):
        evaluate_deep_bytes(_context(Suite.DEEP), b"24", backend_type(2), cancellation=token)
    assert not pools


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_nested_sessions_restore_outer_pool_and_copied_context_cannot_reopen_it(
    pool_probe, backend_type
):
    pools, _pool_type = pool_probe
    backend, tasks = backend_type(2), _branch_tasks()
    with _backend_evaluation(backend):
        expected = execute_deep_tasks(backend, tasks)
        inherited = copy_context()
        with _backend_evaluation(backend):
            assert execute_deep_tasks(backend, tasks) == expected
        assert pools[1].closed and not pools[0].closed
        assert execute_deep_tasks(backend, tasks) == expected
    assert [pool.batches for pool in pools] == [2, 1]
    assert all(pool.closed and pool.shutdown_calls == 1 for pool in pools)
    assert inherited.run(execute_deep_tasks, backend, tasks) == expected
    assert len(pools) == 3 and pools[2].closed and pools[2].batches == 1


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_copied_context_in_other_thread_cannot_borrow_owning_pool(pool_probe, backend_type):
    pools, _pool_type = pool_probe
    backend, tasks = backend_type(2), _branch_tasks()
    with _backend_evaluation(backend):
        expected = execute_deep_tasks(backend, tasks)
        inherited = copy_context()
        with ThreadPoolExecutor(max_workers=1) as caller:
            result = caller.submit(inherited.run, execute_deep_tasks, backend, tasks).result(
                timeout=5
            )
        assert result == expected
        assert len(pools) == 2 and pools[1].closed and not pools[0].closed
        assert pools[0].thread != pools[1].thread
    assert pools[0].closed


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_shared_backend_concurrent_evaluations_own_distinct_pools(
    pool_probe, monkeypatch, backend_type
):
    pools, pool_type = pool_probe
    original_init = pool_type.__init__
    barrier = Barrier(2)

    def configure(pool, **kwargs):
        original_init(pool, **kwargs)
        pool.after_batch = lambda value: barrier.wait(timeout=5) if value.batches == 1 else None

    monkeypatch.setattr(pool_type, "__init__", configure)
    context, backend = _context(Suite.DEEP), backend_type(2)
    serial = evaluate_deep_bytes(context, b"24")
    with ThreadPoolExecutor(max_workers=2) as callers:
        first = callers.submit(evaluate_deep_bytes, context, b"24", backend)
        second = callers.submit(evaluate_deep_bytes, context, b"24", backend)
        assert first.result(timeout=10) == second.result(timeout=10) == serial
    assert len(pools) == 2
    assert pools[0].thread != pools[1].thread
    assert all(pool.closed and pool.shutdown_calls == 1 for pool in pools)


@pytest.mark.parametrize("base", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_parallel_subclasses_remain_untrusted(pool_probe, base):
    pools, _pool_type = pool_probe

    class ForgedBackend(base):
        def execute(self, tasks):
            return tuple(DeepBranchResult(task.position, b"x" * 64) for task in tasks)

    with pytest.raises(DeepBranchExecutionError, match="incorrect component"):
        evaluate_deep_bytes(_context(Suite.DEEP), b"24", ForgedBackend(2))
    assert not pools


@pytest.mark.parametrize("backend_type", (ThreadDeepBranchBackend, ProcessDeepBranchBackend))
def test_incremental_checkpoints_and_finalization_have_separate_pool_lifetimes(
    pool_probe, backend_type
):
    pools, _pool_type = pool_probe
    backend, context = backend_type(2), _context(Suite.DEEP)
    with Hasher(context, backend=backend) as hasher:
        hasher.update(b"2")
        assert hasher.checkpoint().offset == 1
        assert len(pools) == 1 and pools[0].closed
        hasher.update(b"4")
        checkpoint = hasher.checkpoint()
        assert len(pools) == 2 and pools[1].closed
        assert hasher.finalize() == checkpoint.digest
    assert len(pools) == 3
    assert all(pool.closed and pool.shutdown_calls == 1 for pool in pools)
