"""W tables, exact finite-domain counts and searches; no acquisition side effects."""

from __future__ import annotations

import math
from array import array
from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable, Literal, Mapping, Sequence

from .reduced import (
    WINDOW_CONSTRUCTIONS,
    Construction,
    PreparedCandidates,
    State,
    Widths,
    _integer,
    initial_state,
    transition,
    transition_calls,
)


@dataclass(frozen=True)
class WindowTable:
    prepared: PreparedCandidates
    construction: Construction
    binding: str
    widths: Widths
    t: int
    k_values: tuple[int, ...]
    indices: int
    states: array
    histories: array
    logical_transitions: int
    physical_transitions: int
    logical_transition_primitive_calls: int
    physical_transition_primitive_calls: int

    def position(self, candidate_position: int, index: int) -> int:
        _integer("candidate position", candidate_position, 0, len(self.prepared.candidates) - 1)
        _integer("index", index, 0, self.indices - 1)
        return candidate_position * self.indices + index

    def persistent(self, position: int) -> int:
        return (
            self.prepared.fixed_binding
            if self.binding == "fixed"
            else self.prepared.derived_bindings[position]
        )


def build_window_tables(
    prepared: PreparedCandidates,
    *,
    n: int,
    binding: Literal["fixed", "derived"],
    k_values: tuple[int, ...],
    t: int = 2,
    constructions: tuple[Construction, ...] = WINDOW_CONSTRUCTIONS,
) -> dict[str, WindowTable]:
    """One maximal trace per candidate/dynamic; k only selects a window."""
    if binding not in ("fixed", "derived"):
        raise ValueError("binding must be fixed or derived")
    widths = Widths(n, n, 16)
    _integer("t", t, 1, 32)
    if not k_values or len(set(k_values)) != len(k_values):
        raise ValueError("k values must be nonempty and distinct")
    for k in k_values:
        _integer("k", k, 1, 4)
        if n * k > 16:
            raise ValueError("W windows are bounded to 16 visible bits")
    if (
        not constructions
        or len(set(constructions)) != len(constructions)
        or any(construction not in WINDOW_CONSTRUCTIONS for construction in constructions)
    ):
        raise ValueError("invalid or duplicate window constructions")
    transitions = t + max(k_values) - 1
    indices = transitions + 1
    bindings = (
        [prepared.fixed_binding] * len(prepared.candidates)
        if binding == "fixed"
        else prepared.derived_bindings
    )
    initial = [
        initial_state(prepared.context, widths, persistent, candidate)
        for persistent, candidate in zip(bindings, prepared.candidates, strict=True)
    ]
    result: dict[str, WindowTable] = {}
    for construction in constructions:
        states, histories = array("H"), array("H")
        # Cache is scoped to exactly C/widths/dynamic for this block, then discarded.
        cache: dict[tuple[int, int, int, int], State] = {}
        misses = 0
        for persistent, start in zip(bindings, initial, strict=True):
            state = start if construction != "BindingOnly" else State(start.visible, 0)
            states.append(state.visible)
            histories.append(state.hidden)
            for index in range(transitions):
                key = (index, persistent, state.visible, state.hidden)
                if key not in cache:
                    cache[key] = transition(
                        construction, prepared.context, widths, index, persistent, state
                    )
                    misses += 1
                state = cache[key]
                states.append(state.visible)
                histories.append(state.hidden)
        logical = len(prepared.candidates) * transitions
        calls = transition_calls(construction)
        result[construction] = WindowTable(
            prepared,
            construction,
            binding,
            widths,
            t,
            k_values,
            indices,
            states,
            histories,
            logical,
            misses,
            logical * calls,
            misses * calls,
        )
    return result


def window_codes(table: WindowTable, k: int, *, with_anchor: bool = False) -> array:
    if k not in table.k_values:
        raise ValueError("window length is not part of this table")
    values = array("I" if with_anchor else "H")
    for position in range(len(table.prepared.candidates)):
        value = table.prepared.anchors[position] if with_anchor else 0
        for index in range(table.t, table.t + k):
            value = (value << table.widths.n) | table.states[table.position(position, index)]
        values.append(value)
    return values


def xof_codes(prepared: PreparedCandidates, bits: int, *, with_anchor: bool = False) -> array:
    _integer("XOF prefix bits", bits, 1, 16)
    return array(
        "I" if with_anchor else "H",
        (
            ((anchor << bits) if with_anchor else 0) | (value >> (16 - bits))
            for anchor, value in zip(prepared.anchors, prepared.xof16, strict=True)
        ),
    )


