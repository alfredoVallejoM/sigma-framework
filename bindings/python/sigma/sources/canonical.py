"""Bounded replayable sources owned and executed by the native library."""

from __future__ import annotations

import ctypes as C
import os
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import BinaryIO

from sigma import _native as n

MAX_U64 = (1 << 64) - 1
DEFAULT_CHUNK_SIZE = 1 << 20
DEFAULT_MAX_MEMORY_BYTES = 1 << 20
DEFAULT_MAX_SPOOL_BYTES = 1 << 30
MAX_SOURCE_CHUNK_SIZE = 1 << 24


class SourceChangedError(RuntimeError):
    """The canonical bytes changed between or during replays."""


class SourceClosedError(RuntimeError):
    """A source was used after its resources were released."""


class SourceLimitError(ValueError):
    """A stream exceeded its explicit spool policy."""


def _validate_chunk_size(chunk_size: int) -> None:
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int):
        raise TypeError('chunk_size must be int')
    if not 1 <= chunk_size <= MAX_SOURCE_CHUNK_SIZE:
        raise ValueError('chunk_size is out of range')


def _validate_limits(max_memory_bytes, max_spool_bytes):
    for name, value, minimum in (('max_memory_bytes', max_memory_bytes, 1),
            ('max_spool_bytes', max_spool_bytes, 0)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f'{name} must be int')
        if not minimum <= value <= MAX_U64:
            raise ValueError(f'{name} is out of range')


def _path_arguments(path):
    value = os.fspath(path)
    if os.name == 'nt':
        encoded = os.fsdecode(value).encode('utf-16le')
        return 2, n.byte_input(encoded), len(encoded)
    encoded = os.fsencode(value)
    return 1, n.byte_input(encoded), len(encoded)


def _temp_arguments(temp_dir):
    return (0, None, 0) if temp_dir is None else _path_arguments(temp_dir)


def _new_source(name, *arguments, callbacks=()):
    return n.create('private_source', 'sigma_py_v1_' + name, *arguments,
        callbacks=callbacks, free=n.fn('sigma_py_v1_source_free'))


def _info(source):
    length, flags = n.U64(), n.U32()
    n.call('sigma_py_v1_source_info', source._owner, C.byref(length), C.byref(flags),
        state_error=SourceClosedError)
    return length.value, flags.value


def _iter_native(source, chunk_size, *, check_open=True, closed_read=None):
    if check_open:
        source._ensure_open()
    _validate_chunk_size(chunk_size)
    length, flags = _info(source) if closed_read else (None, 0)
    # Original mapping iteration stops by length; spools attempt a final read.
    remaining = length if closed_read == 'mmap' else None
    closed_message = ('mmap closed or invalid' if closed_read == 'mmap' else
        'read of closed file' if flags & 2 else 'I/O operation on closed file.')
    with n.create('source_cursor', 'sigma_py_v1_cursor_new', source._owner,
            chunk_size, keepalive=(source._owner,), free=n.fn('sigma_py_v1_cursor_free')) as cursor:
        while True:
            if remaining == 0:
                return
            if check_open:
                if closed_read and source._closed:
                    raise ValueError(closed_message)
                source._ensure_open()
            has, output = n.U8(), n.H()
            adopt, cleanup = n._owner_adopter('private_response', output, free=n.fn('sigma_py_v1_free'))
            response = n.call('sigma_py_v1_cursor_next', cursor, C.byref(has), C.byref(output),
                state_error=SourceClosedError, _on_success=lambda: adopt() if has.value else None,
                _on_failure=cleanup)
            if response is None:
                return
            with response:
                chunk = n.copy_bytes('sigma_py_v1_copy', response, 0)
            if remaining is not None:
                remaining -= len(chunk)
            yield chunk


class _ReaderAdapter:
    def __init__(self, stream, cancellation=None):
        if not callable(getattr(stream, 'read', None)):
            raise TypeError('stream must provide read(size)')
        self.errors = n.CallbackState()
        errors = self.errors

        @n.READ
        def read(user, destination, capacity, written):
            try:
                if cancellation is not None:
                    cancellation.raise_if_cancelled()
                value = stream.read(capacity)
                if cancellation is not None:
                    cancellation.raise_if_cancelled()
                if not isinstance(value, bytes):
                    raise TypeError('stream.read() must return bytes')
                if len(value) > capacity:
                    raise SourceLimitError('stream returned more than requested read_size')
                if value:
                    C.memmove(destination, value, len(value))
                written[0] = len(value)
                return n.OK
            except BaseException as error:
                return errors.retain(error)
        self.read = read


