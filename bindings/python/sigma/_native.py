"""Typed, owned access to the packaged native Sigma ABI and private bridge.

There is one engine: the native library shipped inside this package. No search of
PATH, the working directory, environment overrides or the reference Python tree
is performed. Missing or incompatible artifacts fail at import.
"""

from __future__ import annotations

import ctypes as C
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from pathlib import Path
from threading import RLock, get_ident, local
import sys
import weakref

H, Z, U8, U16, U32, U64, I32 = (C.c_void_p, C.c_size_t, C.c_uint8,
    C.c_uint16, C.c_uint32, C.c_uint64, C.c_int32)
P = C.POINTER
READ = C.CFUNCTYPE(I32, H, P(U8), Z, P(Z))
RESET = C.CFUNCTYPE(I32, H)
RUN = C.CFUNCTYPE(I32, H, H)
OK, ARGUMENT, DECODE, LIMIT, IO, CHANGED, STATE, CANCELLED = range(8)
BACKEND, BUFFER, UNSUPPORTED, CALLBACK, INTERNAL, RANGE = range(8, 14)
MAX_U64 = (1 << 64) - 1
EXPECTED_NATIVE_PACKAGE_VERSION = "3.0.0-alpha.1"

_PUBLIC_SIGNATURES = {
    'abi': (U32, []), 'capabilities': (U64, []),
    'version': (I32, [P(U8), Z, P(Z)]),
    'context_new': (I32, [U16, P(U8), Z, P(U8), Z, P(U8), Z, P(H)]),
    'context_parse': (I32, [P(U8), Z, P(H)]),
    'context_copy': (I32, [H, P(U8), Z, P(Z)]), 'context_free': (None, [H]),
    'options_new': (I32, [P(H)]), 'options_limits': (I32, [H, U64, U64, Z]),
    'options_backend': (I32, [H, U32, U32]), 'options_custom': (I32, [H, RUN, H]),
    'options_observe': (I32, [H, U32, U64]), 'options_free': (None, [H]),
    'cancel_new': (I32, [P(H)]), 'cancel_request': (None, [H]), 'cancel_free': (None, [H]),
    'source_bytes': (I32, [P(U8), Z, P(H)]),
    'source_file': (I32, [U32, P(U8), Z, U32, P(H)]),
    'source_reader': (I32, [READ, H, P(H)]),
    'source_replay': (I32, [U64, READ, RESET, H, P(H)]), 'source_free': (None, [H]),
    'hash_bytes': (I32, [H, P(U8), Z, H, H, P(H)]),
    'evaluate': (I32, [H, H, H, H, P(H)]),
    'inspect': (I32, [U32, P(U8), Z, P(H)]),
    'verify': (I32, [H, H, U32, P(U8), Z, H, P(U8)]),
    'verify_prepared': (I32, [H, P(U8), Z, P(U8)]), 'validate_trace': (I32, [H]),
    'result_info': (I32, [H, P(U16), P(U64), P(U64), P(U64), P(U32)]),
    'result_copy': (I32, [H, U32, U64, U32, P(U8), Z, P(Z)]),
    'counts_len': (I32, [H, P(Z)]),
    'counts_get': (I32, [H, Z, P(U16), P(U16), P(U64), P(U64), P(U64)]),
    'capture_len': (I32, [H, P(Z)]), 'capture_algorithm': (I32, [H, Z, P(U16)]),
    'result_free': (None, [H]), 'hasher_new': (I32, [H, H, P(H)]),
    'hasher_update': (I32, [H, P(U8), Z]), 'hasher_info': (I32, [H, P(U64), P(U8)]),
    'hasher_checkpoint': (I32, [H, H, P(U64), P(U8), P(H)]),
    'hasher_finalize': (I32, [H, H, P(H)]), 'hasher_free': (None, [H]),
    'tasks_len': (I32, [H, P(Z)]),
    'task_get': (I32, [H, Z, P(U16), P(U16), P(U16), P(U8), Z, P(Z)]),
    'task_submit': (I32, [H, U16, P(U8), Z]),
}


class BytesArg(C.Structure):
    _fields_ = [('data', P(U8)), ('length', Z)]


class BranchGroupArg(C.Structure):
    _fields_ = [('values', P(BytesArg)), ('count', Z)]


