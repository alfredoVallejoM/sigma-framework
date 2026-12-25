"""Incremental prefixes whose snapshots and evaluation state belong to Rust."""

from __future__ import annotations

import ctypes as C
from contextlib import nullcontext
from dataclasses import dataclass

from sigma import _native as n, _values
from sigma.backends.branches import DeepBranchBackend, _backend_evaluation, _uses_foreign_scheduler
from sigma.outputs.digest import Digest
from sigma.rounds.control import CancellationToken, _token_owner, check_cancellation
from sigma.sources.canonical import _validate_limits
from sigma.spec.context import Context


@dataclass(frozen=True)
class Checkpoint:
    offset: int
    digest: Digest
    provisional: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError('offset must be int')
        if self.offset < 0:
            raise ValueError('offset must be non-negative')
        if not isinstance(self.digest, Digest):
            raise TypeError('digest must be Digest')
        if self.provisional is not True:
            raise ValueError('incremental checkpoints are provisional')


def _digest_from_result(owner):
    with n.create('private_response', 'sigma_py_v1_result_value', owner, 11, 0,
            free=n.fn('sigma_py_v1_free')) as response:
        return _values.value('Digest', *n.response_values(response))


class Hasher:
    def __init__(
        self,
        context: Context,
        *,
        backend: DeepBranchBackend | None = None,
        max_memory_bytes: int = 1 << 20,
        max_spool_bytes: int = 1 << 30,
    ) -> None:
        if not isinstance(context, Context):
            raise TypeError('context must be Context')
        if backend is not None and not isinstance(backend, DeepBranchBackend):
            raise TypeError('backend must be DeepBranchBackend')
        _validate_limits(max_memory_bytes, max_spool_bytes)
        self.context, self.backend = context, backend
        with n.native_context(context) as ctx, n.options(backend,
                limits=(max_memory_bytes, max_spool_bytes, 1 << 20)) as options:
            # Rust owns independent clones; retain callbacks, not the freed options.
            self._owner = n.create('hasher', 'sigma_py_v1_hasher_new', ctx, options,
                keepalive=options.keepalive, callbacks=options.callbacks)
        self._finalized = self._closed = False

    def _ensure_active(self) -> None:
        if self._closed:
            raise RuntimeError('incremental Sigma is closed')
        if self._finalized:
            raise RuntimeError('incremental Sigma is finalized')

    def _info(self):
        self._ensure_active()
        length, rolled = n.U64(), n.U8()
        n.call('hasher_info', self._owner, C.byref(length), C.byref(rolled))
        return length.value, bool(rolled.value)

    @property
    def offset(self) -> int:
        return self._info()[0]

    @property
    def rolled_to_disk(self) -> bool:
        return self._info()[1]

    def update(self, data: bytes) -> None:
        self._ensure_active()
        buffer = n.byte_input(data)
        n.call('hasher_update', self._owner, buffer, len(data))

    def checkpoint(self, *, cancellation: CancellationToken | None = None) -> Checkpoint:
        self._ensure_active()
        check_cancellation(cancellation)
        offset, provisional = n.U64(), n.U8()
        scope = _backend_evaluation(self.backend) if _uses_foreign_scheduler(self.backend) else nullcontext()
        with scope:
            with n.create('result', 'hasher_checkpoint', self._owner, _token_owner(cancellation),
                    C.byref(offset), C.byref(provisional)) as result:
                digest = _digest_from_result(result)
        if provisional.value != 1:
            raise RuntimeError('native checkpoint did not mark its prefix provisional')
        return Checkpoint(offset.value, digest)

    def finalize(self, *, cancellation: CancellationToken | None = None) -> Digest:
        self._ensure_active()
        self._finalized = True
        try:
            scope = _backend_evaluation(self.backend) if _uses_foreign_scheduler(self.backend) else nullcontext()
            with scope:
                with n.create('result', 'hasher_finalize', self._owner, _token_owner(cancellation)) as result:
                    return _digest_from_result(result)
        finally:
            self._owner.close()

    def close(self) -> None:
        if not self._closed:
            self._owner.close()
            self._closed = True

    def __enter__(self) -> Hasher:
        self._ensure_active()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


__all__ = ['Checkpoint', 'Hasher']
