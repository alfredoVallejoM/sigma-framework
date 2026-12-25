"""Validated native history-feedback frame specifications."""

from __future__ import annotations

from dataclasses import dataclass

from sigma import _native as n
from sigma.binding import RoundBinding, derive_length_signature
from sigma.binding.prepare import PreparedBinding
from sigma.binding.types import MAX_U64, PersistentBinding
from sigma.layout import HistoryLayoutPlan, LayoutPlan, derive_history_layout, derive_layout
from sigma.sources import CanonicalSource
from sigma.sources.canonical import _source_view
from sigma.spec.context import Context
from sigma.spec.ids import AlgorithmId, LayoutKind, RoundProfileId, TrajectoryProfileId
from sigma.spec.transcript import TranscriptSink

MAX_MATERIALIZED_FRAME = 1 << 20


def _validate_persistent_binding(context: Context, binding: PersistentBinding) -> None:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if binding.anchor.suite_id != context.suite_id:
        raise ValueError('binding and context suites differ')
    if binding.length_signature != derive_length_signature(context, binding.cardinality):
        raise ValueError('binding length signature does not match context')


def _validate_index(index: int) -> None:
    if isinstance(index, bool) or not isinstance(index, int):
        raise TypeError('round_index must be int')
    if not 0 <= index <= MAX_U64:
        raise ValueError('round_index is out of range')


def _validate_canonical_layout(
    context: Context,
    binding: PersistentBinding,
    layout: LayoutPlan,
    *,
    kind: LayoutKind,
    round_index: int,
    base_length: int,
) -> None:
    expected = derive_layout(context, binding, kind=kind, round_index=round_index,
        base_length=base_length)
    if layout != expected:
        raise ValueError('layout is not canonical for context and binding')


def _validate_context_binding(context: Context, binding: RoundBinding) -> None:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError('context does not use history feedback')
    if not isinstance(binding, RoundBinding):
        raise TypeError('binding must be RoundBinding')
    if binding.persistent.anchor.suite_id != context.suite_id:
        raise ValueError('round binding and context suites differ')
    if binding.persistent.length_signature != derive_length_signature(
            context, binding.persistent.cardinality):
        raise ValueError('round binding length signature does not match context')


def _validate_layout(
    context: Context,
    binding: RoundBinding,
    layout: HistoryLayoutPlan,
    *,
    round_index: int,
    base_length: int,
) -> None:
    expected = derive_history_layout(context, binding, round_index=round_index,
        base_length=base_length)
    if layout != expected:
        raise ValueError('history layout is not canonical for round binding')


def _arguments(*values):
    buffers = tuple(n.byte_input(value) for value in values)
    descriptors = tuple(n.BytesArg(n.C.cast(buffer, n.P(n.U8)), len(value))
        for value, buffer in zip(values, buffers))
    return buffers, descriptors


def _new(name, *arguments):
    return n.create('frame', 'sigma_py_v1_frame_' + name, *arguments,
        free=n.fn('sigma_py_v1_frame_free'))


def _copy(owner, public=None, private=None):
    with n.create('private_response', 'sigma_py_v1_frame_copy', owner, public, private,
            free=n.fn('sigma_py_v1_free')) as response:
        return n.copy_bytes('sigma_py_v1_copy', response, 0)


@dataclass(frozen=True)
class InitFrame:
    context: Context
    prepared: PreparedBinding
    layout: LayoutPlan
    source: CanonicalSource

    def __post_init__(self) -> None:
        if not isinstance(self.prepared, PreparedBinding):
            raise TypeError('prepared must be PreparedBinding')
        if not isinstance(self.context, Context):
            raise TypeError('context must be Context')
        if not isinstance(self.layout, LayoutPlan):
            raise TypeError('layout must be LayoutPlan')
        if self.layout.kind is not LayoutKind.INIT:
            raise ValueError('init frame requires INIT layout')
        if not isinstance(self.source, CanonicalSource):
            raise TypeError('source must be CanonicalSource')
        buffers, arguments = _arguments(self.prepared.binding.to_bytes(),
            self.prepared.source_sha256, self.layout.to_bytes())
        with n.native_context(self.context) as ctx, _source_view(self.source) as (source, private):
            owner = _new('init_new', ctx, *(n.C.byref(value) for value in arguments),
                None if private else source, source if private else None)
        object.__setattr__(self, '_owner', owner)

    @property
    def encoded_length(self) -> int:
        kind, length = n.U32(), n.U64()
        n.call('sigma_py_v1_frame_info', self._owner, n.C.byref(kind), n.C.byref(length))
        return length.value

    def write_to(self, sink: TranscriptSink) -> None:
        if not callable(getattr(sink, 'update', None)):
            raise TypeError('sink must provide update(bytes)')
        errors = n.CallbackState()

        @n.WRITE
        def write(user, data, length):
            try:
                sink.update(n.C.string_at(data, length))
                return n.OK
            except BaseException as error:
                return errors.retain(error)

        with _source_view(self.source) as (source, private):
            n.call('sigma_py_v1_frame_write', self._owner, None if private else source,
                source if private else None, write, None, callbacks=(errors,))

    def to_bytes(self) -> bytes:
        if self.encoded_length > MAX_MATERIALIZED_FRAME:
            raise ValueError('init frame is too large to materialize')
        with _source_view(self.source) as (source, private):
            return _copy(self._owner, None if private else source, source if private else None)