class TraceSnapshotArg(C.Structure):
    _fields_ = [(name, BytesArg) for name in ('context', 'binding', 'source_sha256',
        'parameters', 'init_layout', 'header', 'window')] + [
        ('round_layouts', P(BytesArg)), ('round_layout_count', Z),
        ('histories', P(BytesArg)), ('history_count', Z),
        ('states', P(BytesArg)), ('state_count', Z),
        ('branches', P(BranchGroupArg)), ('branch_count', Z)]


class TaskArg(C.Structure):
    _fields_ = [('position', U16), ('algorithm', U16), ('domain', U16), ('frame', BytesArg)]


class ResultArg(C.Structure):
    _fields_ = [('position', U16), ('value', BytesArg)]


WRITE = C.CFUNCTYPE(I32, H, P(U8), Z)
NEXT = C.CFUNCTYPE(I32, H, P(BytesArg), P(U8))
READ_EXACT = C.CFUNCTYPE(I32, H, Z, P(BytesArg))
INVOKE = C.CFUNCTYPE(I32, H)


_PRIVATE_SIGNATURES = {
    'trajectory_source': (I32, [U32, H, H, H, H, P(BytesArg), Z, P(H)]),
    'trajectory_step': (I32, [U32, H, U64, P(BytesArg), Z, H, P(H)]),
    'write_message': (I32, [H, U16, U64, NEXT, H, WRITE, H, P(H)]),
    'prepare': (I32, [H, H, H, U32, WRITE, H, P(H)]),
    'placed_new': (I32, [U32, P(U8), Z, P(U8), Z, NEXT, H, P(H)]),
    'placed_next': (I32, [H, P(U8), P(H)]), 'placed_free': (None, [H]),
    'sample': (I32, [U64, U64, READ_EXACT, H, P(U64)]),
    'sample_wide': (I32, [P(U8), Z, P(U8), Z, READ_EXACT, H, P(H)]),
    'abi': (U32, []),
    'observer_new': (I32, [U32, U64, P(H)]),
    'observer_query': (I32, [H, P(H)]), 'observer_free': (None, [H]),
    'invoke': (I32, [H, H, INVOKE, H, P(H)]),
    'call': (I32, [U32, P(U64), Z, P(BytesArg), Z, P(H)]),
    'info': (I32, [H, P(U32), P(Z), P(Z)]),
    'scalar': (I32, [H, Z, P(U64)]),
    'copy': (I32, [H, Z, P(U8), Z, P(Z)]),
    'free': (None, [H]),
    'source_bytes': (I32, [P(U8), Z, P(H)]),
    'source_file': (I32, [U32, U32, P(U8), Z, P(H)]),
    'source_file_snapshot': (I32, [U32, P(U8), Z, U8, H, P(H)]),
    'source_spool': (I32, [READ, H, U64, U64, Z, U32, P(U8), Z, P(H)]),
    'source_incremental': (I32, [U64, U64, U32, P(U8), Z, P(H)]),
    'source_info': (I32, [H, P(U64), P(U32)]),
    'source_fingerprint': (I32, [H, P(H)]),
    'path_content_digest': (I32, [U32, P(U8), Z, U64, I32, P(H)]),
    'file_snapshot_new': (I32, [U32, P(U8), Z, H, P(H)]),
    'file_snapshot_path': (I32, [H, P(H)]),
    'file_snapshot_free': (None, [H]),
    'source_update': (I32, [H, P(U8), Z]),
    'source_snapshot': (I32, [H, P(H)]), 'source_finalize': (I32, [H]),
    'source_evaluate': (I32, [H, H, H, H, P(H)]), 'source_free': (None, [H]),
    'cursor_new': (I32, [H, Z, P(H)]), 'cursor_next': (I32, [H, P(U8), P(H)]),
    'cursor_free': (None, [H]), 'cancel_query': (I32, [H, P(U8)]),
    'primitive_new': (I32, [U32, U16, U16, P(U8), Z, P(H)]),
    'primitive_call': (I32, [H, U32, U64, P(U8), Z, P(H)]),
    'primitive_free': (None, [H]),
    'raw_new': (I32, [U16, P(H)]),
    'raw_update': (I32, [H, P(U8), Z]),
    'raw_digest': (I32, [H, Z, P(H)]),
    'raw_copy': (I32, [H, P(H)]),
    'raw_free': (None, [H]),
    'transcript_new': (I32, [U16, WRITE, H, P(H)]),
    'transcript_field': (I32, [H, U16, U64, NEXT, H]),
    'transcript_finish': (I32, [H]), 'transcript_free': (None, [H]),
    'transcript_info': (I32, [H, P(U16)]),
    'backend_execute': (I32, [U32, U16, U8, P(TaskArg), Z, P(ResultArg), Z, P(H)]),
    'backend_session_new': (I32, [U32, U16, P(H)]),
    'backend_session_execute': (I32, [H, U8, P(TaskArg), Z, P(H)]),
    'backend_session_close': (I32, [H]),
    'backend_session_free': (None, [H]),
    'options_builtin_scheduler': (I32, [H, RUN, H]),
    'result_value': (I32, [H, U32, Z, P(H)]),
    'trace_audit': (I32, [U16, P(TraceSnapshotArg)]),
    'frame_init_new': (I32, [H, P(BytesArg), P(BytesArg), P(BytesArg), H, H, P(H)]),
    'frame_state_new': (I32, [U32, H, P(BytesArg), P(BytesArg), U64, P(BytesArg), P(H)]),
    'frame_branch_new': (I32, [H, U64, Z, U16, H, P(H)]),
    'frame_fold_new': (I32, [H, U64, P(BytesArg), Z, P(H)]),
    'frame_info': (I32, [H, P(U32), P(U64)]),
    'frame_copy': (I32, [H, H, H, P(H)]),
    'frame_write': (I32, [H, H, H, WRITE, H]),
    'frame_free': (None, [H]),
    'hasher_new': (I32, [H, H, P(H)]),
    'evaluate': (I32, [H, H, H, H, P(H)]),
}


