"""Validated, serializable Sigma layout plans."""
from __future__ import annotations
from sigma import _native, _values
from dataclasses import dataclass
from enum import IntEnum
from sigma.spec.codec import decode_record, encode_record
from sigma.spec.encoding import DecodeError, decode_tlv, decode_uint, encode_tlv, encode_uint
from sigma.spec.ids import BindingFieldId, LayoutKind
_PLACEMENT_MAGIC = b'SIGMA3LP'
_PLAN_MAGIC = b'SIGMA3PL'
_REQUIRED_FIELDS = frozenset(BindingFieldId)

class _PlacementField(IntEnum):
    FIELD = 1
    SLOT = 2

class _PlanField(IntEnum):
    ROUND_INDEX = 1
    BASE_LENGTH = 2
    PLACEMENTS = 3
    KIND = 4

@dataclass(frozen=True)
class LayoutPlacement:
    field: BindingFieldId
    slot: int

    def __post_init__(self) -> None:
        if not isinstance(self.field, BindingFieldId):
            raise TypeError('field must be BindingFieldId')
        if isinstance(self.slot, bool) or not isinstance(self.slot, int):
            raise TypeError('slot must be int')
        if not 0 <= self.slot <= (1 << 64) - 1:
            raise ValueError('slot is out of range')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'LayoutPlacement':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class LayoutPlan:
    kind: LayoutKind
    round_index: int
    base_length: int
    placements: tuple[LayoutPlacement, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.kind, LayoutKind):
            raise TypeError('kind must be LayoutKind')
        if self.kind is LayoutKind.INIT and self.round_index != 0:
            raise ValueError('initial layout must use round_index zero')
        for name, value in (('round_index', self.round_index), ('base_length', self.base_length)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f'{name} must be int')
            if not 0 <= value <= (1 << 64) - 1:
                raise ValueError(f'{name} is out of range')
        if not isinstance(self.placements, tuple):
            raise TypeError('placements must be tuple')
        if any((not isinstance(item, LayoutPlacement) for item in self.placements)):
            raise TypeError('placements must contain LayoutPlacement values')
        fields = tuple((item.field for item in self.placements))
        if frozenset(fields) != _REQUIRED_FIELDS or len(fields) != len(_REQUIRED_FIELDS):
            raise ValueError('placements must contain every binding field exactly once')
        if any((item.slot > self.base_length for item in self.placements)):
            raise ValueError('placement slot exceeds base length')
        expected_order = tuple(sorted(self.placements, key=lambda item: (item.slot, int(item.field))))
        if self.placements != expected_order:
            raise ValueError('placements must use canonical slot/type order')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'LayoutPlan':
        return _values.decode(cls, data)
