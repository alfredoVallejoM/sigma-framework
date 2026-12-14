"""Sigma trajectories with causal history feedback."""

from __future__ import annotations

from dataclasses import dataclass

from sigma.backends.branches import (
    SERIAL_DEEP_BRANCH_BACKEND,
    DeepBranchBackend,
    DeepBranchTask,
    _backend_evaluation,
    execute_deep_tasks,
)
from sigma.binding import (
    HistoryCommitment,
    PreparedBinding,
    PublicTrajectoryHeader,
    RoundBinding,
    TrajectoryParameters,
    TrajectoryWindow,
    derive_trajectory_parameters,
    history_seed,
    history_step,
    prepare_input,
)
from sigma.crypto.primitives import HashAccumulator, hash_bytes
from sigma.layout import HistoryLayoutPlan, LayoutPlan, derive_history_layout, derive_layout
from sigma.rounds.control import (
    CancellationToken,
    check_cancellation,
    checked_source,
)
from sigma.rounds.framing import (
    DeepBranchFrame,
    DeepFoldFrame,
    InitFrame,
    RoundFrame,
    VectorRoundFrame,
)
from sigma.sources import BytesSource, CanonicalSource
from sigma.spec.context import Context
from sigma.spec.ids import (
    DomainId,
    LayoutKind,
    RoundProfileId,
    TrajectoryProfileId,
)


@dataclass(frozen=True, init=False)
class WideEvaluation:
    context: Context
    prepared: PreparedBinding
    parameters: TrajectoryParameters
    init_layout: LayoutPlan
    round_layouts: tuple[HistoryLayoutPlan, ...]
    histories: tuple[HistoryCommitment, ...]
    states: tuple[bytes, ...]
    header: PublicTrajectoryHeader
    window: TrajectoryWindow

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("WideEvaluation is created only by its evaluator")

    def _validate(self) -> None:
        _validate_wide(self)


@dataclass(frozen=True, init=False)
class DeepEvaluation:
    context: Context
    prepared: PreparedBinding
    parameters: TrajectoryParameters
    init_layout: LayoutPlan
    round_layouts: tuple[HistoryLayoutPlan, ...]
    histories: tuple[HistoryCommitment, ...]
    branch_outputs: tuple[tuple[bytes, ...], ...]
    states: tuple[bytes, ...]
    header: PublicTrajectoryHeader
    window: TrajectoryWindow

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("DeepEvaluation is created only by its evaluator")

    def _validate(self) -> None:
        _validate_deep(self, RoundProfileId.DEEP)


@dataclass(frozen=True, init=False)
class DeepVectorEvaluation:
    context: Context
    prepared: PreparedBinding
    parameters: TrajectoryParameters
    init_layout: LayoutPlan
    round_layouts: tuple[HistoryLayoutPlan, ...]
    histories: tuple[HistoryCommitment, ...]
    branch_outputs: tuple[tuple[bytes, ...], ...]
    states: tuple[bytes, ...]
    header: PublicTrajectoryHeader
    window: TrajectoryWindow

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("DeepVectorEvaluation is created only by its evaluator")

    def _validate(self) -> None:
        _validate_deep(self, RoundProfileId.DEEP_VECTOR)


Evaluation = WideEvaluation | DeepEvaluation | DeepVectorEvaluation
DeepEvaluationLike = DeepEvaluation | DeepVectorEvaluation


@dataclass(frozen=True, init=False)
class WindowEvaluation:
    """Factory-produced result retaining only the public window, not a full trace."""

    context: Context
    prepared: PreparedBinding
    parameters: TrajectoryParameters
    header: PublicTrajectoryHeader
    window: TrajectoryWindow

    def __init__(self, *args: object, **kwargs: object) -> None:
        raise TypeError("WindowEvaluation is created only by its evaluator")


def _window_evaluation(
    context: Context,
    prepared: PreparedBinding,
    parameters: TrajectoryParameters,
    states: tuple[bytes, ...],
) -> WindowEvaluation:
    binding = prepared.binding
    value = object.__new__(WindowEvaluation)
    object.__setattr__(value, "context", context)
    object.__setattr__(value, "prepared", prepared)
    object.__setattr__(value, "parameters", parameters)
    object.__setattr__(
        value,
        "header",
        PublicTrajectoryHeader(
            binding.cardinality, binding.anchor, binding.length_signature, parameters
        ),
    )
    object.__setattr__(value, "window", TrajectoryWindow(parameters, states))
    return value


