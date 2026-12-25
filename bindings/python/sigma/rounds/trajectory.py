"""Immutable Python views of native Sigma trajectories."""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import nullcontext
from sigma import _native as n, _values
from sigma.crypto.primitives import HashAccumulator
from sigma.backends.branches import DeepBranchBackend, DeepBranchTask, SERIAL_DEEP_BRANCH_BACKEND
from sigma.binding import PreparedBinding, PublicTrajectoryHeader, TrajectoryParameters, TrajectoryWindow, HistoryCommitment, RoundBinding
from sigma.layout import LayoutPlan, HistoryLayoutPlan
from sigma.rounds.control import CancellationToken
from sigma.sources import BytesSource, CanonicalSource
from sigma.spec.context import Context
from sigma.spec.ids import AlgorithmId, DomainId, RoundProfileId, TrajectoryProfileId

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


Evaluation = WideEvaluation | DeepEvaluation | DeepVectorEvaluation
DeepEvaluationLike = DeepEvaluation | DeepVectorEvaluation


def _project(owner, field, name, index=0):
    with n.create('private_response', 'sigma_py_v1_result_value', owner, field, index,
            free=n.fn('sigma_py_v1_free')) as response:
        scalars, blobs = n.response_values(response)
    return _values.value(name, scalars, blobs) if name else blobs


def _from_native_result(owner, retain_trace=True):
    context = _project(owner, 1, 'Context')
    parameters = _project(owner, 3, 'TrajectoryParameters')
    cls = WindowEvaluation if not retain_trace else {
        RoundProfileId.WIDE_ONCE: WideEvaluation,
        RoundProfileId.DEEP: DeepEvaluation,
        RoundProfileId.DEEP_VECTOR: DeepVectorEvaluation,
    }[context.round_profile]
    value = object.__new__(cls)
    fields = dict(context=context, prepared=_project(owner, 2, 'PreparedBinding'),
        parameters=parameters, header=_project(owner, 4, 'PublicTrajectoryHeader'),
        window=_project(owner, 5, 'TrajectoryWindow'))
    if retain_trace:
        count = parameters.target_round + parameters.state_count
        fields.update(init_layout=_project(owner, 6, 'LayoutPlan'),
            round_layouts=tuple(_project(owner, 7, 'HistoryLayoutPlan', i) for i in range(count - 1)),
            histories=tuple(_project(owner, 8, 'HistoryCommitment', i) for i in range(count)),
            states=tuple(_project(owner, 9, None, i)[0] for i in range(count)))
        if cls is not WideEvaluation:
            fields['branch_outputs'] = tuple(_project(owner, 10, None, i) for i in range(count - 1))
    for field, item in fields.items():
        object.__setattr__(value, field, item)
    return value


def _digest_from_native_result(owner):
    return _project(owner, 11, 'Digest')


def _evaluate_owned(source, context, *, backend=None, cancellation=None, retain_trace=False):
    from sigma.sources.canonical import _evaluate_result
    owner = _evaluate_result(source, context, backend=backend,
        cancellation=cancellation, retain_trace=retain_trace)
    try:
        return _from_native_result(owner, retain_trace), owner
    except BaseException:
        owner.close()
        raise


def _require_history_context(context: Context, profile: RoundProfileId | None = None) -> None:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError('context does not use history feedback')
    if profile is not None and context.round_profile is not profile:
        raise ValueError('context has the wrong round profile')


def _evaluate_profile(context, source, backend, cancellation, retain_trace, profile):
    _require_history_context(context, profile)
    if profile is not RoundProfileId.WIDE_ONCE and not isinstance(backend, DeepBranchBackend):
        raise TypeError('backend must be DeepBranchBackend')
    if not isinstance(retain_trace, bool):
        _base_setup(context, source, cancellation)
        raise TypeError('retain_trace must be bool')
    value, owner = _evaluate_owned(source, context, backend=backend,
        cancellation=cancellation, retain_trace=retain_trace)
    owner.close()
    return value


