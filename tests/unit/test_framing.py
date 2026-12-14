from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from sigma.binding import prepare_input
from sigma.layout import derive_layout
from sigma.rounds.framing import (
    InitFrame,
)
from sigma.sources import BytesSource, CanonicalSource
from sigma.spec.context import Context
from sigma.spec.ids import LayoutKind, Suite


def _context() -> Context:
    return Context.for_suite(
        Suite.WIDE,
        salt=b"R6-salt",
        challenge=b"R6-challenge",
        application_context=b"tests/v3/framing",
    )


def _prepared(message: bytes = b"frame-message"):
    context = _context()
    prepared = prepare_input(context, BytesSource(message))
    return context, prepared


class ChunkedSource(CanonicalSource):
    def __init__(self, data: bytes) -> None:
        self.data = data

    @property
    def byte_length(self) -> int:
        return len(self.data)

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        for offset in range(0, len(self.data), 2):
            yield self.data[offset : offset + 2]


def test_init_frame_is_streaming_and_chunk_invariant() -> None:
    message = b"chunk-invariant-init"
    context, prepared = _prepared(message)
    binding = prepared.binding
    layout = derive_layout(
        context,
        binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=len(message),
    )

    contiguous = InitFrame(context, prepared, layout, BytesSource(message))
    chunked = InitFrame(context, prepared, layout, ChunkedSource(message))
    assert contiguous.to_bytes() == chunked.to_bytes()
    assert len(contiguous.to_bytes()) == contiguous.encoded_length


def test_init_frame_rejects_source_or_layout_substitution() -> None:
    message = b"prepared source identity"
    context, prepared = _prepared(message)
    layout = derive_layout(
        context,
        prepared.binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=len(message),
    )
    with pytest.raises(ValueError, match="layout length does not match source"):
        InitFrame(context, prepared, layout, BytesSource(message + b"!"))

    # Equal length does not make an unrelated replay consistent with preparation.
    substituted = bytes((message[0] ^ 1,)) + message[1:]
    frame = InitFrame(context, prepared, layout, BytesSource(substituted))
    with pytest.raises(ValueError, match="content does not match prepared binding"):
        frame.to_bytes()

    placements = (
        replace(layout.placements[0], slot=(layout.placements[0].slot + 1) % (len(message) + 1)),
        *layout.placements[1:],
    )
    changed_layout = replace(
        layout, placements=tuple(sorted(placements, key=lambda item: (item.slot, int(item.field))))
    )
    with pytest.raises(ValueError, match="not canonical"):
        InitFrame(context, prepared, changed_layout, BytesSource(message))


def test_init_frame_materialization_limit_keeps_streaming_available(monkeypatch) -> None:
    message = b"streaming remains available"
    context, prepared = _prepared(message)
    layout = derive_layout(
        context,
        prepared.binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=len(message),
    )
    frame = InitFrame(context, prepared, layout, BytesSource(message))
    expected = frame.to_bytes()
    monkeypatch.setattr("sigma.rounds.framing.MAX_MATERIALIZED_FRAME", len(expected) - 1)
    with pytest.raises(ValueError, match="too large to materialize"):
        frame.to_bytes()

    class Sink:
        def __init__(self) -> None:
            self.chunks: list[bytes] = []

        def update(self, data: bytes) -> None:
            self.chunks.append(data)

    sink = Sink()
    frame.write_to(sink)
    assert b"".join(sink.chunks) == expected
