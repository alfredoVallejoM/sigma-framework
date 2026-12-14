"""Synthetic design fixtures, not acquisition or timing evidence."""

import copy
import hashlib
from array import array
from types import SimpleNamespace

import pytest

from experiments import adaptivity
from sigma import Context, Suite
from sigma.binding import HistoryCommitment, PersistentBinding, RoundBinding
from sigma.instrumentation import count_primitives
from sigma.layout.history import derive_history_layout, place_round_binding
from sigma.spec.ids import DomainId


def test_a1_counts_all_cells_and_retains_reusable_preparations(monkeypatch):
    with count_primitives() as counters:
        record = adaptivity.a1_block(b"a" * 32, Suite.WIDE, messages=3)
    assert len(record["joint_counts"]) == 93
    assert sum(record["joint_counts"].values()) == 3
    assert not any(row.domain is DomainId.INIT_FRAME for row in counters.counts)
    assert sum(row.calls for row in counters.counts if row.domain is DomainId.ANCHOR_BRANCH) == 12
    monkeypatch.setattr(
        adaptivity, "prepare", lambda *a, **k: pytest.fail("A2 repeated preparation")
    )
    result = adaptivity.a2_block(record)
    assert result["preparation_repeated"] is False
    assert result["baseline_total_wall_ns"] > 0
    assert len(result["continuations"]) <= 2
    for index, continuation in result["continuations"].items():
        retained = record["preparations"][int(index)]
        assert (continuation["t"], continuation["k"]) == (retained["t"], retained["k"])
    broken = copy.deepcopy(record)
    broken["preparations"][0]["binding_hex"] = "00"
    with pytest.raises(ValueError):
        adaptivity.a2_block(broken)
    broken = copy.deepcopy(record)
    broken["preparations"][0]["source_sha256"] = "00" * 32
    with pytest.raises(ValueError, match="fingerprint"):
        adaptivity.a2_block(broken)


@pytest.mark.parametrize(
    "r_values,selected,examined,count",
    [([9, 8, 7], None, 3, 1), ([5, 6, 9], 0, 1, 1), ([9, 6, 5], 1, 2, 2)],
)
def test_a2_first_candidate_censoring_and_shared_baseline(
    monkeypatch, r_values, selected, examined, count
):
    rows = [
        {
            "index": i,
            "t": r - 1,
            "k": 2,
            "r": r,
            "preparation_wall_ns": 10 + i,
            "preparation_cpu_ns": 5 + i,
        }
        for i, r in enumerate(r_values)
    ]
    record = {"seed_hex": (b"s" * 32).hex(), "preparations": rows}
    preparations = [
        SimpleNamespace(
            index=i, parameters=SimpleNamespace(target_round=row["t"], state_count=row["k"])
        )
        for i, row in enumerate(rows)
    ]
    monkeypatch.setattr(
        adaptivity, "_load_preparation", lambda rec, i: (preparations[i], bytes([i]))
    )
    monkeypatch.setattr(
        adaptivity,
        "continue_prepared",
        lambda prep, source: {"canonical": True, "wire": bytes([prep.index])},
    )
    result = adaptivity.a2_block(record)
    assert result["selected_index"] == selected
    assert result["examined_candidates"] == examined
    assert result["screening_wall_ns"] == sum(row["preparation_wall_ns"] for row in rows[:examined])
    assert len(result["continuations"]) == count
    assert result["baseline_continuation_reused"] == (selected == 0)
    assert (result["status"] == "censored") == (selected is None)
    assert (result["selected_over_unscreened_wall_ratio"] is None) == (selected is None)
    continued = {0} if selected in {0, None} else {0, selected}
    assert set(result["continuations"]) == {str(index) for index in continued}
    for index in continued:
        continuation = result["continuations"][str(index)]
        assert (continuation["t"], continuation["k"]) == (rows[index]["t"], rows[index]["k"])
    from experiments.runner import _depths

    assert sorted(_depths(result)) == sorted(rows[index]["r"] for index in continued)


def test_a3_arrays_reconstruct_shared_values_and_all_three_frames():
    record = adaptivity.a3_block(b"l" * 32, 3, 4)
    arrays = record["arrays"]
    assert arrays["histories"]["shape"] == [4, 64]
    assert arrays["adaptive_slots"]["dtype"] == "<u2"
    context = Context.from_bytes(bytes.fromhex(record["context_hex"]))
    persistent = PersistentBinding.from_bytes(bytes.fromhex(record["binding_hex"]))
    base = bytes.fromhex(record["base_hex"])
    fixed_binding = RoundBinding(
        persistent, HistoryCommitment(2, bytes.fromhex(record["fixed_history_hex"]))
    )
    fixed_plan = derive_history_layout(context, fixed_binding, round_index=2, base_length=3)
    fixed_frame = place_round_binding(base, fixed_binding, fixed_plan)
    slots = array("H")
    slots.frombytes(arrays["adaptive_slots"]["data"])
    import sys

    if sys.byteorder != "little":
        slots.byteswap()
    for i in range(4):
        history = arrays["histories"]["data"][i * 64 : (i + 1) * 64]
        binding = RoundBinding(persistent, HistoryCommitment(2, history))
        plan = derive_history_layout(context, binding, round_index=2, base_length=3)
        assert list(slots[i * 5 : (i + 1) * 5]) == [
            p.slot for p in sorted(plan.placements, key=lambda p: int(p.field))
        ]
        frames = {
            "Fixed": fixed_frame,
            "ValuesOnly": place_round_binding(base, binding, fixed_plan),
            "Adaptive": place_round_binding(base, binding, plan),
        }
        for name, framed in frames.items():
            assert (
                arrays[f"{name}_frame_sha256"]["data"][i * 32 : (i + 1) * 32]
                == hashlib.sha256(framed).digest()
            )
    assert (
        len(set(arrays["Fixed_frame_sha256"]["data"][i * 32 : (i + 1) * 32] for i in range(4))) == 1
    )
    assert (
        len(set(arrays["ValuesOnly_frame_sha256"]["data"][i * 32 : (i + 1) * 32] for i in range(4)))
        == 4
    )
    with pytest.raises(ValueError, match="shape"):
        adaptivity._typed_array("B", b"ab", (3,))
