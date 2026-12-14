import copy
import hashlib

import pytest

from experiments.dependency import (
    collision_classes,
    component_only,
    d1_block,
    d2_from_pair,
    d3_block,
    d4_block,
    d4_values,
    distance,
)
from experiments.seeds import message_bytes
from sigma import Context
from sigma.binding import HistoryCommitment, PersistentBinding

SEED = bytes(range(32))


def test_distance_uses_full_native_width_and_retains_reconstructible_xor():
    value = distance(b"\x00\xff", b"\x80\x00", keep_difference=True)
    assert value == {"changed_bits": 9, "bits": 16, "normalized": 9 / 16, "difference_hex": "80ff"}
    with pytest.raises(ValueError):
        distance(b"", b"")
    with pytest.raises(ValueError):
        distance(b"a", b"bc")


def test_d1_pairs_all_five_algorithms_and_keeps_raw_state_history_and_branches():
    result = d1_block(SEED, 128, "uniform", 0)
    assert result["counts"] == {
        "input_pairs": 1,
        "algorithm_pairs": 5,
        "evaluations": 10,
        "sigma_evaluations": 6,
        "standard_evaluations": 4,
    }
    assert len(result["pairs"]) == 5
    left = message_bytes(SEED, 128)
    right = bytearray(left)
    bit = result["source_bit"]
    right[bit // 8] ^= 1 << (7 - bit % 8)
    assert sum((a ^ b).bit_count() for a, b in zip(left, right, strict=True)) == 1
    assert result["left_message_sha256"] == hashlib.sha256(left).hexdigest()
    assert result["right_message_sha256"] == hashlib.sha256(right).hexdigest()
    for name in ("Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector"):
        pair = result["pairs"][name]
        for side in ("left_trace", "right_trace"):
            trace = pair[side]
            assert [row["index"] for row in trace["states"]] == list(range(len(trace["states"])))
            assert len(trace["histories"]) == len(trace["states"])
            if name != "Sigma-Wide":
                assert len(trace["branches"]) == len(trace["states"]) - 1
        assert pair["projection"]["bits"] == 512
        assert (
            pair["projection"]["changed_bits"]
            == distance(
                bytes.fromhex(pair["left_endpoint_hex"]), bytes.fromhex(pair["right_endpoint_hex"])
            )["changed_bits"]
        )
        assert d2_from_pair(pair) == pair["derived_D2"]


def test_d2_aligns_absolute_indices_and_reports_unmatched_coverage():
    record = d1_block(SEED, 32, "structured", 0)["pairs"]["Sigma-Wide"]
    changed = copy.deepcopy(record)
    changed["right_trace"]["states"] = changed["right_trace"]["states"][1:]
    result = d2_from_pair(changed)
    assert 0 in result["coverage"]["left_only_indices"]
    assert all(row["index"] > 0 for row in result["state_by_absolute_index"])
    assert result["coverage"]["matched_states"] == min(
        len(changed["left_trace"]["states"]) - 1, len(changed["right_trace"]["states"])
    )


def test_d3_reuses_exact_preselected_state_and_component_only_has_no_hidden_cross_input():
    source = d1_block(SEED, 128, "uniform", 0)
    result = d3_block(source)
    assert result["transitions"] == 10
    trace = source["pairs"]["Sigma-DeepVector"]["left_trace"]
    assert result["state_hex"] == trace["states"][2]["hex"]
    assert result["history_hex"] == trace["histories"][2]["hex"]
    assert result["treatments"]["ComponentOnly"]["off_diagonal_changed_bits_sum"] == 0
    assert len(result["treatments"]["VectorCoupled"]["changed_bits_matrix"]) == 4
    c = Context.from_bytes(bytes.fromhex(result["context_hex"]))
    p = PersistentBinding.from_bytes(bytes.fromhex(result["binding_hex"]))
    h = HistoryCommitment.from_bytes(bytes.fromhex(result["history_hex"]))
    state = bytes.fromhex(result["state_hex"])
    original = component_only(c, p, h, 2, state)
    changed = bytearray(state)
    changed[64] ^= 1
    after = component_only(c, p, h, 2, bytes(changed))
    assert original[0] == after[0] and original[2:] == after[2:]
    with pytest.raises(ValueError, match="first 40"):
        d3_block({**source, "pair_index": 40})


def test_d4_compact_arrays_reproduce_all_classes_and_fixed_metadata_fold():
    record = d4_block(SEED, frames=32)
    assert record == d4_block(SEED, frames=32)
    assert record["counts"]["actual_primitive_calls"] == 32 * 7
    assert record["counts"]["representations"] == 32 * 9
    assert len(record["arrays"]["base_branches"]["data"]) == 128
    for scenario in ("Healthy", "ConstantBranch", "CorrelatedBranches"):
        vectors, scalar, wide = d4_values(record, scenario)
        summaries = record["summaries"][scenario]
        assert collision_classes(vectors) == summaries["VectorOutput"]
        assert collision_classes(scalar) == summaries["ScalarFold"]
        assert collision_classes(wide) == summaries["WideFold"]
        assert summaries["fold_additional_collision_pairs"] >= 0
        assert all(a == b >> 12 for a, b in zip(scalar, wide, strict=True))
        mapping = {}
        for vector, folded in zip(vectors, wide, strict=True):
            assert vector not in mapping or mapping[vector] == folded
            mapping[vector] = folded
        assert summaries["constant_fold_control_collision_pairs"] == 32 * 31 // 2


def test_derived_data_reject_duplicate_indices_and_corrupt_arrays():
    pair = d1_block(SEED, 16, "uniform", 0)["pairs"]["Sigma-Wide"]
    pair["left_trace"]["states"].append(pair["left_trace"]["states"][0])
    with pytest.raises(ValueError, match="indices"):
        d2_from_pair(pair)
    record = d4_block(SEED, frames=2)
    record["arrays"]["Healthy_fold16"]["data"] = b"bad"
    with pytest.raises(ValueError, match="hash"):
        d4_values(record, "Healthy")
