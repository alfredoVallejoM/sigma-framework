"""T1/T2 intervention blocks, independent of acquisition and seed selection."""

from __future__ import annotations

from array import array
from typing import Any

from .reduced import (
    Construction,
    State,
    Widths,
    _integer,
    class_summary,
    context_bytes,
    fixed_binding,
    fixed_history,
    fixed_state,
    transition,
    transition_calls,
)


def _mapped(
    construction: Construction,
    context: bytes,
    widths: Widths,
    index: int,
    inputs: list[tuple[int, State]],
) -> dict[str, Any]:
    visible, hidden = array("H"), array("H")
    for persistent, state in inputs:
        successor = transition(construction, context, widths, index, persistent, state)
        visible.append(successor.visible)
        hidden.append(successor.hidden)
    return {
        "evaluations": len(inputs),
        "primitive_calls": len(inputs) * transition_calls(construction),
        "visible": visible,
        "hidden": hidden,
        "visible_classes": class_summary(visible),
        "dynamic_pair_classes": class_summary(zip(hidden, visible, strict=True)),
    }


def trajectory_t1(
    context: bytes,
    *,
    n: int = 8,
    history_bits: tuple[int, ...] = (6, 8, 10),
    index: int = 2,
) -> dict[str, object]:
    """Enumerate all H with the same S/P per context; these are interventions."""
    context = context_bytes(context)
    if not history_bits or len(set(history_bits)) != len(history_bits):
        raise ValueError("history widths must be nonempty and distinct")
    s, p = fixed_state(context, n), fixed_binding(context)
    cells = []
    for h in history_bits:
        widths = Widths(n, h, 16)
        count = 1 << h
        # BindingOnly ignores H. Its one measured output represents all H inputs.
        baseline = _mapped("BindingOnly", context, widths, index, [(p, State(s, 0))])
        baseline["represented_inputs"] = count
        baseline["visible_classes"] = class_summary([baseline["visible"][0]] * count)
        baseline["dynamic_pair_classes"] = class_summary([(0, baseline["visible"][0])] * count)
        treatments = {"BindingOnly": baseline}
        for construction in ("HistoryFeedback", "HiddenState"):
            treatments[construction] = _mapped(
                construction,
                context,
                widths,
                index,
                [(p, State(s, value)) for value in range(count)],
            )
        cells.append({"n": n, "h": h, "histories": count, "treatments": treatments})
    return {
        "battery": "T1",
        "context": context,
        "index": index,
        "persistent": p,
        "visible_input": s,
        "reachable_trajectories_claimed": False,
        "cells": cells,
    }


def trajectory_t2(
    context: bytes, *, n: int = 8, h: int = 8, index: int = 2, pbits: int = 8
) -> dict[str, object]:
    """Enumerate P with fixed S/H; equal (H,S) across P is not coalescence."""
    context = context_bytes(context)
    widths = Widths(n, h, pbits)
    _integer("pbits", pbits, 1, 8)
    state = State(fixed_state(context, n), fixed_history(context, h))
    count = 1 << pbits
    baseline = _mapped("HashChain", context, widths, index, [(0, state)])
    baseline["represented_inputs"] = count
    baseline["visible_classes"] = class_summary([baseline["visible"][0]] * count)
    baseline["dynamic_pair_classes"] = class_summary([(0, baseline["visible"][0])] * count)
    treatments = {"HashChain": baseline}
    for construction in ("BindingOnly", "HistoryFeedback"):
        treatments[construction] = _mapped(
            construction, context, widths, index, [(p, state) for p in range(count)]
        )
    return {
        "battery": "T2",
        "context": context,
        "n": n,
        "h": h,
        "pbits": pbits,
        "index": index,
        "input": state,
        "bindings": array("H", range(count)),
        "coalescence_across_different_bindings_claimed": False,
        "treatments": treatments,
    }
