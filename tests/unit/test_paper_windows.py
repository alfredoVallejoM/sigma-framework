from __future__ import annotations

import itertools
from array import array
from dataclasses import replace
from fractions import Fraction

import pytest

from experiments.reduced import State, class_summary, initial_state, prepare_candidates, transition
from experiments.windows import (
    build_window_block,
    build_window_tables,
    crossing_counts,
    finite_second_preimage_survival,
    first_match_search,
    permuted_searches,
    window_codes,
    xof_codes,
)

C = bytes(range(32))


def test_maximal_trace_and_memoization_match_uncached_reproduction() -> None:
    prepared = prepare_candidates(C, range(16))
    tables = build_window_tables(prepared, n=2, binding="fixed", k_values=(1, 2, 3, 4))
    for construction, table in tables.items():
        assert table.logical_transitions == 16 * 5
        assert table.physical_transitions <= table.logical_transitions
        assert table.physical_transitions < table.logical_transitions
        for position, candidate in enumerate(prepared.candidates):
            state = initial_state(C, table.widths, prepared.fixed_binding, candidate)
            if construction == "BindingOnly":
                state = State(state.visible, 0)
            expected_states, expected_histories = [state.visible], [state.hidden]
            for index in range(5):
                state = transition(
                    construction, C, table.widths, index, prepared.fixed_binding, state
                )
                expected_states.append(state.visible)
                expected_histories.append(state.hidden)
            offset = position * table.indices
            assert list(table.states[offset : offset + table.indices]) == expected_states
            assert list(table.histories[offset : offset + table.indices]) == expected_histories
        short = build_window_tables(
            prepared, n=2, binding="fixed", k_values=(1,), constructions=(construction,)
        )[construction]
        assert window_codes(short, 1) == window_codes(table, 1)


def test_prefix_windows_refine_classes_and_anchor_xof_share_inputs() -> None:
    prepared = prepare_candidates(C, range(24))
    tables = build_window_tables(prepared, n=4, binding="derived", k_values=(1, 2, 3, 4))
    for table in tables.values():
        counts = [class_summary(window_codes(table, k))["collision_pairs"] for k in (1, 2, 3, 4)]
        assert counts == sorted(counts, reverse=True)
        for k in (1, 2, 3):
            raw, anchored = window_codes(table, k), window_codes(table, k, with_anchor=True)
            assert (
                class_summary(anchored)["collision_pairs"] <= class_summary(raw)["collision_pairs"]
            )
            assert [value >> (4 * k) for value in anchored] == list(prepared.anchors)
    for bits in (4, 8, 12, 16):
        assert list(xof_codes(prepared, bits)) == [value >> (16 - bits) for value in prepared.xof16]
        assert [value >> bits for value in xof_codes(prepared, bits, with_anchor=True)] == list(
            prepared.anchors
        )


def test_class_and_crossing_counts_match_exhaustive_pair_enumeration() -> None:
    prepared = prepare_candidates(C, range(32))
    table = build_window_tables(prepared, n=2, binding="derived", k_values=(1, 2))[
        "HistoryFeedback"
    ]
    # Pair enumeration belongs only in this tiny independent fixture.
    for index in range(table.indices):
        visible = full = crossing = persisted = joined = 0
        for left, right in itertools.combinations(range(32), 2):
            a, b = table.position(left, index), table.position(right, index)
            if (
                table.persistent(left) != table.persistent(right)
                or table.states[a] != table.states[b]
            ):
                continue
            visible += 1
            if table.histories[a] == table.histories[b]:
                full += 1
            else:
                crossing += 1
                if index + 1 < table.indices:
                    persisted += table.states[a + 1] == table.states[b + 1]
                    joined += (table.states[a + 1], table.histories[a + 1]) == (
                        table.states[b + 1],
                        table.histories[b + 1],
                    )
        assert crossing_counts(table, index) == {
            "visible_same_binding_pairs": visible,
            "full_same_binding_pairs": full,
            "distinct_history_crossing_pairs": crossing,
            "crossing_next_visible_matches": persisted if index + 1 < table.indices else None,
            "crossing_next_full_matches": joined if index + 1 < table.indices else None,
        }
    assert class_summary([1, 1, 1, 2, 2, 3])["collision_pairs"] == 4
    assert class_summary([])["collision_probability"] is None