def _load():
    filename = {'linux': 'libsigma.so', 'darwin': 'libsigma.dylib',
        'win32': 'sigma.dll'}.get(sys.platform)
    if filename is None:
        raise ImportError(f'Sigma has no packaged native library for {sys.platform}')
    directory = Path(__file__).resolve().parent / '_lib'
    path = directory / filename
    if not path.is_file() or path.resolve().parent != directory.resolve():
        raise ImportError(f'Sigma packaged native library is missing: {path}')
    try:
        library = C.CDLL(str(path.resolve()))
        for prefix, signatures in (('sigma_v1_', _PUBLIC_SIGNATURES),
                ('sigma_py_v1_', _PRIVATE_SIGNATURES)):
            for name, (returns, arguments) in signatures.items():
                function = getattr(library, prefix + name)
                function.restype, function.argtypes = returns, arguments
        if library.sigma_v1_abi() != 1 << 16 or library.sigma_py_v1_abi() != 1 << 16:
            raise ImportError('Sigma packaged native ABI is incompatible (expected 1.0)')
        needed = Z()
        if library.sigma_v1_version(None, 0, C.byref(needed)) != OK or not 1 <= needed.value <= 1024:
            raise ImportError('Sigma packaged native library has no valid package version')
        buffer = (U8 * needed.value)()
        capacity = needed.value
        if library.sigma_v1_version(buffer, capacity, C.byref(needed)) != OK or needed.value != capacity:
            raise ImportError('Sigma packaged native package version cannot be copied')
        if bytes(buffer).decode('utf-8') != EXPECTED_NATIVE_PACKAGE_VERSION:
            raise ImportError('Sigma packaged native package version is incompatible')
    except (OSError, AttributeError, UnicodeError) as error:
        raise ImportError(f'Sigma packaged native library cannot be loaded: {path}') from error
    return library, path.resolve()


lib, LIBRARY_PATH = _load()


def fn(name):
    """Return a completely typed public or explicitly named private C symbol."""
    return getattr(lib, name if name.startswith('sigma_') else 'sigma_v1_' + name)


def byte_input(value: bytes):
    if not isinstance(value, bytes):
        raise TypeError('data must be bytes')
    return (U8 * len(value)).from_buffer_copy(value) if value else None


class CallbackState:
    """Retain an exception within its calling context, never through C."""

    def __init__(self, *, backend_name=None):
        self.backend_name = backend_name
        self._error = ContextVar('sigma_callback_error', default=None)

    def retain(self, error):
        if self._error.get() is None:
            self._error.set((error, error.__traceback__))
        return CALLBACK

    def raise_if_failed(self):
        retained = self._error.get()
        if retained is None:
            return
        error, traceback = retained
        if self.backend_name is not None and isinstance(error, Exception):
            from sigma.backends.branches import DeepBranchExecutionError
            raise DeepBranchExecutionError(f'{self.backend_name} branch execution failed') from error
        raise error.with_traceback(traceback)


