"""Native canonical layout derivation and streaming placement."""
from __future__ import annotations

from collections.abc import Iterable, Iterator
from sigma import _native as n, _values
from sigma.binding.types import MAX_U64, PersistentBinding
from sigma.layout.types import LayoutPlan
from sigma.spec.context import Context
from sigma.spec.ids import BindingFieldId, DomainId, LayoutKind

PLACED_STREAM_MAGIC = b'SIGMA3PS'
PLACED_STREAM_VERSION = 3
_FIELD_MAGIC = b'SIGMA3BF'
_MAX_MATERIALIZED_PLACEMENT = 1 << 20


def _domain_for_kind(kind: LayoutKind) -> DomainId:
    if kind is LayoutKind.INIT:
        return DomainId.LAYOUT_INIT
    if kind is LayoutKind.ROUND:
        return DomainId.LAYOUT_ROUND
    raise TypeError('kind must be LayoutKind')


def derive_layout(context: Context, binding: PersistentBinding, *, kind: LayoutKind,
        round_index: int, base_length: int) -> LayoutPlan:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if not isinstance(kind, LayoutKind):
        raise TypeError('kind must be LayoutKind')
    for name, value in (('round_index', round_index), ('base_length', base_length)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f'{name} must be int')
        if not 0 <= value <= MAX_U64:
            raise ValueError(f'{name} is out of range')
    return _values.value('LayoutPlan', *n.private_call(204, (int(kind), round_index, base_length),
        (context.to_bytes(), binding.to_bytes())))


def placed_binding_length(binding: PersistentBinding, plan: LayoutPlan) -> int:
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if not isinstance(plan, LayoutPlan):
        raise TypeError('plan must be LayoutPlan')
    return n.private_call(206, blobs=(binding.to_bytes(), plan.to_bytes()))[0][0]


def _binding_values(binding: PersistentBinding) -> dict[BindingFieldId, bytes]:
    return {BindingFieldId.ANCHOR: binding.anchor.to_bytes(),
        BindingFieldId.CARDINALITY: binding.cardinality.to_bytes(),
        BindingFieldId.LENGTH_SIGNATURE: binding.length_signature.to_bytes(),
        BindingFieldId.JOINT_SIGNATURE: binding.joint_signature.to_bytes()}


def _field_record(field: BindingFieldId, value: bytes) -> bytes:
    return n.private_call(210, (1, field), (value,))[1][0]


def iter_placed_binding(base_chunks: Iterable[bytes], binding: PersistentBinding,
        plan: LayoutPlan) -> Iterator[bytes]:
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if not isinstance(plan, LayoutPlan):
        raise TypeError('plan must be LayoutPlan')
    from sigma._streaming import iter_placed
    yield from iter_placed(base_chunks, binding, plan)


def place_binding(base: bytes, binding: PersistentBinding, plan: LayoutPlan) -> bytes:
    if not isinstance(base, bytes):
        raise TypeError('base must be bytes')
    if len(base) > _MAX_MATERIALIZED_PLACEMENT:
        raise ValueError('base is too large to materialize')
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if not isinstance(plan, LayoutPlan):
        raise TypeError('plan must be LayoutPlan')
    return n.private_call(208, blobs=(base, binding.to_bytes(), plan.to_bytes()))[1][0]
