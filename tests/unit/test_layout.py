from __future__ import annotations

import pytest

from sigma.binding import prepare_binding
from sigma.layout import (
    LayoutPlacement,
    LayoutPlan,
    derive_layout,
    iter_placed_binding,
    place_binding,
)
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.ids import BindingFieldId, LayoutKind, Suite


def _context() -> Context:
    return Context.for_suite(
        Suite.WIDE,
        salt=b"R5-salt",
        challenge=b"R5-challenge",
        application_context=b"tests/v3/layout",
    )


def _binding(message: bytes = b"layout-message"):
    context = _context()
    return context, prepare_binding(context, BytesSource(message))


def test_layout_is_deterministic_bounded_sorted_and_kind_separated() -> None:
    context, binding = _binding()
    init = derive_layout(
        context,
        binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=binding.cardinality.byte_length,
    )
    repeated = derive_layout(
        context,
        binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=binding.cardinality.byte_length,
    )
    round_plan = derive_layout(
        context,
        binding,
        kind=LayoutKind.ROUND,
        round_index=0,
        base_length=context.state_size,
    )

    assert init == repeated
    assert init != round_plan
    assert all(0 <= item.slot <= init.base_length for item in init.placements)
    assert init.placements == tuple(
        sorted(init.placements, key=lambda item: (item.slot, int(item.field)))
    )


def test_placement_is_chunk_invariant_and_measures_original_slots() -> None:
    _, binding = _binding(b"abc")
    placements = tuple(LayoutPlacement(field, 1) for field in BindingFieldId)
    plan = LayoutPlan(LayoutKind.INIT, 0, 3, placements)

    materialized = place_binding(b"abc", binding, plan)
    streamed = b"".join(iter_placed_binding((b"a", b"b", b"c"), binding, plan))
    assert streamed == materialized

    prefix_length = 8 + 2 + 4 + len(plan.to_bytes()) + 8
    body = materialized[prefix_length:]
    assert body.startswith(b"aSIGMA3BF")
    assert body.endswith(b"bc")
    positions = [body.index(int(field).to_bytes(2, "big")) for field in BindingFieldId]
    assert positions == sorted(positions)


def test_placement_is_injective_for_supported_mutations() -> None:
    context, binding = _binding(b"base")
    plan0 = derive_layout(
        context,
        binding,
        kind=LayoutKind.ROUND,
        round_index=0,
        base_length=4,
    )
    plan1 = derive_layout(
        context,
        binding,
        kind=LayoutKind.ROUND,
        round_index=1,
        base_length=4,
    )
    other_binding = prepare_binding(context, BytesSource(b"else"))

    encodings = {
        place_binding(b"base", binding, plan0),
        place_binding(b"case", binding, plan0),
        place_binding(b"base", binding, plan1),
        place_binding(b"base", other_binding, plan0),
    }
    assert len(encodings) == 4


def test_layout_and_placement_reject_invalid_inputs() -> None:
    context, binding = _binding()
    with pytest.raises(ValueError, match="round_index"):
        derive_layout(
            context,
            binding,
            kind=LayoutKind.INIT,
            round_index=1,
            base_length=1,
        )
    other_context = Context.for_suite(
        Suite.WIDE,
        salt=b"different",
        challenge=context.challenge,
        application_context=context.application_context,
    )
    with pytest.raises(ValueError, match="does not match context"):
        derive_layout(
            other_context,
            binding,
            kind=LayoutKind.INIT,
            round_index=0,
            base_length=binding.cardinality.byte_length,
        )
    plan = derive_layout(
        context,
        binding,
        kind=LayoutKind.ROUND,
        round_index=0,
        base_length=2,
    )
    with pytest.raises(ValueError, match="shorter"):
        b"".join(iter_placed_binding((b"x",), binding, plan))
    with pytest.raises(ValueError, match="exceeds"):
        b"".join(iter_placed_binding((b"xxx",), binding, plan))
