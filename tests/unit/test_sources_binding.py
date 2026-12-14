from __future__ import annotations

import io
from collections.abc import Iterator

import pytest

from sigma.binding import prepare_binding
from sigma.sources import (
    BytesSource,
    CanonicalSource,
    SourceChangedError,
    SourceClosedError,
    SourceLimitError,
    SpoolingStreamSource,
    StableFileSource,
)
from sigma.spec.context import Context
from sigma.spec.ids import Suite


def reference_context() -> Context:
    return Context.for_suite(
        Suite.WIDE,
        salt=b"R3-salt",
        challenge=b"R3-challenge",
        application_context=b"tests/v3/sources",
    )


class RecordingSource(CanonicalSource):
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.replays = 0

    @property
    def byte_length(self) -> int:
        return len(self.data)

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        self.replays += 1
        for offset in range(0, len(self.data), 3):
            yield self.data[offset : offset + 3]


class RecordingSink:
    def __init__(self) -> None:
        self.data = bytearray()

    def update(self, data: bytes) -> None:
        self.data.extend(data)


def test_binding_is_identical_for_bytes_file_and_stream(tmp_path) -> None:
    payload = bytes(range(256)) * 17 + b"canonical-tail"
    path = tmp_path / "input.bin"
    path.write_bytes(payload)

    expected = prepare_binding(reference_context(), BytesSource(payload))
    from_file = prepare_binding(reference_context(), StableFileSource(path))
    with SpoolingStreamSource(
        io.BytesIO(payload), max_memory_bytes=31, max_spool_bytes=len(payload)
    ) as stream_source:
        assert stream_source.rolled_to_disk
        from_stream = prepare_binding(reference_context(), stream_source)

    assert from_file == expected == from_stream
    assert expected.anchor.message_length == expected.cardinality.byte_length == len(payload)


def test_preparation_uses_two_replays_and_can_share_second_pass() -> None:
    payload = b"two-pass-message"
    source = RecordingSource(payload)
    sink = RecordingSink()

    binding = prepare_binding(reference_context(), source, second_pass_sink=sink)

    assert source.replays == 2
    assert bytes(sink.data) == payload
    assert binding.anchor.message_length == binding.cardinality.byte_length
    assert binding == prepare_binding(reference_context(), BytesSource(payload))


def test_failed_second_pass_sink_aborts_and_its_state_is_not_transactional() -> None:
    source = RecordingSource(b"observer-failure")

    class FailingSink(RecordingSink):
        def update(self, data: bytes) -> None:
            super().update(data)
            raise OSError("sink failed")

    sink = FailingSink()
    with pytest.raises(OSError, match="sink failed"):
        prepare_binding(reference_context(), source, second_pass_sink=sink)
    assert source.replays == 2
    assert sink.data  # Caller must discard this partial state after the exception.


def test_stable_file_detects_mutation_between_replays(tmp_path) -> None:
    path = tmp_path / "mutable.bin"
    path.write_bytes(b"first")
    source = StableFileSource(path)
    assert b"".join(source.iter_chunks(2)) == b"first"

    path.write_bytes(b"other")
    with pytest.raises(SourceChangedError, match="changed"):
        b"".join(source.iter_chunks(2))

    replacement = tmp_path / "removed.bin"
    replacement.write_bytes(b"present")
    removed_source = StableFileSource(replacement)
    replacement.unlink()
    with pytest.raises(SourceChangedError, match="unavailable"):
        b"".join(removed_source.iter_chunks(2))


def test_stable_file_detects_mutation_during_preparation(tmp_path) -> None:
    path = tmp_path / "mutated-during-read.bin"
    path.write_bytes(b"original")

    class MutatingSink:
        def update(self, data: bytes) -> None:
            path.write_bytes(b"modified")

    with pytest.raises(SourceChangedError, match="changed"):
        prepare_binding(
            reference_context(),
            StableFileSource(path),
            second_pass_sink=MutatingSink(),
        )