class CanonicalSource(ABC):
    """Replayable exact bytes with an immutable cardinality contract."""

    @property
    @abstractmethod
    def byte_length(self) -> int:
        """Exact number of canonical bytes produced by every replay."""

    @abstractmethod
    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        """Yield one complete replay in bounded chunks."""

    def close(self) -> None:
        return None

    def __enter__(self) -> CanonicalSource:
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def _evaluate_result(self, context, *, backend=None, cancellation=None, retain_trace=False):
        return _evaluate_result(self, context, backend=backend, cancellation=cancellation,
            retain_trace=retain_trace)


class BytesSource(CanonicalSource):
    def __init__(self, data: bytes) -> None:
        if not isinstance(data, bytes):
            raise TypeError('data must be bytes')
        self._data = data
        self._owner = _new_source('source_bytes', n.byte_input(data), len(data))

    @property
    def byte_length(self) -> int:
        return _info(self)[0]

    def _ensure_open(self):
        return None

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        yield from _iter_native(self, chunk_size)


def _stat_fingerprint(value: os.stat_result) -> tuple[int, ...]:
    if os.name == 'nt':
        return (int(value.st_size), int(value.st_mtime_ns))
    return (int(value.st_dev), int(value.st_ino), int(value.st_size),
        int(value.st_mtime_ns), int(value.st_ctime_ns))


def _source_fingerprint(owner):
    with n.create('private_response', 'sigma_py_v1_source_fingerprint', owner,
            free=n.fn('sigma_py_v1_free')) as response:
        scalars, blobs = n.response_values(response)
    if scalars or len(blobs) != (2 if os.name == 'nt' else 5):
        raise RuntimeError('invalid native file fingerprint projection')
    return tuple(int(value) for value in blobs)


def _path_content_digest(path: Path, expected_size: int) -> bytes:
    outside = -1 if expected_size < 0 else (1 if expected_size > MAX_U64 else 0)
    size = 0 if outside else expected_size
    try:
        with n.create('private_response', 'sigma_py_v1_path_content_digest',
                *_path_arguments(path), size, outside, free=n.fn('sigma_py_v1_free')) as response:
            return n.copy_bytes('sigma_py_v1_copy', response, 0)
    except OSError as error:
        raise SourceChangedError('file became unavailable during verification') from error


class StableFileSource(CanonicalSource):
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path)
        self._owner = _new_source('source_file', 2, *_path_arguments(self._path))
        self._initial_fingerprint = _source_fingerprint(self._owner)
        self._closed = False
        self._iterator_lock = Lock()
        self._iterators = 0

    @property
    def byte_length(self) -> int:
        self._ensure_open()
        return _info(self)[0]

    def _ensure_open(self) -> None:
        if self._closed:
            raise SourceClosedError('source is closed')

    def _require_initial_stat(self, value: os.stat_result) -> None:
        if _stat_fingerprint(value) != self._initial_fingerprint:
            raise SourceChangedError('file metadata changed')

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        with self._iterator_lock:
            self._ensure_open()
            _validate_chunk_size(chunk_size)
            self._iterators += 1
        try:
            yield from _iter_native(self, chunk_size, check_open=False)
        finally:
            with self._iterator_lock:
                self._iterators -= 1
                release = self._closed and self._iterators == 0
            if release:
                self._owner.close_deferred()

    def close(self) -> None:
        with self._iterator_lock:
            if self._closed:
                return
            self._closed = True
            release = self._iterators == 0
        if release:
            self._owner.close_deferred()


