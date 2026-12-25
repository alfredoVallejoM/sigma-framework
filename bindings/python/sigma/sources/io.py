"""Resource-safe file and reader entry points backed by native sources."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from sigma import _native as n
from sigma.backends.branches import DeepBranchBackend
from sigma.outputs.digest import Digest, digest_from_evaluation
from sigma.rounds.control import CancellationToken, _token_owner, check_cancellation
from sigma.rounds.trajectory import Evaluation, WindowEvaluation, _from_native_result
from sigma.sources import MmapFileSource, SpoolingStreamSource, StableFileSource
from sigma.sources.canonical import _path_arguments
from sigma.spec.context import Context


@contextmanager
def _immutable_snapshot(path: Path, cancellation: CancellationToken | None) -> Iterator[Path]:
    with n.create('private_snapshot', 'sigma_py_v1_file_snapshot_new',
            *_path_arguments(path), _token_owner(cancellation),
            free=n.fn('sigma_py_v1_file_snapshot_free')) as snapshot:
        with n.create('private_response', 'sigma_py_v1_file_snapshot_path', snapshot,
                free=n.fn('sigma_py_v1_free')) as response:
            scalars, blobs = n.response_values(response)
        if len(scalars) != 1 or len(blobs) != 1 or scalars[0] not in (1, 2):
            raise RuntimeError('invalid native file snapshot path projection')
        yield Path(os.fsdecode(blobs[0]) if scalars[0] == 1 else blobs[0].decode('utf-16le'))


def _evaluate_path(
    context: Context,
    path: str | os.PathLike[str],
    *,
    use_mmap: bool,
    backend: DeepBranchBackend | None,
    cancellation: CancellationToken | None,
    retain_trace: bool,
) -> Evaluation | WindowEvaluation:
    with (MmapFileSource if use_mmap else StableFileSource)(path) as source:
        result = source._evaluate_result(context, backend=backend, cancellation=cancellation,
            retain_trace=retain_trace)
    try:
        return _from_native_result(result, retain_trace)
    except BaseException:
        result.close()
        raise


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
        raise TypeError('use_mmap and snapshot must be bool')
    check_cancellation(cancellation)
    if snapshot:
        with _immutable_snapshot(Path(path), cancellation) as snapshot_path:
            check_cancellation(cancellation)
            return _evaluate_path(context, snapshot_path, use_mmap=use_mmap, backend=backend,
                cancellation=cancellation, retain_trace=retain_trace)
    return _evaluate_path(context, path, use_mmap=use_mmap, backend=backend,
        cancellation=cancellation, retain_trace=retain_trace)


def digest_file(
    context: Context,
    path: str | os.PathLike[str],
    *,
    use_mmap: bool = False,
    snapshot: bool = True,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
) -> Digest:
    return digest_from_evaluation(evaluate_file(context, path, use_mmap=use_mmap,
        snapshot=snapshot, backend=backend, cancellation=cancellation, retain_trace=False))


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

    with SpoolingStreamSource(CancellableReader(), max_memory_bytes=max_memory_bytes,
            max_spool_bytes=max_spool_bytes, read_size=read_size) as source:
        result = source._evaluate_result(context, backend=backend, cancellation=cancellation,
            retain_trace=retain_trace)
    try:
        return _from_native_result(result, retain_trace)
    except BaseException:
        result.close()
        raise


__all__ = ['digest_file', 'evaluate_file', 'evaluate_reader']