def test_spool_is_bounded_and_cleaned_up(tmp_path) -> None:
    payload = b"x" * 4096
    source = SpoolingStreamSource(
        io.BytesIO(payload),
        max_memory_bytes=32,
        max_spool_bytes=len(payload),
        read_size=17,
        temp_dir=tmp_path,
    )
    assert source.rolled_to_disk
    assert source.byte_length == len(payload)
    assert b"".join(source.iter_chunks(19)) == payload
    source.close()
    assert source.closed
    assert not list(tmp_path.iterdir())

    class OversizedRead(io.BytesIO):
        def read(self, size: int | None = -1) -> bytes:
            return super().read(-1 if size is None else size + 1)

    with pytest.raises(SourceLimitError, match="read_size"):
        SpoolingStreamSource(
            OversizedRead(b"0123456789"),
            max_memory_bytes=16,
            max_spool_bytes=100,
            read_size=4,
            temp_dir=tmp_path,
        )
    assert not list(tmp_path.iterdir())
    with pytest.raises(SourceClosedError):
        list(source.iter_chunks(1))

    with pytest.raises(SourceLimitError, match="max_spool_bytes"):
        SpoolingStreamSource(
            io.BytesIO(payload),
            max_memory_bytes=16,
            max_spool_bytes=100,
            read_size=17,
            temp_dir=tmp_path,
        )
    assert not list(tmp_path.iterdir())


def test_empty_sources_and_declared_cardinality_mismatch() -> None:
    empty = prepare_binding(reference_context(), BytesSource(b""))
    assert empty.cardinality.byte_length == 0

    class ShortSource(CanonicalSource):
        @property
        def byte_length(self) -> int:
            return 2

        def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
            yield b"x"

    with pytest.raises(SourceChangedError, match="cardinality"):
        prepare_binding(reference_context(), ShortSource())


def test_preparation_rejects_changed_custom_source() -> None:
    class ChangingContentSource(CanonicalSource):
        def __init__(self) -> None:
            self.replay = 0

        @property
        def byte_length(self) -> int:
            return 4

        def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
            self.replay += 1
            yield b"AAAA" if self.replay == 1 else b"BBBB"

    with pytest.raises(SourceChangedError, match="content"):
        prepare_binding(reference_context(), ChangingContentSource())

    class ChangingLengthSource(CanonicalSource):
        def __init__(self) -> None:
            self.length = 3

        @property
        def byte_length(self) -> int:
            self.length += 1
            return self.length

        def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
            yield b"x" * self.byte_length

    with pytest.raises(SourceChangedError, match="cardinality"):
        prepare_binding(reference_context(), ChangingLengthSource())

    class OversizedChunkSource(CanonicalSource):
        @property
        def byte_length(self) -> int:
            return (1 << 20) + 1

        def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
            yield b"x" * (chunk_size + 1)

    with pytest.raises(SourceChangedError, match="chunk_size"):
        prepare_binding(reference_context(), OversizedChunkSource())

    class EmptyChunkSource(CanonicalSource):
        @property
        def byte_length(self) -> int:
            return 1

        def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
            yield b""
            yield b"x"

    with pytest.raises(SourceChangedError, match="empty chunk"):
        prepare_binding(reference_context(), EmptyChunkSource())


def test_prepare_anchor_is_the_same_single_shared_first_pass() -> None:
    from sigma.binding import prepare_anchor, prepare_input
    from sigma.instrumentation import count_primitives
    from sigma.spec.ids import DomainId

    context = reference_context()
    message = b"anchor-only-development-contract"
    with count_primitives() as counters:
        anchor, identity = prepare_anchor(context, BytesSource(message))
    complete = prepare_input(context, BytesSource(message))
    assert anchor == complete.binding.anchor
    assert identity == complete.source_sha256
    assert sum(row.calls for row in counters.counts) == 4
    assert {row.domain for row in counters.counts} == {DomainId.ANCHOR_BRANCH}