class MmapFileSource(CanonicalSource):
    def __init__(self, path: str | os.PathLike[str]) -> None:
        self._path = Path(path)
        self._owner = _new_source('source_file', 3, *_path_arguments(self._path))
        self._initial_fingerprint = _source_fingerprint(self._owner)
        self._closed = False

    @property
    def byte_length(self) -> int:
        self._ensure_open()
        return _info(self)[0]

    def _ensure_open(self) -> None:
        if self._closed:
            raise SourceClosedError('source is closed')

    def _require_initial_stat(self, value: os.stat_result) -> None:
        if _stat_fingerprint(value) != self._initial_fingerprint:
            raise SourceChangedError('file metadata changed')

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        yield from _iter_native(self, chunk_size, closed_read='mmap')

    def close(self) -> None:
        if not self._closed:
            self._owner.close()
            self._closed = True


class SpoolingStreamSource(CanonicalSource):
    def __init__(self, stream: BinaryIO, *, max_memory_bytes: int = DEFAULT_MAX_MEMORY_BYTES,
            max_spool_bytes: int = DEFAULT_MAX_SPOOL_BYTES, read_size: int = DEFAULT_CHUNK_SIZE,
            temp_dir: str | os.PathLike[str] | None = None) -> None:
        adapter = _ReaderAdapter(stream)
        _validate_limits(max_memory_bytes, max_spool_bytes)
        _validate_chunk_size(read_size)
        self._owner = _new_source('source_spool', adapter.read, None, max_memory_bytes,
            max_spool_bytes, read_size, *_temp_arguments(temp_dir), callbacks=(adapter.errors,))
        self._closed = False

    @property
    def byte_length(self) -> int:
        self._ensure_open()
        return _info(self)[0]

    def __enter__(self) -> SpoolingStreamSource:
        self._ensure_open()
        return self

    @property
    def rolled_to_disk(self) -> bool:
        self._ensure_open()
        return bool(_info(self)[1] & 2)

    @property
    def closed(self) -> bool:
        return self._closed

    def _ensure_open(self) -> None:
        if self._closed:
            raise SourceClosedError('source is closed')

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        yield from _iter_native(self, chunk_size, closed_read='spool')

    def close(self) -> None:
        if not self._closed:
            self._owner.close()
            self._closed = True


class IncrementalSpoolSource(CanonicalSource):
    def __init__(self, *, max_memory_bytes: int = DEFAULT_MAX_MEMORY_BYTES,
            max_spool_bytes: int = DEFAULT_MAX_SPOOL_BYTES,
            temp_dir: str | os.PathLike[str] | None = None) -> None:
        _validate_limits(max_memory_bytes, max_spool_bytes)
        if max_memory_bytes > max_spool_bytes and max_spool_bytes != 0:
            raise ValueError('max_memory_bytes exceeds max_spool_bytes')
        self._owner = _new_source('source_incremental', max_memory_bytes, max_spool_bytes,
            *_temp_arguments(temp_dir))
        self._max_memory_bytes = max_memory_bytes
        self._max_spool_bytes = max_spool_bytes
        self._closed = False
        self._finalized = False

    def _ensure_open(self) -> None:
        if self._closed:
            raise SourceClosedError('source is closed')

    def _ensure_finalized(self) -> None:
        self._ensure_open()
        if not self._finalized:
            raise RuntimeError('incremental source is not finalized')

    @property
    def byte_length(self) -> int:
        self._ensure_finalized()
        return _info(self)[0]

    @property
    def current_length(self) -> int:
        self._ensure_open()
        return _info(self)[0]

    @property
    def rolled_to_disk(self) -> bool:
        self._ensure_open()
        return bool(_info(self)[1] & 2)

    @property
    def closed(self) -> bool:
        return self._closed

    def update(self, data: bytes) -> None:
        self._ensure_open()
        if self._finalized:
            raise RuntimeError('incremental source is finalized')
        if not isinstance(data, bytes):
            raise TypeError('data must be bytes')
        n.call('sigma_py_v1_source_update', self._owner, n.byte_input(data), len(data))

    def snapshot(self) -> SpoolingStreamSource:
        self._ensure_open()
        owner = _new_source('source_snapshot', self._owner)
        result = object.__new__(SpoolingStreamSource)
        result._owner, result._closed = owner, False
        return result

    def finalize(self) -> IncrementalSpoolSource:
        self._ensure_open()
        if self._finalized:
            raise RuntimeError('incremental source is already finalized')
        self._finalized = True
        n.call('sigma_py_v1_source_finalize', self._owner)
        return self

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        self._ensure_finalized()
        yield from _iter_native(self, chunk_size, closed_read='spool')

    def close(self) -> None:
        if not self._closed:
            self._owner.close()
            self._closed = True


