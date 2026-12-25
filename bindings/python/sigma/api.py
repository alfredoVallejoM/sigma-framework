"""Public Sigma operations over the shared canonical implementation."""

from __future__ import annotations

import os
from typing import BinaryIO

from sigma.backends.branches import DeepBranchBackend
from sigma.outputs.digest import Digest, StructureVerification, digest_from_evaluation, verify_full
from sigma.outputs.digest import verify_structure as _verify_structure
from sigma.rounds.control import CancellationToken
from sigma.rounds.evaluate import Evaluation
from sigma.rounds.evaluate import evaluate as _evaluate
from sigma.sources import BytesSource, CanonicalSource
from sigma.sources.incremental import Checkpoint, Hasher
from sigma.sources.io import evaluate_file, evaluate_reader
from sigma.spec.context import Context
from sigma.spec.ids import Suite


def evaluate(
    message: bytes | CanonicalSource,
    context: Context,
    *,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
) -> Evaluation:
    """Evaluate canonical input, retaining intermediates for explicit inspection."""

    source = BytesSource(message) if isinstance(message, bytes) else message
    if not isinstance(source, CanonicalSource):
        raise TypeError("message must be bytes or CanonicalSource")
    return _evaluate(context, source, backend=backend, cancellation=cancellation)


def hash_bytes(
    message: bytes,
    context: Context,
    *,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
) -> Digest:
    """Hash immutable bytes with the caller's expected suite and context."""

    if not isinstance(message, bytes):
        raise TypeError("message must be bytes")
    return digest_from_evaluation(
        _evaluate(
            context,
            BytesSource(message),
            backend=backend,
            cancellation=cancellation,
            retain_trace=False,
        )
    )


def hash_file(
    path: str | os.PathLike[str],
    context: Context,
    *,
    use_mmap: bool = False,
    snapshot: bool = True,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
) -> Digest:
    """Hash a stable file; the default private snapshot detects input changes."""

    return digest_from_evaluation(
        evaluate_file(
            context,
            path,
            use_mmap=use_mmap,
            snapshot=snapshot,
            backend=backend,
            cancellation=cancellation,
            retain_trace=False,
        )
    )


def hash_reader(
    reader: BinaryIO,
    context: Context,
    *,
    max_memory_bytes: int = 1 << 20,
    max_spool_bytes: int = 1 << 30,
    read_size: int = 1 << 20,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
) -> Digest:
    """Spool a reader under explicit limits, then hash its canonical bytes."""

    return digest_from_evaluation(
        evaluate_reader(
            context,
            reader,
            max_memory_bytes=max_memory_bytes,
            max_spool_bytes=max_spool_bytes,
            read_size=read_size,
            backend=backend,
            cancellation=cancellation,
            retain_trace=False,
        )
    )


def verify_structure(data: bytes) -> StructureVerification:
    """Validate canonical evidence syntax without authenticating a message."""

    return _verify_structure(data)


def verify(
    message: bytes | CanonicalSource,
    digest: Digest,
    *,
    expected_context: Context,
) -> bool:
    """Check the expected context before recomputing the full public digest."""

    source = BytesSource(message) if isinstance(message, bytes) else message
    return verify_full(source, digest, expected_context=expected_context)


__all__ = [
    "Checkpoint",
    "Context",
    "Digest",
    "Hasher",
    "Suite",
    "evaluate",
    "hash_bytes",
    "hash_file",
    "hash_reader",
    "verify",
    "verify_structure",
]