class _HashFanout:
    def __init__(self, sinks: tuple[HashAccumulator, ...]) -> None:
        self._sinks = sinks

    def update(self, data: bytes) -> None:
        for sink in self._sinks:
            sink.update(data)


def _require_history_context(
    context: Context,
    profile: RoundProfileId | None = None,
) -> None:
    if not isinstance(context, Context):
        raise TypeError("context must be Context")
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError("context does not use history feedback")
    if profile is not None and context.round_profile is not profile:
        raise ValueError("context has the wrong round profile")


def _initial_state(
    context: Context,
    prepared: PreparedBinding,
    init_layout: LayoutPlan,
    source: CanonicalSource,
) -> bytes:
    frame = InitFrame(context, prepared, init_layout, source)
    if context.round_profile is not RoundProfileId.DEEP_VECTOR:
        accumulator = HashAccumulator(context.state_algorithm, DomainId.INIT_FRAME)
        frame.write_to(accumulator)
        return accumulator.digest()
    accumulators = tuple(
        HashAccumulator(algorithm, DomainId.INIT_FRAME) for algorithm in context.joint_algorithms
    )
    frame.write_to(_HashFanout(accumulators))
    return b"".join(accumulator.digest() for accumulator in accumulators)


def _base_setup(
    context: Context,
    source: CanonicalSource,
    cancellation: CancellationToken | None,
) -> tuple[
    PreparedBinding,
    TrajectoryParameters,
    LayoutPlan,
    bytes,
    HistoryCommitment,
]:
    _require_history_context(context)
    if not isinstance(source, CanonicalSource):
        raise TypeError("source must be CanonicalSource")
    source = checked_source(source, cancellation)
    check_cancellation(cancellation)
    prepared = prepare_input(context, source)
    binding = prepared.binding
    parameters = derive_trajectory_parameters(context, binding)
    init_layout = derive_layout(
        context,
        binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=binding.cardinality.byte_length,
    )
    state = _initial_state(context, prepared, init_layout, source)
    history = history_seed(context, binding)
    return prepared, parameters, init_layout, state, history


def _header_window(
    prepared: PreparedBinding,
    parameters: TrajectoryParameters,
    states: tuple[bytes, ...],
) -> tuple[PublicTrajectoryHeader, TrajectoryWindow]:
    binding = prepared.binding
    return (
        PublicTrajectoryHeader(
            binding.cardinality,
            binding.anchor,
            binding.length_signature,
            parameters,
        ),
        TrajectoryWindow(parameters, states[parameters.target_round :]),
    )


def _history_wide_transition(
    context: Context,
    prepared: PreparedBinding,
    round_index: int,
    state: bytes,
    history: HistoryCommitment,
) -> tuple[HistoryLayoutPlan, bytes, HistoryCommitment]:
    binding = prepared.binding
    round_binding = RoundBinding(binding, history)
    layout = derive_history_layout(
        context,
        round_binding,
        round_index=round_index,
        base_length=len(state),
    )
    frame = RoundFrame(context, round_binding, layout, round_index, state)
    successor = hash_bytes(
        context.state_algorithm,
        DomainId.HISTORY_ROUND_FRAME,
        frame.to_bytes(),
    )
    next_history = history_step(context, binding, history, round_index, state)
    return layout, successor, next_history