def _state_owner(context, binding, layout, round_index, value, vector):
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(binding, RoundBinding):
        raise TypeError('binding must be RoundBinding')
    _validate_index(round_index)
    if vector:
        if not isinstance(value, bytes) or not value:
            raise ValueError('vector must be non-empty bytes')
    elif not isinstance(value, bytes):
        raise TypeError('state must be bytes')
    buffers, arguments = _arguments(binding.to_bytes(), layout.to_bytes(), value)
    with n.native_context(context) as ctx:
        return _new('state_new', 3 if vector else 2, ctx, n.C.byref(arguments[0]),
            n.C.byref(arguments[1]), round_index, n.C.byref(arguments[2]))


@dataclass(frozen=True)
class RoundFrame:
    context: Context
    binding: RoundBinding
    layout: HistoryLayoutPlan
    round_index: int
    state: bytes

    def __post_init__(self) -> None:
        object.__setattr__(self, '_owner', _state_owner(self.context, self.binding,
            self.layout, self.round_index, self.state, False))

    def to_bytes(self) -> bytes:
        return _copy(self._owner)


@dataclass(frozen=True)
class VectorRoundFrame:
    context: Context
    binding: RoundBinding
    layout: HistoryLayoutPlan
    round_index: int
    vector: bytes

    def __post_init__(self) -> None:
        object.__setattr__(self, '_owner', _state_owner(self.context, self.binding,
            self.layout, self.round_index, self.vector, True))

    def to_bytes(self) -> bytes:
        return _copy(self._owner)


StateFrame = RoundFrame | VectorRoundFrame


@dataclass(frozen=True)
class DeepBranchFrame:
    context: Context
    round_index: int
    branch_index: int
    algorithm: AlgorithmId
    state_frame: StateFrame

    def __post_init__(self) -> None:
        if not isinstance(self.context, Context):
            raise TypeError('context must be Context')
        _validate_index(self.round_index)
        if isinstance(self.branch_index, bool) or not isinstance(self.branch_index, int):
            raise TypeError('branch_index must be int')
        if not 0 <= self.branch_index < len(self.context.joint_algorithms):
            raise ValueError('branch_index is out of range')
        if not isinstance(self.algorithm, AlgorithmId):
            raise TypeError('algorithm must be AlgorithmId')
        if self.context.round_profile not in (RoundProfileId.DEEP, RoundProfileId.DEEP_VECTOR):
            raise ValueError('history branch frame requires a Deep profile')
        expected = RoundFrame if self.context.round_profile is RoundProfileId.DEEP else VectorRoundFrame
        if not isinstance(self.state_frame, expected):
            raise TypeError(f'state_frame must be {expected.__name__}')
        with n.native_context(self.context) as ctx:
            owner = _new('branch_new', ctx, self.round_index, self.branch_index,
                int(self.algorithm), self.state_frame._owner)
        object.__setattr__(self, '_owner', owner)

    def to_bytes(self) -> bytes:
        return _copy(self._owner)


@dataclass(frozen=True)
class DeepFoldFrame:
    context: Context
    round_index: int
    branches: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.context, Context):
            raise TypeError('context must be Context')
        if self.context.round_profile is not RoundProfileId.DEEP:
            raise ValueError('history fold frame requires Deep scalar profile')
        _validate_index(self.round_index)
        if not isinstance(self.branches, tuple):
            raise TypeError('branches must be tuple')
        if len(self.branches) != len(self.context.joint_algorithms):
            raise ValueError('branches must match joint algorithms')
        if any(not isinstance(value, bytes) or len(value) != 64 for value in self.branches):
            raise ValueError('branch width does not match algorithm output size')
        buffers, arguments = _arguments(*self.branches)
        array = (n.BytesArg * len(arguments))(*arguments)
        with n.native_context(self.context) as ctx:
            owner = _new('fold_new', ctx, self.round_index, array, len(arguments))
        object.__setattr__(self, '_owner', owner)

    def to_bytes(self) -> bytes:
        return _copy(self._owner)


__all__ = ['DeepBranchFrame', 'DeepFoldFrame', 'RoundFrame', 'StateFrame', 'VectorRoundFrame']