def check(status, *, callbacks=(), argument_error=ValueError, state_error=RuntimeError,
        diagnostic=None, errno=None):
    if status == CALLBACK:
        for state in callbacks:
            state.raise_if_failed()
    if status == OK:
        return
    if status in (ARGUMENT, RANGE):
        raise argument_error(diagnostic or 'native Sigma argument is invalid or out of range')
    if status == DECODE:
        from sigma.spec.encoding import DecodeError
        raise DecodeError(diagnostic or 'noncanonical Sigma encoding')
    if status == LIMIT:
        from sigma.sources.canonical import SourceLimitError
        raise SourceLimitError(diagnostic or 'native Sigma source or capture limit exceeded')
    if status == IO:
        message = diagnostic or 'native Sigma I/O failed'
        raise OSError(errno, message) if errno is not None else OSError(message)
    if status == CHANGED:
        from sigma.sources.canonical import SourceChangedError
        raise SourceChangedError((diagnostic or '').removeprefix('source changed: ') or 'canonical source changed')
    if status == STATE:
        raise state_error(diagnostic or 'native Sigma object is closed, consumed or in use')
    if status == CANCELLED:
        from sigma.rounds.control import EvaluationCancelled
        raise EvaluationCancelled(diagnostic or 'Sigma evaluation cancelled')
    if status == BACKEND:
        from sigma.backends.branches import DeepBranchExecutionError
        raise DeepBranchExecutionError(diagnostic or 'native Sigma backend failed or returned an invalid response')
    if status == BUFFER:
        raise BufferError(diagnostic or 'native Sigma destination is too short')
    if status == UNSUPPORTED:
        raise NotImplementedError(diagnostic or 'native Sigma capability is unavailable on this platform')
    if status == CALLBACK:
        raise RuntimeError(diagnostic or 'native Sigma callback failed without a retained exception')
    raise RuntimeError(diagnostic or f'native Sigma internal failure ({status})')


_LEASE_LOCK = RLock()
_LEASE_CONTEXT = local()
_ACTIVE_OBSERVERS = ContextVar('sigma_active_observers', default=())
_PENDING_FREES = []
_EXCLUSIVE_KINDS = frozenset(('source', 'private_source', 'source_cursor', 'hasher',
    'primitive', 'transcript', 'observer', 'placement', 'raw_hash', 'backend_session'))
_OPTION_WRITES = frozenset(('options_limits', 'options_backend', 'options_custom', 'options_observe'))
_INVOKE_HOOK = None


class _LeaseState:
    def __init__(self, kind, address, free, dependencies):
        self.kind, self.address, self.free = kind, address, free
        self.dependencies = dependencies
        self.active = 0
        self.exclusive = False
        self.thread = None
        self.pending_address = None
        self.retained = ()


def _family(state):
    found, pending = {}, [state]
    while pending:
        value = pending.pop()
        if id(value) not in found:
            found[id(value)] = value
            pending.extend(value.dependencies)
    return tuple(found.values())


def _queue_free(state):
    # Called under the coordinator; the state does not retain its Python Owner.
    if state.address is not None:
        state.pending_address, state.address = state.address, None
        _PENDING_FREES.append(state)


@contextmanager
def _lease_guard():
    # GC may finalize an unrelated Owner during an allocation in this section.
    # Its recursive coordination may queue free, but C runs after the outer exit.
    depth = getattr(_LEASE_CONTEXT, 'depth', 0)
    _LEASE_CONTEXT.depth = depth + 1
    try:
        with _LEASE_LOCK:
            yield
    finally:
        _LEASE_CONTEXT.depth = depth
        if depth == 0:
            _drain_frees()


def _drain_frees():
    if getattr(_LEASE_CONTEXT, 'depth', 0) or getattr(_LEASE_CONTEXT, 'draining', False):
        return
    _LEASE_CONTEXT.draining = True
    try:
        while True:
            with _lease_guard():
                ready = None
                for index, state in enumerate(_PENDING_FREES):
                    family = _family(state)
                    if not any(value.active for value in family):
                        _PENDING_FREES.pop(index)
                        address, state.pending_address = state.pending_address, None
                        for value in family:
                            value.active += 1
                            value.exclusive = True
                            value.thread = None
                        ready = state, address, family
                        break
            if ready is None:
                return
            state, address, family = ready
            try:
                state.free(H(address))
            finally:
                with _lease_guard():
                    for value in family:
                        value.active -= 1
                        value.exclusive = False
                        value.thread = None
                state.retained = ()
    finally:
        _LEASE_CONTEXT.draining = False


