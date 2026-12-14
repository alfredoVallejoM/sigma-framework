"""Concrete truncated primitives for the independently identified paper model.

This module does not implement a public Sigma suite. Byte contracts are fixed
in REDUCED-MODEL.md; context and candidate identities are explicit inputs.
"""

from __future__ import annotations

import hashlib
from array import array
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Literal

from .seeds import frame as _typed_frame

Construction = Literal["HashChain", "BindingOnly", "HistoryFeedback", "HiddenState"]
CONSTRUCTIONS: tuple[Construction, ...] = (
    "HashChain",
    "BindingOnly",
    "HistoryFeedback",
    "HiddenState",
)
WINDOW_CONSTRUCTIONS: tuple[Construction, ...] = ("BindingOnly", "HistoryFeedback", "HiddenState")


def _integer(name: str, value: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if not minimum <= value <= maximum:
        raise ValueError(f"{name} is out of range")
    return value


def context_bytes(context: bytes) -> bytes:
    if not isinstance(context, bytes) or len(context) != 32:
        raise ValueError("a reduced context must be exactly 32 bytes")
    return context


def frame(domain: str, *fields: bytes) -> bytes:
    """E(d; fields), with field count and unsigned 64-bit byte lengths."""
    if not isinstance(domain, str) or not domain.startswith("sigma-reduced/"):
        raise ValueError("domain must be in the sigma-reduced namespace")
    return _typed_frame(domain, *fields)


def truncate_bits(data: bytes, bits: int) -> int:
    """Interpret the first bits, MSB first, as an unsigned integer."""
    if not isinstance(data, bytes):
        raise TypeError("hash output must be bytes")
    _integer("bits", bits, 1, len(data) * 8)
    return int.from_bytes(data, "big") >> (len(data) * 8 - bits)


def encode_bits(value: int, bits: int) -> bytes:
    _integer("bits", bits, 1, 32)
    _integer("value", value, 0, (1 << bits) - 1)
    return value.to_bytes((bits + 7) // 8, "big")


@dataclass(frozen=True)
class Widths:
    n: int
    h: int
    pbits: int = 16

    def __post_init__(self) -> None:
        for name in ("n", "h", "pbits"):
            _integer(name, getattr(self, name), 1, 16)

    def to_bytes(self) -> bytes:
        return b"".join(value.to_bytes(2, "big") for value in (self.n, self.h, self.pbits))


@dataclass(frozen=True)
class State:
    visible: int
    hidden: int


def candidate_bytes(candidate: int) -> bytes:
    return _integer("candidate", candidate, 0, 4095).to_bytes(2, "big")


def fixed_binding(context: bytes, pbits: int = 16) -> int:
    _integer("pbits", pbits, 1, 16)
    payload = frame("sigma-reduced/fixed-binding", context_bytes(context), pbits.to_bytes(2, "big"))
    return truncate_bits(hashlib.sha512(payload).digest(), pbits)


def fixed_state(context: bytes, n: int) -> int:
    _integer("n", n, 1, 16)
    payload = frame("sigma-reduced/fixed-state", context_bytes(context), n.to_bytes(2, "big"))
    return truncate_bits(hashlib.sha512(payload).digest(), n)


def fixed_history(context: bytes, h: int) -> int:
    _integer("h", h, 1, 16)
    payload = frame("sigma-reduced/fixed-history", context_bytes(context), h.to_bytes(2, "big"))
    return truncate_bits(hashlib.sha3_512(payload).digest(), h)


def input_binding(context: bytes, candidate: int) -> tuple[int, int, int]:
    context = context_bytes(context)
    x = candidate_bytes(candidate)
    anchor = truncate_bits(hashlib.sha512(frame("sigma-reduced/anchor", context, x)).digest(), 4)
    joint = truncate_bits(
        hashlib.sha3_512(frame("sigma-reduced/joint", context, x, encode_bits(anchor, 4))).digest(),
        12,
    )
    return anchor, joint, (anchor << 12) | joint


def initial_state(context: bytes, widths: Widths, persistent: int, candidate: int) -> State:
    context = context_bytes(context)
    p = encode_bits(persistent, widths.pbits)
    visible = truncate_bits(
        hashlib.sha512(
            frame("sigma-reduced/init", context, widths.to_bytes(), p, candidate_bytes(candidate))
        ).digest(),
        widths.n,
    )
    hidden = truncate_bits(
        hashlib.sha3_512(
            frame("sigma-reduced/history-seed", context, widths.to_bytes(), p)
        ).digest(),
        widths.h,
    )
    return State(visible, hidden)


def transition(
    construction: Construction,
    context: bytes,
    widths: Widths,
    index: int,
    persistent: int,
    state: State,
) -> State:
    """Both successors consume the old state; candidate IDs never enter here."""
    if construction not in CONSTRUCTIONS:
        raise ValueError("unknown reduced construction")
    context = context_bytes(context)
    i = _integer("index", index, 0, (1 << 64) - 1).to_bytes(8, "big")
    p = encode_bits(persistent, widths.pbits)
    s = encode_bits(state.visible, widths.n)
    h = encode_bits(state.hidden, widths.h)
    if construction == "HiddenState":
        payload = frame("sigma-reduced/hidden-round", context, widths.to_bytes(), i, p, h + s)
        total_bits = widths.n + widths.h
        value = truncate_bits(hashlib.shake_256(payload).digest((total_bits + 7) // 8), total_bits)
        return State(value >> widths.h, value & ((1 << widths.h) - 1))
    if construction == "HashChain":
        p = encode_bits(0, widths.pbits)
    if construction != "HistoryFeedback":
        h = encode_bits(0, widths.h)
    fields = (context, widths.to_bytes(), i, p, s, h)
    visible = truncate_bits(
        hashlib.sha512(frame("sigma-reduced/visible-round", *fields)).digest(), widths.n
    )
    hidden = (
        truncate_bits(
            hashlib.sha3_512(frame("sigma-reduced/history-step", *fields)).digest(), widths.h
        )
        if construction == "HistoryFeedback"
        else 0
    )
    return State(visible, hidden)


def transition_calls(construction: Construction) -> int:
    if construction not in CONSTRUCTIONS:
        raise ValueError("unknown reduced construction")
    return 2 if construction == "HistoryFeedback" else 1


def class_summary(values: Iterable[object]) -> dict[str, object]:
    counts = Counter(values)
    samples = sum(counts.values())
    pairs = sum(count * (count - 1) // 2 for count in counts.values())
    denominator = samples * (samples - 1) // 2
    return {
        "samples": samples,
        "collision_pairs": pairs,
        "pair_denominator": denominator,
        "collision_probability": pairs / denominator if denominator else None,
        "image_size": len(counts),
        "singleton_classes": sum(count == 1 for count in counts.values()),
        "class_size_counts": dict(sorted(Counter(counts.values()).items())),
    }


@dataclass(frozen=True)
class PreparedCandidates:
    context: bytes
    candidates: tuple[int, ...]
    anchors: array
    joints: array
    derived_bindings: array
    xof16: array
    fixed_binding: int


def prepare_candidates(context: bytes, candidates: Iterable[int]) -> PreparedCandidates:
    """Prepare A/J/P/XOF once, independent of dynamics and n/k."""
    context = context_bytes(context)
    ids = tuple(candidates)
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("candidate IDs must be nonempty and unique")
    anchors, joints, bindings, xof = (array("H") for _ in range(4))
    for candidate in ids:
        anchor, joint, persistent = input_binding(context, candidate)
        anchors.append(anchor)
        joints.append(joint)
        bindings.append(persistent)
        xof.append(
            truncate_bits(
                hashlib.shake_256(
                    frame("sigma-reduced/direct-xof", context, candidate_bytes(candidate))
                ).digest(2),
                16,
            )
        )
    return PreparedCandidates(context, ids, anchors, joints, bindings, xof, fixed_binding(context))