def evaluate_wide(
    context: Context,
    source: CanonicalSource,
    *,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> WideEvaluation | WindowEvaluation:
    _require_history_context(context, RoundProfileId.WIDE_ONCE)
    prepared, parameters, init_layout, state, history = _base_setup(context, source, cancellation)
    if not isinstance(retain_trace, bool):
        raise TypeError("retain_trace must be bool")
    states = [state] if retain_trace else []
    histories = [history] if retain_trace else []
    layouts: list[HistoryLayoutPlan] = []
    transition_count = parameters.target_round + parameters.state_count - 1
    for round_index in range(transition_count):
        check_cancellation(cancellation)
        layout, state, history = _history_wide_transition(
            context, prepared, round_index, state, history
        )
        if retain_trace:
            layouts.append(layout)
            states.append(state)
            histories.append(history)
        elif round_index + 1 >= parameters.target_round:
            states.append(state)
    state_tuple = tuple(states)
    if not retain_trace:
        return _window_evaluation(context, prepared, parameters, state_tuple)
    header, window = _header_window(prepared, parameters, state_tuple)
    evaluation = object.__new__(WideEvaluation)
    object.__setattr__(evaluation, "context", context)
    object.__setattr__(evaluation, "prepared", prepared)
    object.__setattr__(evaluation, "parameters", parameters)
    object.__setattr__(evaluation, "init_layout", init_layout)
    object.__setattr__(evaluation, "round_layouts", tuple(layouts))
    object.__setattr__(evaluation, "histories", tuple(histories))
    object.__setattr__(evaluation, "states", state_tuple)
    object.__setattr__(evaluation, "header", header)
    object.__setattr__(evaluation, "window", window)
    # Frames, source identity and backend results were checked during construction.
    # Full trace validation stays available explicitly without redoing normal work.
    return evaluation


def evaluate_wide_bytes(
    context: Context,
    message: bytes,
    *,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> WideEvaluation | WindowEvaluation:
    return evaluate_wide(
        context, BytesSource(message), cancellation=cancellation, retain_trace=retain_trace
    )


def _history_deep_tasks(
    context: Context,
    round_binding: RoundBinding,
    round_index: int,
    state: bytes,
    layout: HistoryLayoutPlan,
) -> tuple[DeepBranchTask, ...]:
    if context.round_profile is RoundProfileId.DEEP:
        state_frame: RoundFrame | VectorRoundFrame = RoundFrame(
            context, round_binding, layout, round_index, state
        )
    elif context.round_profile is RoundProfileId.DEEP_VECTOR:
        state_frame = VectorRoundFrame(context, round_binding, layout, round_index, state)
    else:
        raise ValueError("context is not a history Deep suite")
    return tuple(
        DeepBranchTask(
            position,
            algorithm,
            DeepBranchFrame(context, round_index, position, algorithm, state_frame).to_bytes(),
            DomainId.HISTORY_DEEP_BRANCH_FRAME,
        )
        for position, algorithm in enumerate(context.joint_algorithms)
    )


def _history_deep_transition(
    context: Context,
    prepared: PreparedBinding,
    round_index: int,
    state: bytes,
    history: HistoryCommitment,
    backend: DeepBranchBackend,
) -> tuple[HistoryLayoutPlan, tuple[bytes, ...], bytes, HistoryCommitment]:
    binding = prepared.binding
    round_binding = RoundBinding(binding, history)
    layout = derive_history_layout(
        context,
        round_binding,
        round_index=round_index,
        base_length=len(state),
    )
    branches = execute_deep_tasks(
        backend,
        _history_deep_tasks(context, round_binding, round_index, state, layout),
    )
    if context.round_profile is RoundProfileId.DEEP:
        successor = hash_bytes(
            context.state_algorithm,
            DomainId.HISTORY_DEEP_FOLD,
            DeepFoldFrame(context, round_index, branches).to_bytes(),
        )
    elif context.round_profile is RoundProfileId.DEEP_VECTOR:
        successor = b"".join(branches)
    else:  # pragma: no cover
        raise ValueError("context is not a history Deep suite")
    if len(successor) != context.state_size:
        raise RuntimeError("history Deep successor width does not match suite")
    next_history = history_step(context, binding, history, round_index, state)
    return layout, branches, successor, next_history


def _evaluate_history_deep(
    context: Context,
    source: CanonicalSource,
    backend: DeepBranchBackend,
    evaluation_type: type[DeepEvaluation] | type[DeepVectorEvaluation],
    cancellation: CancellationToken | None,
    retain_trace: bool,
) -> DeepEvaluationLike | WindowEvaluation:
    if not isinstance(backend, DeepBranchBackend):
        raise TypeError("backend must be DeepBranchBackend")
    prepared, parameters, init_layout, state, history = _base_setup(context, source, cancellation)
    if not isinstance(retain_trace, bool):
        raise TypeError("retain_trace must be bool")
    states = [state] if retain_trace else []
    histories = [history] if retain_trace else []
    layouts: list[HistoryLayoutPlan] = []
    branch_outputs: list[tuple[bytes, ...]] = []
    transition_count = parameters.target_round + parameters.state_count - 1
    with _backend_evaluation(backend):
        for round_index in range(transition_count):
            check_cancellation(cancellation)
            layout, branches, state, history = _history_deep_transition(
                context, prepared, round_index, state, history, backend
            )
            if retain_trace:
                layouts.append(layout)
                branch_outputs.append(branches)
                states.append(state)
                histories.append(history)
            elif round_index + 1 >= parameters.target_round:
                states.append(state)
    state_tuple = tuple(states)
    if not retain_trace:
        return _window_evaluation(context, prepared, parameters, state_tuple)
    header, window = _header_window(prepared, parameters, state_tuple)
    evaluation = object.__new__(evaluation_type)
    object.__setattr__(evaluation, "context", context)
    object.__setattr__(evaluation, "prepared", prepared)
    object.__setattr__(evaluation, "parameters", parameters)
    object.__setattr__(evaluation, "init_layout", init_layout)
    object.__setattr__(evaluation, "round_layouts", tuple(layouts))
    object.__setattr__(evaluation, "histories", tuple(histories))
    object.__setattr__(evaluation, "branch_outputs", tuple(branch_outputs))
    object.__setattr__(evaluation, "states", state_tuple)
    object.__setattr__(evaluation, "header", header)
    object.__setattr__(evaluation, "window", window)
    # Frames, source identity and backend results were checked during construction.
    # Full trace validation stays available explicitly without redoing normal work.
    return evaluation


def evaluate_deep(
    context: Context,
    source: CanonicalSource,
    backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND,
    *,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> DeepEvaluation | WindowEvaluation:
    _require_history_context(context, RoundProfileId.DEEP)
    value = _evaluate_history_deep(
        context, source, backend, DeepEvaluation, cancellation, retain_trace
    )
    assert isinstance(value, (DeepEvaluation, WindowEvaluation))
    return value


def evaluate_deep_vector(
    context: Context,
    source: CanonicalSource,
    backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND,
    *,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> DeepVectorEvaluation | WindowEvaluation:
    _require_history_context(context, RoundProfileId.DEEP_VECTOR)
    value = _evaluate_history_deep(
        context, source, backend, DeepVectorEvaluation, cancellation, retain_trace
    )
    assert isinstance(value, (DeepVectorEvaluation, WindowEvaluation))
    return value


def evaluate_deep_bytes(
    context: Context,
    message: bytes,
    backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND,
    *,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> DeepEvaluation | WindowEvaluation:
    return evaluate_deep(
        context, BytesSource(message), backend, cancellation=cancellation, retain_trace=retain_trace
    )


def evaluate_deep_vector_bytes(
    context: Context,
    message: bytes,
    backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND,
    *,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> DeepVectorEvaluation | WindowEvaluation:
    return evaluate_deep_vector(
        context, BytesSource(message), backend, cancellation=cancellation, retain_trace=retain_trace
    )


def _validate_common(
    evaluation: Evaluation,
) -> None:
    _require_history_context(evaluation.context)
    if not isinstance(evaluation.prepared, PreparedBinding):
        raise TypeError("prepared must be PreparedBinding")
    binding = evaluation.prepared.binding
    if derive_trajectory_parameters(evaluation.context, binding) != evaluation.parameters:
        raise ValueError("parameters do not match context and persistent binding")
    expected_init = derive_layout(
        evaluation.context,
        binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=binding.cardinality.byte_length,
    )
    if evaluation.init_layout != expected_init:
        raise ValueError("init layout does not match persistent binding")
    expected_count = evaluation.parameters.target_round + evaluation.parameters.state_count
    if len(evaluation.states) != expected_count:
        raise ValueError("trace does not cover requested window")
    if len(evaluation.histories) != len(evaluation.states):
        raise ValueError("one causal history required per state")
    if len(evaluation.round_layouts) != len(evaluation.states) - 1:
        raise ValueError("one history layout required per transition")
    if any(len(state) != evaluation.context.state_size for state in evaluation.states):
        raise ValueError("trace contains state with incorrect width")
    if evaluation.histories[0] != history_seed(evaluation.context, binding):
        raise ValueError("genesis history does not match persistent binding")
    expected_header = PublicTrajectoryHeader(
        binding.cardinality,
        binding.anchor,
        binding.length_signature,
        evaluation.parameters,
    )
    if evaluation.header != expected_header:
        raise ValueError("header does not match persistent binding")
    expected_window = TrajectoryWindow(
        evaluation.parameters,
        evaluation.states[evaluation.parameters.target_round :],
    )
    if evaluation.window != expected_window:
        raise ValueError("window does not match trace tail")


def _validate_wide(evaluation: WideEvaluation) -> None:
    _require_history_context(evaluation.context, RoundProfileId.WIDE_ONCE)
    _validate_common(evaluation)
    binding = evaluation.prepared.binding
    for index, (layout, history, next_history, state, successor) in enumerate(
        zip(
            evaluation.round_layouts,
            evaluation.histories[:-1],
            evaluation.histories[1:],
            evaluation.states[:-1],
            evaluation.states[1:],
            strict=True,
        )
    ):
        round_binding = RoundBinding(binding, history)
        expected_layout = derive_history_layout(
            evaluation.context,
            round_binding,
            round_index=index,
            base_length=len(state),
        )
        if layout != expected_layout:
            raise ValueError("history layout does not match trajectory")
        expected_successor = hash_bytes(
            evaluation.context.state_algorithm,
            DomainId.HISTORY_ROUND_FRAME,
            RoundFrame(evaluation.context, round_binding, layout, index, state).to_bytes(),
        )
        if successor != expected_successor:
            raise ValueError("state transition does not match history frame")
        if next_history != history_step(evaluation.context, binding, history, index, state):
            raise ValueError("history transition does not match causal step")


def _validate_deep(
    evaluation: DeepEvaluationLike,
    profile: RoundProfileId,
) -> None:
    _require_history_context(evaluation.context, profile)
    _validate_common(evaluation)
    if len(evaluation.branch_outputs) != len(evaluation.round_layouts):
        raise ValueError("one branch set required per transition")
    binding = evaluation.prepared.binding
    for index, (layout, history, next_history, branches, state, successor) in enumerate(
        zip(
            evaluation.round_layouts,
            evaluation.histories[:-1],
            evaluation.histories[1:],
            evaluation.branch_outputs,
            evaluation.states[:-1],
            evaluation.states[1:],
            strict=True,
        )
    ):
        round_binding = RoundBinding(binding, history)
        expected_layout = derive_history_layout(
            evaluation.context,
            round_binding,
            round_index=index,
            base_length=len(state),
        )
        if layout != expected_layout:
            raise ValueError("history layout does not match trajectory")
        expected_branches = execute_deep_tasks(
            SERIAL_DEEP_BRANCH_BACKEND,
            _history_deep_tasks(evaluation.context, round_binding, index, state, layout),
        )
        if branches != expected_branches:
            raise ValueError("branch outputs do not match history tasks")
        if profile is RoundProfileId.DEEP:
            expected_successor = hash_bytes(
                evaluation.context.state_algorithm,
                DomainId.HISTORY_DEEP_FOLD,
                DeepFoldFrame(evaluation.context, index, branches).to_bytes(),
            )
        else:
            expected_successor = b"".join(branches)
        if successor != expected_successor:
            raise ValueError("state transition does not match history Deep profile")
        if next_history != history_step(evaluation.context, binding, history, index, state):
            raise ValueError("history transition does not match causal step")


__all__ = [
    "DeepEvaluation",
    "DeepVectorEvaluation",
    "Evaluation",
    "WideEvaluation",
    "evaluate_deep",
    "evaluate_deep_bytes",
    "evaluate_deep_vector",
    "evaluate_deep_vector_bytes",
    "evaluate_wide",
    "evaluate_wide_bytes",
]