def evaluate_wide(context: Context, source: CanonicalSource, *,
        cancellation: CancellationToken | None = None, retain_trace: bool = True
        ) -> WideEvaluation | WindowEvaluation:
    return _evaluate_profile(context, source, None, cancellation, retain_trace, RoundProfileId.WIDE_ONCE)


def evaluate_wide_bytes(context: Context, message: bytes, *,
        cancellation: CancellationToken | None = None, retain_trace: bool = True
        ) -> WideEvaluation | WindowEvaluation:
    return evaluate_wide(context, BytesSource(message), cancellation=cancellation, retain_trace=retain_trace)


def evaluate_deep(context: Context, source: CanonicalSource,
        backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND, *,
        cancellation: CancellationToken | None = None, retain_trace: bool = True
        ) -> DeepEvaluation | WindowEvaluation:
    return _evaluate_profile(context, source, backend, cancellation, retain_trace, RoundProfileId.DEEP)


def evaluate_deep_vector(context: Context, source: CanonicalSource,
        backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND, *,
        cancellation: CancellationToken | None = None, retain_trace: bool = True
        ) -> DeepVectorEvaluation | WindowEvaluation:
    return _evaluate_profile(context, source, backend, cancellation, retain_trace, RoundProfileId.DEEP_VECTOR)


def evaluate_deep_bytes(context: Context, message: bytes,
        backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND, *,
        cancellation: CancellationToken | None = None, retain_trace: bool = True
        ) -> DeepEvaluation | WindowEvaluation:
    return evaluate_deep(context, BytesSource(message), backend, cancellation=cancellation, retain_trace=retain_trace)


def evaluate_deep_vector_bytes(context: Context, message: bytes,
        backend: DeepBranchBackend = SERIAL_DEEP_BRANCH_BACKEND, *,
        cancellation: CancellationToken | None = None, retain_trace: bool = True
        ) -> DeepVectorEvaluation | WindowEvaluation:
    return evaluate_deep_vector(context, BytesSource(message), backend, cancellation=cancellation, retain_trace=retain_trace)


def _validate_common(evaluation: Evaluation) -> None:
    from sigma._trace_snapshot import validate
    validate(evaluation)


def _blob_arguments(blobs):
    buffers = tuple(n.byte_input(value) for value in blobs)
    arguments = (n.BytesArg * len(blobs))(*(n.BytesArg(n.C.cast(buffer, n.P(n.U8)), len(value))
        for value, buffer in zip(blobs, buffers))) if blobs else None
    return arguments, buffers


def _source_operation(kind, context, source, blobs=(), cancellation=None):
    from sigma.sources.canonical import _source_view
    from sigma.rounds.control import _token_owner, check_cancellation
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(source, CanonicalSource):
        raise TypeError('source must be CanonicalSource')
    check_cancellation(cancellation)
    args, buffers = _blob_arguments(blobs)
    with n.native_context(context) as ctx, _source_view(source, cancellation=cancellation) as (owner, private):
        with n.create('private_response', 'sigma_py_v1_trajectory_source', kind, ctx,
                None if private else owner, owner if private else None, _token_owner(cancellation),
                args, len(blobs), free=n.fn('sigma_py_v1_free')) as response:
            return n.response_values(response)


def _base_setup(context: Context, source: CanonicalSource,
        cancellation: CancellationToken | None
        ) -> tuple[PreparedBinding, TrajectoryParameters, LayoutPlan, bytes, HistoryCommitment]:
    _require_history_context(context)
    _, blobs = _source_operation(1, context, source, cancellation=cancellation)
    from sigma.binding.types import PersistentBinding
    prepared = PreparedBinding(PersistentBinding.from_bytes(blobs[0]), blobs[1])
    return (prepared, TrajectoryParameters.from_bytes(blobs[2]), LayoutPlan.from_bytes(blobs[3]),
        blobs[4], HistoryCommitment.from_bytes(blobs[5]))


def _initial_state(context: Context, prepared: PreparedBinding, init_layout: LayoutPlan,
        source: CanonicalSource) -> bytes:
    return _source_operation(2, context, source,
        (prepared.binding.to_bytes(), prepared.source_sha256, init_layout.to_bytes()))[1][0]


