"""One/two-pass preparation through native sources and synchronous sinks."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from sigma import _native as n, _values
from sigma.binding.types import Anchor, CardinalityDescriptor, LengthSignature, PersistentBinding
from sigma.crypto.primitives import HashAccumulator
from sigma.sources import CanonicalSource
from sigma.spec.context import Context
from sigma.spec.transcript import TranscriptWriter


class MessageSink(Protocol):
    def update(self, data: bytes) -> None: ...


@dataclass(frozen=True)
class PreparedBinding:
    binding: PersistentBinding
    source_sha256: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.binding, PersistentBinding):
            raise TypeError('binding must be PersistentBinding')
        if not isinstance(self.source_sha256, bytes) or len(self.source_sha256) != 32:
            raise ValueError('source_sha256 must contain exactly 32 bytes')


def derive_length_signature(context: Context, cardinality: CardinalityDescriptor) -> LengthSignature:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(cardinality, CardinalityDescriptor):
        raise TypeError('cardinality must be CardinalityDescriptor')
    return _values.value('LengthSignature', *n.private_call(200,
        blobs=(context.to_bytes(), cardinality.to_bytes())))


def _prepare(context, source, kind, second_pass_sink=None):
    from sigma.sources.canonical import _source_view
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(source, CanonicalSource):
        raise TypeError('source must be CanonicalSource')
    if second_pass_sink is not None and not callable(getattr(second_pass_sink, 'update', None)):
        raise TypeError('second_pass_sink must provide update(bytes)')
    state = n.CallbackState()
    write = n.WRITE()
    if second_pass_sink is not None:
        @n.WRITE
        def write(user, data, length):
            try:
                second_pass_sink.update(n.C.string_at(data, length))
                return n.OK
            except BaseException as error:
                return state.retain(error)
    with n.native_context(context) as ctx, _source_view(source) as (owner, private):
        with n.create('private_response', 'sigma_py_v1_prepare', ctx,
                None if private else owner, owner if private else None, kind,
                write, None, callbacks=(state,), free=n.fn('sigma_py_v1_free')) as response:
            return n.response_values(response)


def prepare_anchor(context: Context, source: CanonicalSource) -> tuple[Anchor, bytes]:
    scalars, blobs = _prepare(context, source, 1)
    return _values.value('Anchor', scalars, blobs[:-1]), blobs[-1]


def prepare_input(context: Context, source: CanonicalSource, *,
        second_pass_sink: MessageSink | None = None) -> PreparedBinding:
    return _values.value('PreparedBinding', *_prepare(context, source, 2, second_pass_sink))


def prepare_binding(context: Context, source: CanonicalSource, *,
        second_pass_sink: MessageSink | None = None) -> PersistentBinding:
    return prepare_input(context, source, second_pass_sink=second_pass_sink).binding


class _FanoutSink:
    def __init__(self, sinks: tuple[HashAccumulator, ...]) -> None:
        self._sinks = sinks

    def update(self, data: bytes) -> None:
        for sink in self._sinks:
            sink.update(data)


def _write_message_transcript(source: CanonicalSource, writer: TranscriptWriter, *,
        tag: int, expected: int, chunk_size: int, observer: MessageSink | None = None) -> bytes:
    from sigma.sources import SourceChangedError
    last_tag = n.U16()
    n.call('sigma_py_v1_transcript_info', writer._owner, n.C.byref(last_tag))
    if isinstance(tag, bool) or not isinstance(tag, int) or not last_tag.value < tag <= 0xffff:
        raise ValueError('transcript tags must be unique and strictly increasing')
    if isinstance(expected, bool) or not isinstance(expected, int):
        raise TypeError('field length must be int')
    if not 0 <= expected <= n.MAX_U64:
        raise ValueError('field length is out of range')
    state = n.CallbackState()
    iterator, current = None, None

    @n.NEXT
    def next_chunk(user, data, eof):
        nonlocal iterator, current
        try:
            if iterator is None:
                iterator = iter(source.iter_chunks(chunk_size))
            try:
                chunk = next(iterator)
            except StopIteration:
                data[0] = n.BytesArg(None, 0)
                eof[0] = 1
                return n.OK
            if not isinstance(chunk, bytes):
                raise TypeError('canonical source chunks must be bytes')
            if not chunk:
                raise SourceChangedError('canonical source yielded an empty chunk')
            if len(chunk) > chunk_size:
                raise SourceChangedError('source chunk exceeds requested chunk_size')
            current = n.byte_input(chunk)
            data[0] = n.BytesArg(n.C.cast(current, n.P(n.U8)), len(chunk))
            eof[0] = 0
            return n.OK
        except BaseException as error:
            return state.retain(error)

    write = n.WRITE()
    if observer is not None:
        @n.WRITE
        def write(user, data, length):
            try:
                observer.update(n.C.string_at(data, length))
                return n.OK
            except BaseException as error:
                return state.retain(error)
    # Borrow the original iterator only after Rust has emitted the field header.
    with n.create('private_response', 'sigma_py_v1_write_message', writer._owner,
            tag, expected, next_chunk, None, write, None, callbacks=(state,),
            free=n.fn('sigma_py_v1_free')) as response:
        return n.response_values(response)[1][0]
