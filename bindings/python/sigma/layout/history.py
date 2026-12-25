"""History-adaptive round layout and placement for Sigma."""
from __future__ import annotations
from sigma import _native, _values
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import IntEnum
from sigma.binding.history import RoundBinding
from sigma.binding.parameters import sample_uniform
from sigma.binding.prepare import derive_length_signature
from sigma.binding.types import MAX_U64
from sigma.spec.codec import decode_record, encode_record
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError, decode_tlv, decode_uint, encode_tlv, encode_uint
from sigma.spec.ids import DomainId, LayoutKind, RoundBindingFieldId, TrajectoryProfileId
_HISTORY_PLACEMENT_MAGIC = b'SIG3HPLC'
_HISTORY_PLAN_MAGIC = b'SIG3HPLN'
_HISTORY_PLACED_STREAM_MAGIC = b'SIG3HPS0'
_HISTORY_PLACED_STREAM_VERSION = 3
_HISTORY_FIELD_MAGIC = b'SIG3HFLD'
_MAX_MATERIALIZED_PLACEMENT = 1 << 20
_REQUIRED_FIELDS = frozenset(RoundBindingFieldId)

class _PlacementField(IntEnum):
    FIELD = 1
    SLOT = 2

class _PlanField(IntEnum):
    ROUND_INDEX = 1
    BASE_LENGTH = 2
    PLACEMENTS = 3
    KIND = 4

@dataclass(frozen=True)
class HistoryLayoutPlacement:
    field: RoundBindingFieldId
    slot: int

    def __post_init__(self) -> None:
        if not isinstance(self.field, RoundBindingFieldId):
            raise TypeError('field must be RoundBindingFieldId')
        if isinstance(self.slot, bool) or not isinstance(self.slot, int):
            raise TypeError('slot must be int')
        if not 0 <= self.slot <= MAX_U64:
            raise ValueError('slot is out of range')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'HistoryLayoutPlacement':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class HistoryLayoutPlan:
    round_index: int
    base_length: int
    placements: tuple[HistoryLayoutPlacement, ...]

    @property
    def kind(self) -> LayoutKind:
        return LayoutKind.ROUND

    def __post_init__(self) -> None:
        for name, value in (('round_index', self.round_index), ('base_length', self.base_length)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f'{name} must be int')
            if not 0 <= value <= MAX_U64:
                raise ValueError(f'{name} is out of range')
        if not isinstance(self.placements, tuple):
            raise TypeError('placements must be tuple')
        if any((not isinstance(item, HistoryLayoutPlacement) for item in self.placements)):
            raise TypeError('placements must contain HistoryLayoutPlacement')
        fields = tuple((item.field for item in self.placements))
        if frozenset(fields) != _REQUIRED_FIELDS or len(fields) != len(_REQUIRED_FIELDS):
            raise ValueError('history layout must contain every round binding field exactly once')
        if any((item.slot > self.base_length for item in self.placements)):
            raise ValueError('placement slot exceeds base length')
        expected = tuple(sorted(self.placements, key=lambda item: (item.slot, int(item.field))))
        if self.placements != expected:
            raise ValueError('placements must use canonical slot/type order')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'HistoryLayoutPlan':
        return _values.decode(cls, data)

def _validate_context(context: Context, binding: RoundBinding) -> None:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError('context does not use history feedback')
    if not isinstance(binding, RoundBinding):
        raise TypeError('binding must be RoundBinding')
    if binding.persistent.anchor.suite_id != context.suite_id:
        raise ValueError('round binding and context suites differ')
    if binding.persistent.length_signature != derive_length_signature(context, binding.persistent.cardinality):
        raise ValueError('round binding length signature does not match context')
__all__ = ['HistoryLayoutPlacement', 'HistoryLayoutPlan', 'derive_history_layout', 'history_placed_length', 'iter_placed_round_binding', 'place_round_binding']

def derive_history_layout(context: Context, binding: RoundBinding, *, round_index: int, base_length: int) -> HistoryLayoutPlan:
    """Derive five unbiased placements from context, length and H_i."""
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError('context does not use history feedback')
    if not isinstance(binding, RoundBinding):
        raise TypeError('binding must be RoundBinding')
    if binding.persistent.anchor.suite_id != context.suite_id:
        raise ValueError('round binding and context suites differ')
    for name, value in (('round_index', round_index), ('base_length', base_length)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f'{name} must be int')
        if not 0 <= value <= MAX_U64:
            raise ValueError(f'{name} is out of range')
    if binding.history.round_index != round_index:
        raise ValueError('history and layout round indices differ')
    return _values.value('HistoryLayoutPlan', *_native.private_call(205, (round_index, base_length), (context.to_bytes(), binding.to_bytes())))

def _binding_values(binding: RoundBinding) -> dict[RoundBindingFieldId, bytes]:
    persistent = binding.persistent
    return {
        RoundBindingFieldId.ANCHOR: persistent.anchor.to_bytes(),
        RoundBindingFieldId.CARDINALITY: persistent.cardinality.to_bytes(),
        RoundBindingFieldId.LENGTH_SIGNATURE: persistent.length_signature.to_bytes(),
        RoundBindingFieldId.JOINT_SIGNATURE: persistent.joint_signature.to_bytes(),
        RoundBindingFieldId.HISTORY: binding.history.to_bytes(),
    }


def _field_record(field: RoundBindingFieldId, value: bytes) -> bytes:
    return _native.private_call(210, (2, field), (value,))[1][0]


def history_placed_length(binding: RoundBinding, plan: HistoryLayoutPlan) -> int:
    if not isinstance(binding, RoundBinding):
        raise TypeError('binding must be RoundBinding')
    if not isinstance(plan, HistoryLayoutPlan):
        raise TypeError('plan must be HistoryLayoutPlan')
    return _native.private_call(207, blobs=(binding.to_bytes(), plan.to_bytes()))[0][0]

def place_round_binding(base: bytes, binding: RoundBinding, plan: HistoryLayoutPlan) -> bytes:
    if not isinstance(base, bytes):
        raise TypeError('base must be bytes')
    if len(base) > _MAX_MATERIALIZED_PLACEMENT:
        raise ValueError('base is too large to materialize')
    if not isinstance(binding, RoundBinding):
        raise TypeError('binding must be RoundBinding')
    if not isinstance(plan, HistoryLayoutPlan):
        raise TypeError('plan must be HistoryLayoutPlan')
    return _native.private_call(209, blobs=(base, binding.to_bytes(), plan.to_bytes()))[1][0]


def iter_placed_round_binding(base_chunks: Iterable[bytes], binding: RoundBinding, plan: HistoryLayoutPlan) -> Iterator[bytes]:
    if not isinstance(binding, RoundBinding):
        raise TypeError("binding must be RoundBinding")
    if not isinstance(plan, HistoryLayoutPlan):
        raise TypeError("plan must be HistoryLayoutPlan")
    from sigma._streaming import iter_placed
    yield from iter_placed(base_chunks, binding, plan)