def _finalize_owner(state):
    with _lease_guard():
        _queue_free(state)
    # A busy dependency defers free until its last lease exits. Never wait for C.
    _drain_frees()


class Owner:
    """One native allocation; all borrowers finish before its idempotent close."""

    def __init__(self, kind, pointer, keepalive=(), *, callbacks=(), free=None):
        address = pointer.value if isinstance(pointer, H) else pointer
        if not address:
            raise RuntimeError(f'native {kind} did not publish an owner')
        self.kind = kind
        self.keepalive = tuple(keepalive)
        self.callbacks = tuple(callbacks)
        self._lease = _LeaseState(kind, address, free or fn(kind + '_free'),
            tuple(value._lease for value in self.keepalive if isinstance(value, Owner)))
        self._finalizer = weakref.finalize(self, _finalize_owner, self._lease)

    @property
    def _active(self):
        with _lease_guard():
            return self._lease.active

    @property
    def pointer(self):
        with _lease_guard():
            if self._lease.address is None:
                raise RuntimeError(f'native {self.kind} is closed')
            return H(self._lease.address)

    @property
    def closed(self):
        with _lease_guard():
            return self._lease.address is None

    def close(self):
        with _lease_guard():
            if self._lease.address is None:
                return
            if any(value.active for value in _family(self._lease)):
                raise RuntimeError(f'native {self.kind} is in use')
            _queue_free(self._lease)
        try:
            self._finalizer()
        finally:
            self.keepalive = ()
            self.callbacks = ()

    def close_deferred(self):
        """Close a facade now and free its allocation after dependent calls end."""
        with _lease_guard():
            if self._lease.address is None:
                return
            self._lease.retained = self.keepalive, self.callbacks
            _queue_free(self._lease)
        self._finalizer.detach()
        self.keepalive = ()
        self.callbacks = ()

    def __enter__(self):
        self.pointer
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()


def call(name, *arguments, callbacks=(), argument_error=ValueError, state_error=RuntimeError,
        _on_success=None, _on_failure=None):
    """Lease owners across a GIL-releasing call and retain callback exceptions."""
    # A cursor's keepalive includes its source owner. Lease that dependency too,
    # so another Python thread cannot close the source while a pull releases GIL.
    found = {}
    pending = [*arguments, *_ACTIVE_OBSERVERS.get()]
    while pending:
        value = pending.pop()
        if isinstance(value, Owner) and id(value) not in found:
            found[id(value)] = value
            pending.extend(item for item in value.keepalive if isinstance(item, Owner))
    owners = tuple(found.values())
    states = tuple({id(value): value for value in (*callbacks,
        *(state for owner in owners for state in owner.callbacks))}.values())
    leased = []
    tokens = []
    try:
        writes_options = name.removeprefix('sigma_v1_') in _OPTION_WRITES
        thread = get_ident()
        with _lease_guard():
            for owner in owners:
                state = owner._lease
                exclusive = state.kind in _EXCLUSIVE_KINDS or (state.kind == 'options' and writes_options)
                if state.address is None:
                    raise state_error(f'native {state.kind} is closed')
                recursive_observer = state.kind == 'observer' and state.thread == thread
                if (state.exclusive or (exclusive and state.active)) and not recursive_observer:
                    raise state_error(f'native {state.kind} is in use')
            for owner in owners:
                state = owner._lease
                exclusive = state.kind in _EXCLUSIVE_KINDS or (state.kind == 'options' and writes_options)
                state.active += 1
                state.exclusive = exclusive
                if exclusive:
                    state.thread = thread
                leased.append((state, exclusive))
            raw = tuple(H(value._lease.address) if isinstance(value, Owner) else value for value in arguments)
        for state in states:
            tokens.append((state, state._error.set(None)))
        function = fn(name)
        status, diagnostic, errno = (_INVOKE_HOOK(function, name, raw, owners)
            if _INVOKE_HOOK is not None else (function(*raw), None, None))
        if status is not None:  # Cancellation and free exports return C void.
            check(status, callbacks=states, argument_error=argument_error, state_error=state_error,
                diagnostic=diagnostic, errno=errno)
        if _on_success is not None:
            return _on_success()
    except BaseException:
        if _on_failure is not None:
            _on_failure()
        raise
    finally:
        try:
            for state, token in tokens[::-1]:
                state._error.reset(token)
        finally:
            with _lease_guard():
                for state, exclusive in leased:
                    state.active -= 1
                    if exclusive and state.active == 0:
                        state.exclusive = False
                        state.thread = None
            _drain_frees()


