from __future__ import annotations

import hashlib

import pytest

from experiments.reduced import (
    State,
    Widths,
    candidate_bytes,
    encode_bits,
    frame,
    initial_state,
    input_binding,
    transition,
    truncate_bits,
)
from experiments.trajectory import trajectory_t1, trajectory_t2

C = bytes(range(32))


def _independent_frame(domain: str, *fields: bytes) -> bytes:
    # Independent byte assembly; never call the production framing helper.
    encoded = domain.encode("ascii")
    return (
        len(encoded).to_bytes(2, "big")
        + encoded
        + len(fields).to_bytes(2, "big")
        + b"".join(len(value).to_bytes(8, "big") + value for value in fields)
    )


def test_frame_has_count_uint64_lengths_and_unambiguous_empty_fields() -> None:
    assert frame("sigma-reduced/x", b"", b"\x01") == bytes.fromhex(
        "000f7369676d612d726564756365642f7800020000000000000000000000000000000101"
    )
    assert frame("sigma-reduced/x", b"ab", b"c") != frame("sigma-reduced/x", b"a", b"bc")
    assert frame("sigma-reduced/x", b"") != frame("sigma-reduced/x")
    with pytest.raises(ValueError):
        frame("SIGMA3TR", b"")


def test_msb_truncation_and_padded_integer_encoding() -> None:
    assert truncate_bits(bytes.fromhex("abc0"), 4) == 10
    assert truncate_bits(bytes.fromhex("abc0"), 12) == 0xABC
    assert encode_bits(0xABC, 12) == bytes.fromhex("0abc")
    assert candidate_bytes(4095) == b"\x0f\xff"
    for candidate in (-1, 4096, True):
        with pytest.raises((ValueError, TypeError)):
            candidate_bytes(candidate)
    with pytest.raises(ValueError):
        encode_bits(16, 4)


def test_input_binding_and_init_match_independent_primitives() -> None:
    x = b"\x00\x07"
    a = hashlib.sha512(_independent_frame("sigma-reduced/anchor", C, x)).digest()[0] >> 4
    j = (
        int.from_bytes(
            hashlib.sha3_512(_independent_frame("sigma-reduced/joint", C, x, bytes([a]))).digest()[
                :2
            ],
            "big",
        )
        >> 4
    )
    assert input_binding(C, 7) == (a, j, (a << 12) | j)
    widths = Widths(4, 6, 16)
    p = ((a << 12) | j).to_bytes(2, "big")
    s = (
        hashlib.sha512(
            _independent_frame("sigma-reduced/init", C, b"\x00\x04\x00\x06\x00\x10", p, x)
        ).digest()[0]
        >> 4
    )
    h = (
        hashlib.sha3_512(
            _independent_frame("sigma-reduced/history-seed", C, b"\x00\x04\x00\x06\x00\x10", p)
        ).digest()[0]
        >> 2
    )
    assert initial_state(C, widths, (a << 12) | j, 7) == State(s, h)


def test_successors_use_old_state_and_hidden_xof_split_crosses_byte_boundary() -> None:
    widths = Widths(4, 6, 8)
    state = State(3, 37)
    fields = (C, b"\x00\x04\x00\x06\x00\x08", (2).to_bytes(8, "big"), b"\x17", b"\x03", b"\x25")
    s = hashlib.sha512(_independent_frame("sigma-reduced/visible-round", *fields)).digest()[0] >> 4
    h = hashlib.sha3_512(_independent_frame("sigma-reduced/history-step", *fields)).digest()[0] >> 2
    assert transition("HistoryFeedback", C, widths, 2, 23, state) == State(s, h)
    raw = hashlib.shake_256(
        _independent_frame("sigma-reduced/hidden-round", *fields[:4], b"\x25\x03")
    ).digest(2)
    ten_bits = int.from_bytes(raw, "big") >> 6
    assert transition("HiddenState", C, widths, 2, 23, state) == State(ten_bits >> 6, ten_bits & 63)
    # Baseline histories are intentionally ignored; HashChain also ignores P.
    assert transition("BindingOnly", C, widths, 2, 23, state) == transition(
        "BindingOnly", C, widths, 2, 23, State(3, 0)
    )
    assert transition("HashChain", C, widths, 2, 23, state) == transition(
        "HashChain", C, widths, 2, 0, State(3, 0)
    )


def test_equal_full_conditions_coalesce_without_candidate_tags() -> None:
    widths = Widths(4, 4, 16)
    for construction in ("HistoryFeedback", "HiddenState"):
        left, right = State(3, 5), State(3, 5)
        for index in range(2, 5):
            left = transition(construction, C, widths, index, 17, left)
            right = transition(construction, C, widths, index, 17, right)
            assert left == right


def test_t_blocks_enumerate_interventions_once_and_retain_negative_counts() -> None:
    first = trajectory_t1(C, n=2, history_bits=(1, 2))
    assert first["reachable_trajectories_claimed"] is False
    assert (
        sum(sum(t["evaluations"] for t in cell["treatments"].values()) for cell in first["cells"])
        == 14
    )
    for cell in first["cells"]:
        count = 1 << cell["h"]
        baseline = cell["treatments"]["BindingOnly"]
        assert baseline["evaluations"] == 1
        assert baseline["dynamic_pair_classes"]["samples"] == count
        assert baseline["visible_classes"]["collision_pairs"] == count * (count - 1) // 2
        assert len(cell["treatments"]["HistoryFeedback"]["visible"]) == count
    second = trajectory_t2(C, n=2, h=2, pbits=2)
    assert list(second["bindings"]) == [0, 1, 2, 3]
    assert second["coalescence_across_different_bindings_claimed"] is False
    assert sum(t["evaluations"] for t in second["treatments"].values()) == 9
