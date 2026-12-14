"""Typed, reproducible randomness for the paper; independent of historical RNGs."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from typing import Any

from sigma.spec.context import Context
from sigma.spec.ids import Suite


def paper_context(suite: Suite, context_seed: bytes) -> Context:
    if not isinstance(context_seed, bytes) or len(context_seed) != 32:
        raise ValueError("context seed must contain exactly 256 bits")
    return Context.for_suite(suite, salt=context_seed, application_context=b"Sigma paper study")


def canonical_json(value: Any) -> bytes:
    # Kept from experiments.common; reject non-finite numbers at the trust boundary.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def frame(domain: str, *fields: bytes) -> bytes:
    label = domain.encode("ascii")
    if not label or len(label) >= 1 << 16 or len(fields) >= 1 << 16:
        raise ValueError("invalid frame domain or field count")
    if any(not isinstance(field, bytes) for field in fields):
        raise TypeError("frame fields must be bytes")
    return (
        len(label).to_bytes(2, "big")
        + label
        + len(fields).to_bytes(2, "big")
        + b"".join(len(field).to_bytes(8, "big") + field for field in fields)
    )


def index_bytes(index: int) -> bytes:
    if type(index) is not int or not 0 <= index < 1 << 64:
        raise ValueError("index must be an unsigned 64-bit integer")
    return index.to_bytes(8, "big")


def derive_seed(master: bytes, phase: str, purpose: str, *fields: bytes) -> bytes:
    if not isinstance(master, bytes) or len(master) != 32:
        raise ValueError("master seed must contain exactly 256 bits")
    if phase not in {"pilot", "confirmatory"} or not purpose:
        raise ValueError("explicit pilot/confirmatory phase and purpose required")
    return hashlib.shake_256(
        frame(
            "sigma-paper/seed/v1",
            master,
            phase.encode("ascii"),
            purpose.encode("ascii"),
            *fields,
        )
    ).digest(32)


class SeedStream:
    """4096-byte SHAKE256 pages, each with a typed uint64 page index.

    Paging keeps long streams bounded without repeatedly recomputing XOF prefixes.
    It is part of the frozen RNG contract, independent of consumer read sizes.
    """

    PAGE_BYTES = 4096

    def __init__(self, seed: bytes, purpose: str, *fields: bytes) -> None:
        if not isinstance(seed, bytes) or len(seed) != 32 or not purpose:
            raise ValueError("a 256-bit seed and nonempty purpose are required")
        self._prefix = (seed, purpose.encode("ascii"), *fields)
        frame("sigma-paper/rng/v1", *self._prefix)
        self._page_index = 0
        self._remaining = b""

    def read(self, size: int) -> bytes:
        if type(size) is not int or size < 0:
            raise ValueError("read size must be a nonnegative integer")
        result = bytearray()
        while len(result) < size:
            if not self._remaining:
                self._remaining = hashlib.shake_256(
                    frame(
                        "sigma-paper/rng/v1",
                        *self._prefix,
                        index_bytes(self._page_index),
                    )
                ).digest(self.PAGE_BYTES)
                self._page_index += 1
            take = min(size - len(result), len(self._remaining))
            result.extend(self._remaining[:take])
            self._remaining = self._remaining[take:]
        return bytes(result)

    def randbelow(self, upper: int) -> int:
        if type(upper) is not int or upper <= 0:
            raise ValueError("upper bound must be a positive integer")
        if upper == 1:
            return 0
        width = ((upper - 1).bit_length() + 7) // 8
        space = 1 << (8 * width)
        limit = space - space % upper
        while True:
            value = int.from_bytes(self.read(width), "big")
            if value < limit:
                return value % upper

    def permutation(self, size: int) -> list[int]:
        if type(size) is not int or size < 0:
            raise ValueError("permutation size must be a nonnegative integer")
        values = list(range(size))
        for last in range(size - 1, 0, -1):
            selected = self.randbelow(last + 1)
            values[last], values[selected] = values[selected], values[last]
        return values


def message_chunks(
    seed: bytes,
    size: int,
    *,
    corpus: str = "uniform",
    counter: int = 0,
    chunk_bytes: int = 1 << 20,
) -> Iterator[bytes]:
    """Generate identical messages for paired treatments and all source routes."""
    if type(size) is not int or size < 0 or type(chunk_bytes) is not int or chunk_bytes <= 0:
        raise ValueError("invalid message size or chunk size")
    if corpus not in {"uniform", "structured"}:
        raise ValueError("unknown message corpus")
    stream = SeedStream(seed, "message")
    header = stream.read(16) + index_bytes(counter) if corpus == "structured" else b""
    offset = 0
    while offset < size:
        amount = min(chunk_bytes, size - offset)
        if corpus == "uniform":
            data = stream.read(amount)
        else:
            prefix = header[offset : offset + amount]
            padding_start = max(offset, len(header)) - len(header)
            padding = bytes(
                (0xAA, 0x55)[(padding_start + j) % 2] for j in range(amount - len(prefix))
            )
            data = prefix + padding
        yield data
        offset += amount


def message_bytes(seed: bytes, size: int, *, corpus: str = "uniform", counter: int = 0) -> bytes:
    return b"".join(message_chunks(seed, size, corpus=corpus, counter=counter))