def _owner_adopter(kind, output, *, callbacks=(), keepalive=(), free=None):
    # Prepare cleanup before C allocates; partial Owner construction may finalize.
    deleter = free or fn(kind + '_free')
    if kind in ('primitive', 'transcript', 'source_cursor', 'placement'):
        keepalive = (*keepalive, *_ACTIVE_OBSERVERS.get())
    released = adopted = False

    def release(pointer):
        nonlocal released
        with _lease_guard():
            if released:
                return
            released = True
        deleter(pointer)

    def cleanup():
        if not adopted and output.value:
            release(output)

    def adopt():
        nonlocal adopted
        try:
            owner = Owner(kind, output, keepalive, callbacks=callbacks, free=release)
            adopted = True
            return owner
        except BaseException:
            cleanup()
            raise

    return adopt, cleanup


def create(kind, name, *arguments, callbacks=(), keepalive=(), free=None):
    output = H()
    adopt, cleanup = _owner_adopter(kind, output, callbacks=callbacks, keepalive=keepalive, free=free)
    return call(name, *arguments, C.byref(output), callbacks=callbacks,
        _on_success=adopt, _on_failure=cleanup)


def copy_bytes(name, *prefix):
    needed = Z()
    call(name, *prefix, None, 0, C.byref(needed))
    if needed.value == 0:
        return b''
    capacity = needed.value
    buffer = (U8 * capacity)()
    call(name, *prefix, buffer, capacity, C.byref(needed))
    if needed.value != capacity:
        raise RuntimeError('immutable native response changed its copied length')
    return bytes(buffer)


def result_field(owner, field, index=0, branch=0):
    return copy_bytes('result_copy', owner, field, index, branch)


def native_context(context):
    wire = context.to_bytes()
    return create('context', 'context_parse', byte_input(wire), len(wire))


@contextmanager
def options(backend=None, trace=False, limits=None, *, flags=0, capture_limit=0):
    owner = create('options', 'options_new')
    try:
        if limits is not None:
            call('options_limits', owner, *limits)
        if backend is not None:
            from sigma.backends.branches import _configure_options
            _configure_options(owner, backend)
        call('options_observe', owner, flags | (1 if trace else 0), capture_limit)
        from sigma.backends.branches import _backend_evaluation, _uses_foreign_scheduler
        scope = _backend_evaluation(backend) if _uses_foreign_scheduler(backend) else nullcontext()
        with scope:
            yield owner
    finally:
        owner.close()


def result_info(owner):
    values = (U16(), U64(), U64(), U64(), U32())
    call('result_info', owner, *(C.byref(value) for value in values))
    return tuple(value.value for value in values)


def private_call(op, scalars=(), blobs=()):
    """Copy one immutable native response, then free its allocation exactly once."""
    scalars, blobs = tuple(scalars), tuple(blobs)
    if isinstance(op, bool) or not isinstance(op, int) or not 0 <= op <= 0xffffffff:
        raise ValueError('private opcode is out of range')
    if any(isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_U64
            for value in scalars):
        raise ValueError('private scalars must be unsigned 64-bit integers')
    buffers = tuple(byte_input(value) for value in blobs)
    blob_arguments = (BytesArg * len(blobs))(*(BytesArg(C.cast(buffer, P(U8)), len(value))
        for value, buffer in zip(blobs, buffers))) if blobs else None
    scalar_arguments = (U64 * len(scalars))(*scalars) if scalars else None
    with create('private_response', 'sigma_py_v1_call', op, scalar_arguments, len(scalars),
            blob_arguments, len(blobs), free=fn('sigma_py_v1_free')) as response:
        return response_values(response, operation=op)


def response_values(response, *, operation=None):
    actual_op, scalar_count, blob_count = U32(), Z(), Z()
    call('sigma_py_v1_info', response, C.byref(actual_op), C.byref(scalar_count), C.byref(blob_count))
    if operation is not None and actual_op.value != operation:
        raise RuntimeError('private response has an unexpected opcode')
    values = []
    for index in range(scalar_count.value):
        value = U64()
        call('sigma_py_v1_scalar', response, index, C.byref(value))
        values.append(value.value)
    output = tuple(copy_bytes('sigma_py_v1_copy', response, index) for index in range(blob_count.value))
    return tuple(values), output


# Load after the ownership helpers exist; the hook itself performs no native work.
from sigma._invocation import invoke as _INVOKE_HOOK
