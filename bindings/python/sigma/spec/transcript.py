"""Streaming transcript ownership; framing and failure state belong to Rust."""

from __future__ import annotations

import io
from collections.abc import Iterable
from typing import Protocol

from sigma import _native
from sigma.spec.ids import DomainId

TRANSCRIPT_MAGIC = b"SIGMA3TR"
TRANSCRIPT_VERSION = 3
MAX_TRANSCRIPT_FIELD_LENGTH = (1 << 64) - 1


class TranscriptSink(Protocol):
    def update(self, data: bytes) -> None: ...


class TranscriptWriter:
    def __init__(self, sink: TranscriptSink, domain: DomainId) -> None:
        if not isinstance(domain, DomainId):
            raise TypeError("domain must be DomainId")
        if not callable(getattr(sink, "update", None)):
            raise TypeError("sink must provide update(bytes)")
        self._sink = sink
        self._state = _native.CallbackState()
        state = self._state

        @_native.WRITE
        def write(user, data, length):
            try:
                sink.update(_native.C.string_at(data, length))
                return _native.OK
            except BaseException as error:
                return state.retain(error)

        self._owner = _native.create('transcript', 'sigma_py_v1_transcript_new',
            int(domain), write, None, callbacks=(self._state,), keepalive=(write, sink),
            free=_native.fn('sigma_py_v1_transcript_free'))

    def write_field(self, tag: int, length: int, chunks: Iterable[bytes]) -> None:
        last_tag = _native.U16()
        _native.call('sigma_py_v1_transcript_info', self._owner, _native.C.byref(last_tag))
        if isinstance(tag, bool) or not isinstance(tag, int) or not last_tag.value < tag <= 0xffff:
            raise ValueError("transcript tags must be unique and strictly increasing")
        if isinstance(length, bool) or not isinstance(length, int):
            raise TypeError("field length must be int")
        if not 0 <= length <= MAX_TRANSCRIPT_FIELD_LENGTH:
            raise ValueError("field length is out of range")
        state = _native.CallbackState()
        iterator, current = None, None

        @_native.NEXT
        def next_chunk(user, data, eof):
            nonlocal iterator, current
            try:
                if iterator is None:
                    iterator = iter(chunks)
                try:
                    value = next(iterator)
                except StopIteration:
                    eof[0] = 1
                    data[0] = _native.BytesArg(None, 0)
                    return _native.OK
                if not isinstance(value, bytes):
                    raise TypeError("transcript chunks must be bytes")
                current = _native.byte_input(value)
                data[0] = _native.BytesArg(_native.C.cast(current, _native.P(_native.U8)), len(value))
                eof[0] = 0
                return _native.OK
            except BaseException as error:
                return state.retain(error)

        _native.call('sigma_py_v1_transcript_field', self._owner, tag, length,
                     next_chunk, None, callbacks=(state, self._state))

    def write_bytes(self, tag: int, value: bytes) -> None:
        if not isinstance(value, bytes):
            raise TypeError("field value must be bytes")
        self.write_field(tag, len(value), (value,))

    def finish(self) -> None:
        _native.call('sigma_py_v1_transcript_finish', self._owner, callbacks=(self._state,))


class _BufferSink:
    def __init__(self) -> None:
        self.buffer = io.BytesIO()

    def update(self, data: bytes) -> None:
        self.buffer.write(data)


def encode_transcript(domain: DomainId, fields: Iterable[tuple[int, bytes]]) -> bytes:
    sink = _BufferSink()
    writer = TranscriptWriter(sink, domain)
    for tag, value in fields:
        writer.write_bytes(tag, value)
    writer.finish()
    return sink.buffer.getvalue()