def _step_operation(kind, context, round_index, blobs, backend=None):
    if isinstance(round_index, bool) or not isinstance(round_index, int):
        raise TypeError('round_index must be int')
    if not 0 <= round_index <= n.MAX_U64:
        raise ValueError('round_index is out of range')
    args, buffers = _blob_arguments(blobs)
    with n.native_context(context) as ctx, (
            n.options(backend) if kind == 3 else nullcontext(None)) as options:
        with n.create('private_response', 'sigma_py_v1_trajectory_step', kind, ctx,
                round_index, args, len(blobs), options,
                free=n.fn('sigma_py_v1_free')) as response:
            return n.response_values(response)


def _history_deep_tasks(context: Context, round_binding: RoundBinding, round_index: int,
        state: bytes, layout: HistoryLayoutPlan) -> tuple[DeepBranchTask, ...]:
    scalars, blobs = _step_operation(1, context, round_index,
        (round_binding.to_bytes(), state, layout.to_bytes(), b''))
    return tuple(DeepBranchTask(scalars[index * 3], AlgorithmId(scalars[index * 3 + 1]),
        frame, DomainId(scalars[index * 3 + 2])) for index, frame in enumerate(blobs))


def _history_wide_transition(context: Context, prepared: PreparedBinding, round_index: int,
        state: bytes, history: HistoryCommitment) -> tuple[HistoryLayoutPlan, bytes, HistoryCommitment]:
    _, blobs = _step_operation(2, context, round_index,
        (prepared.binding.to_bytes(), prepared.source_sha256, history.to_bytes(), state))
    return HistoryLayoutPlan.from_bytes(blobs[0]), blobs[1], HistoryCommitment.from_bytes(blobs[2])


def _history_deep_transition(context: Context, prepared: PreparedBinding, round_index: int,
        state: bytes, history: HistoryCommitment, backend: DeepBranchBackend
        ) -> tuple[HistoryLayoutPlan, tuple[bytes, ...], bytes, HistoryCommitment]:
    if not isinstance(backend, DeepBranchBackend):
        raise TypeError('backend must be DeepBranchBackend')
    _, blobs = _step_operation(3, context, round_index,
        (prepared.binding.to_bytes(), prepared.source_sha256, history.to_bytes(), state), backend)
    return HistoryLayoutPlan.from_bytes(blobs[0]), tuple(blobs[3:]), blobs[1], HistoryCommitment.from_bytes(blobs[2])


def _evaluate_history_deep(context: Context, source: CanonicalSource, backend: DeepBranchBackend,
        evaluation_type: type[DeepEvaluation] | type[DeepVectorEvaluation],
        cancellation: CancellationToken | None, retain_trace: bool) -> DeepEvaluationLike | WindowEvaluation:
    value = _evaluate_profile(context, source, backend, cancellation, retain_trace, context.round_profile)
    if retain_trace and type(value) is not evaluation_type:
        from dataclasses import fields
        result = object.__new__(evaluation_type)
        for field in fields(value):
            object.__setattr__(result, field.name, getattr(value, field.name))
        return result
    return value


def _validate_wide(evaluation: WideEvaluation) -> None:
    from sigma._trace_snapshot import validate
    validate(evaluation, RoundProfileId.WIDE_ONCE)


def _validate_deep(evaluation: DeepEvaluationLike, profile: RoundProfileId) -> None:
    from sigma._trace_snapshot import validate
    validate(evaluation, profile)


__all__ = ['DeepEvaluation', 'DeepVectorEvaluation', 'Evaluation', 'WideEvaluation',
    'evaluate_deep', 'evaluate_deep_bytes', 'evaluate_deep_vector',
    'evaluate_deep_vector_bytes', 'evaluate_wide', 'evaluate_wide_bytes']


class _HashFanout:
    def __init__(self, sinks: tuple[HashAccumulator, ...]) -> None:
        self._sinks = sinks

    def update(self, data: bytes) -> None:
        for sink in self._sinks:
            sink.update(data)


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
