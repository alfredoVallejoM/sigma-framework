"""Cooperative cancellation backed by the native monotonic token."""

from __future__ import annotations

import ctypes as C
from collections.abc import Iterator

from sigma import _native as n
from sigma.sources import CanonicalSource


class EvaluationCancelled(RuntimeError):
    """Evaluation was cancelled at a canonical boundary."""


class CancellationToken:
    def __init__(self) -> None:
        self._owner = n.create('cancel', 'cancel_new')

    def cancel(self) -> None:
        n.call('cancel_request', self._owner)

    @property
    def cancelled(self) -> bool:
        cancelled = n.U8()
        n.call('sigma_py_v1_cancel_query', self._owner, C.byref(cancelled))
        return bool(cancelled.value)

    def raise_if_cancelled(self) -> None:
        if self.cancelled:
            raise EvaluationCancelled('Sigma evaluation cancelled')


class CancellableSource(CanonicalSource):
    """Non-owning source view; checks control around every borrowed chunk."""

    def __init__(self, source: CanonicalSource, token: CancellationToken) -> None:
        if not isinstance(source, CanonicalSource):
            raise TypeError('source must be CanonicalSource')
        if not isinstance(token, CancellationToken):
            raise TypeError('token must be CancellationToken')
        self._source, self._token = source, token

    @property
    def byte_length(self) -> int:
        self._token.raise_if_cancelled()
        return self._source.byte_length

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        self._token.raise_if_cancelled()
        for chunk in self._source.iter_chunks(chunk_size):
            self._token.raise_if_cancelled()
            yield chunk
        self._token.raise_if_cancelled()


def checked_source(source: CanonicalSource, token: CancellationToken | None) -> CanonicalSource:
    if token is None:
        return source
    if not isinstance(token, CancellationToken):
        raise TypeError('cancellation must be CancellationToken')
    return CancellableSource(source, token)


def check_cancellation(token: CancellationToken | None) -> None:
    if token is not None:
        if not isinstance(token, CancellationToken):
            raise TypeError('cancellation must be CancellationToken')
        token.raise_if_cancelled()


def _token_owner(token):
    if token is not None and not isinstance(token, CancellationToken):
        raise TypeError('cancellation must be CancellationToken')
    return None if token is None else token._owner


__all__ = ['CancellableSource', 'CancellationToken', 'EvaluationCancelled',
    'check_cancellation', 'checked_source']
