"""Replayable incremental Sigma prefixes with semantically real checkpoints."""

from __future__ import annotations

from dataclasses import dataclass

from sigma.backends.branches import DeepBranchBackend
from sigma.outputs.digest import Digest, digest_from_evaluation
from sigma.rounds.control import CancellationToken, check_cancellation
from sigma.rounds.evaluate import evaluate
from sigma.sources import IncrementalSpoolSource
from sigma.spec.context import Context


@dataclass(frozen=True)
class Checkpoint:
    offset: int
    digest: Digest
    provisional: bool = True

    def __post_init__(self) -> None:
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError("offset must be int")
        if self.offset < 0:
            raise ValueError("offset must be non-negative")
        if not isinstance(self.digest, Digest):
            raise TypeError("digest must be Digest")
        if self.provisional is not True:
            raise ValueError("incremental checkpoints are provisional")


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
            raise TypeError("context must be Context")
        if backend is not None and not isinstance(backend, DeepBranchBackend):
            raise TypeError("backend must be DeepBranchBackend")
        self.context = context
        self.backend = backend
        self._source = IncrementalSpoolSource(
            max_memory_bytes=max_memory_bytes,
            max_spool_bytes=max_spool_bytes,
        )
        self._finalized = False
        self._closed = False

    @property
    def offset(self) -> int:
        self._ensure_active()
        return self._source.current_length

    @property
    def rolled_to_disk(self) -> bool:
        self._ensure_active()
        return self._source.rolled_to_disk

    def _ensure_active(self) -> None:
        if self._closed:
            raise RuntimeError("incremental Sigma is closed")
        if self._finalized:
            raise RuntimeError("incremental Sigma is finalized")

    def update(self, data: bytes) -> None:
        self._ensure_active()
        self._source.update(data)

    def checkpoint(self, *, cancellation: CancellationToken | None = None) -> Checkpoint:
        self._ensure_active()
        check_cancellation(cancellation)
        snapshot = self._source.snapshot()
        try:
            check_cancellation(cancellation)
            evaluation = evaluate(
                self.context,
                snapshot,
                backend=self.backend,
                cancellation=cancellation,
                retain_trace=False,
            )
            digest = digest_from_evaluation(evaluation)
        finally:
            snapshot.close()
        return Checkpoint(self._source.current_length, digest)

    def finalize(self, *, cancellation: CancellationToken | None = None) -> Digest:
        self._ensure_active()
        self._finalized = True
        self._source.finalize()
        try:
            evaluation = evaluate(
                self.context,
                self._source,
                backend=self.backend,
                cancellation=cancellation,
                retain_trace=False,
            )
            return digest_from_evaluation(evaluation)
        finally:
            self._source.close()

    def close(self) -> None:
        if not self._closed:
            self._source.close()
            self._closed = True

    def __enter__(self) -> Hasher:
        self._ensure_active()
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


__all__ = ["Checkpoint", "Hasher"]
