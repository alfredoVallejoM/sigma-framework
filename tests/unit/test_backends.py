from __future__ import annotations

import dataclasses
import multiprocessing
import warnings
from concurrent.futures import ThreadPoolExecutor

import pytest

from sigma.backends.branches import (
    DeepBranchBackend,
    DeepBranchExecutionError,
    DeepBranchResult,
    DeepBranchTask,
    ProcessDeepBranchBackend,
    SerialDeepBranchBackend,
    ThreadDeepBranchBackend,
    execute_deep_tasks,
)
from sigma.instrumentation import capture_oracle_inputs, count_primitives
from sigma.outputs.digest import digest_from_evaluation, verify_full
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