def test_crossings_with_real_exposure_exclude_different_bindings() -> None:
    prepared = prepare_candidates(C, range(4))
    table = build_window_tables(prepared, n=2, binding="derived", k_values=(1,))["HistoryFeedback"]
    # Saved-array arithmetic fixture: two distinct-H crossings, one full join;
    # fourth candidate has the same dynamic values under a different P.
    table = replace(
        table,
        prepared=replace(prepared, derived_bindings=array("H", [7, 7, 7, 9])),
        indices=2,
        states=array("H", [1, 2, 1, 2, 1, 2, 1, 2]),
        histories=array("H", [0, 1, 1, 1, 1, 2, 0, 1]),
    )
    assert crossing_counts(table, 0) == {
        "visible_same_binding_pairs": 3,
        "full_same_binding_pairs": 1,
        "distinct_history_crossing_pairs": 2,
        "crossing_next_visible_matches": 2,
        "crossing_next_full_matches": 1,
    }


def test_complete_w_row_recipe_shares_xof_and_exact_operation_counts() -> None:
    prepared = prepare_candidates(C, range(8))
    block = build_window_block(prepared, permutations=(tuple(range(8)), tuple(reversed(range(8)))))
    assert len(block["tables"]) == 15
    assert len(block["search_series"]) == 13
    assert len(block["searches"]) == 26
    assert block["logical_transitions"] == 8 * 54
    assert block["logical_transition_primitive_calls"] == 8 * 72
    assert block["search_series"]["XOF16/for-4x4"] is block["search_series"]["XOF16/for-8x2"]
    assert 40 * 4096 * 54 == 8847360
    assert 40 * 4096 * 72 == 11796480


def test_finite_survival_matches_all_targets_and_without_replacement_orders() -> None:
    values = (0, 0, 1, 2)
    for q in range(4):
        trials = survived = 0
        for target in range(4):
            for order in itertools.permutations(
                position for position in range(4) if position != target
            ):
                trials += 1
                survived += all(values[position] != values[target] for position in order[:q])
        assert finite_second_preimage_survival(values, q) == Fraction(survived, trials)
    assert finite_second_preimage_survival(values, 3) == Fraction(1, 2)
    assert finite_second_preimage_survival((0, 1, 2), 2) == 1
    assert finite_second_preimage_survival((0, 0, 0), 1) == 0
    with pytest.raises(ValueError):
        finite_second_preimage_survival(values, 4)


def test_permutations_search_existing_tables_and_preserve_no_match() -> None:
    values = (0, 0, 1, 2)
    assert first_match_search(values, (2, 3, 0, 1)) == {
        "status": "completed",
        "evaluated_candidates": 4,
        "matching_positions": (0, 1),
    }
    orders = ((0, 1, 2, 3), (3, 2, 1, 0))
    rows = permuted_searches(
        {"window": values, "XOF16-a": values, "XOF16-b": values, "unique": (0, 1, 2, 3)}, orders
    )
    assert len(rows) == 8
    for index in range(2):
        selected = {row["series"]: row for row in rows if row["permutation_index"] == index}
        assert (
            selected["XOF16-a"]["evaluated_candidates"]
            == selected["XOF16-b"]["evaluated_candidates"]
        )
        assert selected["unique"]["status"] == "no-match"
    with pytest.raises(ValueError):
        first_match_search(values, (0, 0, 2, 3))
    with pytest.raises(ValueError):
        first_match_search((), ())


def test_invalid_domains_and_table_shapes_fail_before_evaluation() -> None:
    with pytest.raises(ValueError):
        prepare_candidates(C, (1, 1))
    with pytest.raises(ValueError):
        prepare_candidates(C[:-1], (1,))
    prepared = prepare_candidates(C, (1, 2))
    with pytest.raises(ValueError):
        build_window_tables(prepared, n=8, binding="fixed", k_values=(3,))
