"""Resource-safe Sigma file, mmap and reader entry points."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO, cast

from sigma.backends.branches import DeepBranchBackend
from sigma.outputs.digest import Digest, digest_from_evaluation
from sigma.rounds.control import CancellationToken, check_cancellation
from sigma.rounds.evaluate import Evaluation, WindowEvaluation, evaluate
from sigma.sources import MmapFileSource, SpoolingStreamSource, StableFileSource
from sigma.spec.context import Context


@contextmanager
def _immutable_snapshot(path: Path, cancellation: CancellationToken | None) -> Iterator[Path]:
    """Create a private snapshot after two byte-identical stable replays."""

    with (
        StableFileSource(path) as source,
        tempfile.TemporaryDirectory(prefix="sigma-file-snapshot-") as directory,
    ):
        snapshot = Path(directory) / "input.bin"
        with snapshot.open("xb") as target:
            for chunk in source.iter_chunks(1 << 20):
                check_cancellation(cancellation)
                target.write(chunk)
        # The second replay is intentionally consumed only as a consistency
        # check. StableFileSource compares it with the copied first replay.
        for _chunk in source.iter_chunks(1 << 20):
            check_cancellation(cancellation)
        yield snapshot


def _evaluate_path(
    context: Context,
    path: str | os.PathLike[str],
    *,
    use_mmap: bool,
    backend: DeepBranchBackend | None,
    cancellation: CancellationToken | None,
    retain_trace: bool,
) -> Evaluation | WindowEvaluation:
    source_type = MmapFileSource if use_mmap else StableFileSource
    with source_type(path) as source:
        return evaluate(
            context,
            source,
            backend=backend,
            cancellation=cancellation,
            retain_trace=retain_trace,
        )


def evaluate_file(
    context: Context,
    path: str | os.PathLike[str],
    *,
    use_mmap: bool = False,
    snapshot: bool = True,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> Evaluation | WindowEvaluation:
    if not isinstance(use_mmap, bool) or not isinstance(snapshot, bool):
        raise TypeError("use_mmap and snapshot must be bool")
    check_cancellation(cancellation)
    if snapshot:
        with _immutable_snapshot(Path(path), cancellation) as snapshot_path:
            check_cancellation(cancellation)
            return _evaluate_path(
                context,
                snapshot_path,
                use_mmap=use_mmap,
                backend=backend,
                cancellation=cancellation,
                retain_trace=retain_trace,
            )
    return _evaluate_path(
        context,
        path,
        use_mmap=use_mmap,
        backend=backend,
        cancellation=cancellation,
        retain_trace=retain_trace,
    )


def digest_file(
    context: Context,
    path: str | os.PathLike[str],
    *,
    use_mmap: bool = False,
    snapshot: bool = True,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
) -> Digest:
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


def evaluate_reader(
    context: Context,
    reader: BinaryIO,
    *,
    max_memory_bytes: int = 1 << 20,
    max_spool_bytes: int = 1 << 30,
    read_size: int = 1 << 20,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> Evaluation | WindowEvaluation:
    check_cancellation(cancellation)

    class CancellableReader:
        def read(self, size: int = -1) -> bytes:
            check_cancellation(cancellation)
            data = reader.read(size)
            check_cancellation(cancellation)
            return data

    with SpoolingStreamSource(
        cast(BinaryIO, CancellableReader()),
        max_memory_bytes=max_memory_bytes,
        max_spool_bytes=max_spool_bytes,
        read_size=read_size,
    ) as source:
        return evaluate(
            context,
            source,
            backend=backend,
            cancellation=cancellation,
            retain_trace=retain_trace,
        )


__all__ = ["digest_file", "evaluate_file", "evaluate_reader"]