def _pairs(values: Iterable[object]) -> int:
    return sum(count * (count - 1) // 2 for count in Counter(values).values())


def crossing_counts(table: WindowTable, index: int) -> dict[str, int | None]:
    _integer("index", index, 0, table.indices - 1)
    rows = []
    for position in range(len(table.prepared.candidates)):
        offset = table.position(position, index)
        rows.append(
            (table.persistent(position), table.states[offset], table.histories[offset], offset)
        )
    visible_pairs = _pairs((p, s) for p, s, _h, _offset in rows)
    full_pairs = _pairs((p, s, h) for p, s, h, _offset in rows)
    persisted = joined = None
    if index + 1 < table.indices:
        persisted = _pairs((p, s, table.states[o + 1]) for p, s, _h, o in rows) - _pairs(
            (p, s, h, table.states[o + 1]) for p, s, h, o in rows
        )
        joined = _pairs(
            (p, s, table.histories[o + 1], table.states[o + 1]) for p, s, _h, o in rows
        ) - _pairs((p, s, h, table.histories[o + 1], table.states[o + 1]) for p, s, h, o in rows)
    return {
        "visible_same_binding_pairs": visible_pairs,
        "full_same_binding_pairs": full_pairs,
        "distinct_history_crossing_pairs": visible_pairs - full_pairs,
        "crossing_next_visible_matches": persisted,
        "crossing_next_full_matches": joined,
    }


def finite_second_preimage_survival(values: Sequence[object], q: int) -> Fraction:
    """Exact P(no alternative in q draws), uniformly chosen target/order."""
    size = len(values)
    if not size:
        raise ValueError("finite-domain survival requires a nonempty domain")
    _integer("q", q, 0, size - 1)
    sizes = Counter(Counter(values).values())
    denominator = size * math.comb(size - 1, q)
    numerator = sum(
        classes * multiplicity * math.comb(size - multiplicity, q)
        for multiplicity, classes in sizes.items()
        if q <= size - multiplicity
    )
    return Fraction(numerator, denominator)


def first_match_search(values: Sequence[object], permutation: Sequence[int]) -> dict[str, object]:
    if not values:
        raise ValueError("a search requires a nonempty candidate domain")
    if (
        len(permutation) != len(values)
        or any(
            isinstance(position, bool) or not isinstance(position, int) for position in permutation
        )
        or set(permutation) != set(range(len(values)))
    ):
        raise ValueError("search order must be an exact permutation of candidate positions")
    seen: dict[object, int] = {}
    for evaluated, position in enumerate(permutation, 1):
        value = values[position]
        if value in seen:
            return {
                "status": "completed",
                "evaluated_candidates": evaluated,
                "matching_positions": (seen[value], position),
            }
        seen[value] = position
    return {"status": "no-match", "evaluated_candidates": len(values), "matching_positions": None}


def permuted_searches(
    series: Mapping[str, Sequence[object]],
    permutations: Sequence[Sequence[int]],
) -> list[dict[str, object]]:
    """Apply the very same frozen orders to every treatment, without hashes."""
    if not series or len({len(values) for values in series.values()}) != 1:
        raise ValueError("search series must share a nonempty candidate domain")
    return [
        {"series": name, "permutation_index": index, **first_match_search(values, permutation)}
        for index, permutation in enumerate(permutations)
        for name, values in series.items()
    ]


def build_window_block(
    prepared: PreparedCandidates,
    *,
    permutations: Sequence[Sequence[int]] | None = None,
) -> dict[str, object]:
    """The five W rows / fifteen dynamics, sharing one prepared input block.

    Candidate count and permutations are provided by the caller. A small input
    fixture is not a completed confirmatory block; coverage is a runner gate.
    """
    tables = {}
    rows: tuple[tuple[Literal["fixed", "derived"], int, tuple[int, ...]], ...] = (
        ("fixed", 4, (1, 2, 3, 4)),
        ("fixed", 8, (1, 2)),
        ("fixed", 16, (1,)),
        ("derived", 4, (1, 2, 3, 4)),
        ("derived", 8, (1, 2)),
    )
    for binding, n, k_values in rows:
        for construction, table in build_window_tables(
            prepared,
            n=n,
            binding=binding,
            k_values=k_values,
        ).items():
            tables[f"{binding}/{n}/{construction}"] = table
    series = {}
    for n, k in ((4, 4), (8, 2)):
        for construction in WINDOW_CONSTRUCTIONS:
            series[f"fixed/{n}/{k}/{construction}"] = window_codes(
                tables[f"fixed/{n}/{construction}"], k
            )
        # Two labels deliberately reference the same array, never two XOF draws.
        series[f"XOF16/for-{n}x{k}"] = prepared.xof16
    for construction in WINDOW_CONSTRUCTIONS:
        series[f"derived/anchor+4x3/{construction}"] = window_codes(
            tables[f"derived/4/{construction}"],
            3,
            with_anchor=True,
        )
    series["anchor-only"] = prepared.anchors
    series["anchor+XOF12"] = xof_codes(prepared, 12, with_anchor=True)
    return {
        "tables": tables,
        "search_series": series,
        "searches": permuted_searches(series, permutations) if permutations is not None else None,
        "logical_transitions": sum(table.logical_transitions for table in tables.values()),
        "physical_transitions": sum(table.physical_transitions for table in tables.values()),
        "logical_transition_primitive_calls": sum(
            table.logical_transition_primitive_calls for table in tables.values()
        ),
        "physical_transition_primitive_calls": sum(
            table.physical_transition_primitive_calls for table in tables.values()
        ),
    }