class _ReplayAdapter:
    """Borrow one user iterator per native pass, without combining its chunks."""

    def __init__(self, source, cancellation=None):
        from sigma.rounds.control import check_cancellation
        self.errors = n.CallbackState()
        self.source = source
        check_cancellation(cancellation)
        self.length = source.byte_length
        if isinstance(self.length, bool) or not isinstance(self.length, int):
            raise TypeError('byte_length must be int')
        if not 0 <= self.length <= MAX_U64:
            raise ValueError('byte_length is out of range')
        self.iterator = None
        self.total = 0
        state = self

        @n.RESET
        def reset(user):
            try:
                state.close()
                state.total = 0
                return n.OK
            except BaseException as error:
                return state.errors.retain(error)

        @n.READ
        def read(user, destination, capacity, written):
            try:
                check_cancellation(cancellation)
                if state.iterator is None:
                    state.iterator = iter(source.iter_chunks(capacity))
                try:
                    value = next(state.iterator)
                except StopIteration:
                    check_cancellation(cancellation)
                    if state.total != state.length:
                        raise SourceChangedError('source does not match declared cardinality')
                    state.close()
                    written[0] = 0
                    return n.OK
                check_cancellation(cancellation)
                if not isinstance(value, bytes):
                    raise TypeError('canonical source chunks must be bytes')
                if not value:
                    raise SourceChangedError('canonical source yielded an empty chunk')
                if len(value) > capacity:
                    raise SourceChangedError('source chunk exceeds requested chunk_size')
                state.total += len(value)
                if state.total > state.length:
                    raise SourceChangedError('source exceeds declared cardinality')
                C.memmove(destination, value, len(value))
                written[0] = len(value)
                return n.OK
            except BaseException as error:
                return state.errors.retain(error)

        self.read, self.reset = read, reset

    def close(self):
        iterator, self.iterator = self.iterator, None
        close = getattr(iterator, 'close', None)
        if callable(close):
            close()


@contextmanager
def _source_view(source, *, cancellation=None):
    if not isinstance(source, CanonicalSource):
        raise TypeError('source must be CanonicalSource')
    if type(source) in (BytesSource, StableFileSource, MmapFileSource,
            SpoolingStreamSource, IncrementalSpoolSource):
        if isinstance(source, IncrementalSpoolSource):
            source._ensure_finalized()
        else:
            source._ensure_open()
        yield source._owner, True
        return
    adapter = _ReplayAdapter(source, cancellation)
    try:
        with n.create('source', 'source_replay', adapter.length, adapter.read, adapter.reset,
                None, callbacks=(adapter.errors,), keepalive=(adapter,)) as owner:
            yield owner, False
    finally:
        # Native Source free never invokes Python. Release the borrowed iterator
        # here while its callback/user storage is still owned by this scope.
        adapter.close()
        adapter.read = adapter.reset = None


def _evaluate_result(source, context, *, backend=None, cancellation=None, retain_trace=False):
    from sigma.backends.branches import DeepBranchBackend
    from sigma.rounds.control import _token_owner, check_cancellation
    from sigma.spec.context import Context
    from sigma.spec.ids import RoundProfileId
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(retain_trace, bool):
        raise TypeError('retain_trace must be bool')
    if backend is not None and not isinstance(backend, DeepBranchBackend):
        raise TypeError('backend must be DeepBranchBackend')
    if backend is not None and context.round_profile is RoundProfileId.WIDE_ONCE:
        raise ValueError('Wide does not accept a Deep branch backend')
    check_cancellation(cancellation)
    with n.native_context(context) as ctx, n.options(backend, retain_trace) as options:
        with _source_view(source, cancellation=cancellation) as (owner, private):
            operation = 'sigma_py_v1_source_evaluate' if private else 'sigma_py_v1_evaluate'
            return n.create('result', operation, ctx, owner, options, _token_owner(cancellation),
                callbacks=owner.callbacks + options.callbacks)
