from __future__ import annotations

import io
import multiprocessing
from collections.abc import Iterator

import pytest

from sigma.backends.branches import (
    DeepBranchBackend,
    DeepBranchResult,
    DeepBranchTask,
    ProcessDeepBranchBackend,
)
from sigma.outputs.digest import digest_from_evaluation
from sigma.rounds.control import CancellationToken, EvaluationCancelled
from sigma.rounds.evaluate import evaluate
from sigma.sources import (
    BytesSource,
    CanonicalSource,
    IncrementalSpoolSource,
    MmapFileSource,
    SourceChangedError,
    SourceClosedError,
    SourceLimitError,
    StableFileSource,
)
from sigma.sources.incremental import Hasher
from sigma.sources.io import evaluate_file, evaluate_reader
from sigma.spec.context import Context
from sigma.spec.ids import Suite


def _context(suite_id: Suite) -> Context:
    return Context.for_suite(
        suite_id,
        salt=b"",
        challenge=b"",
        application_context=b"",
    )


@pytest.mark.parametrize(
    ("suite_id", "message"),
    (
        (Suite.WIDE, b"R12.5-wide"),
        (Suite.DEEP, b"R12.5-deep"),
        (Suite.DEEP_VECTOR, b"R12.5-vector"),
    ),
)
def test_bytes_file_mmap_spool_and_incremental_are_identical(
    tmp_path, suite_id: Suite, message: bytes
) -> None:
    context = _context(suite_id)
    path = tmp_path / "message.bin"
    path.write_bytes(message)
    expected = evaluate(context, BytesSource(message))

    with StableFileSource(path) as source:
        stable = evaluate(context, source)
    with MmapFileSource(path) as source:
        mapped = evaluate(context, source)
    spooled = evaluate_reader(
        context,
        io.BytesIO(message),
        max_memory_bytes=2,
        max_spool_bytes=len(message),
        read_size=3,
    )
    snapshot_file = evaluate_file(context, path)
    snapshot_mmap = evaluate_file(context, path, use_mmap=True)

    incremental = Hasher(
        context,
        max_memory_bytes=1,
        max_spool_bytes=len(message),
    )
    for offset in range(0, len(message), 2):
        incremental.update(message[offset : offset + 2])
    assert incremental.rolled_to_disk
    incremental_digest = incremental.finalize()

    assert expected == stable == mapped == spooled == snapshot_file == snapshot_mmap
    assert incremental_digest == digest_from_evaluation(expected)


@pytest.mark.parametrize(
    "suite_id",
    (Suite.WIDE,),
)
def test_incremental_checkpoints_are_real_prefix_digests(suite_id: Suite) -> None:
    context = _context(suite_id)
    incremental = Hasher(
        context,
        max_memory_bytes=3,
        max_spool_bytes=32,
    )
    prefix = b""
    for chunk in (b"abc", b"defg", b"h"):
        incremental.update(chunk)
        prefix += chunk
        checkpoint = incremental.checkpoint()
        expected = digest_from_evaluation(evaluate(context, BytesSource(prefix)))
        assert checkpoint.offset == len(prefix)
        assert checkpoint.provisional
        assert checkpoint.digest == expected
    assert incremental.finalize() == digest_from_evaluation(evaluate(context, BytesSource(prefix)))
    with pytest.raises(RuntimeError, match="finalized"):
        incremental.update(b"late")


@pytest.mark.parametrize(
    ("suite_id", "message"),
    ((Suite.DEEP_VECTOR, b"R12.5-process"),),
)
def test_multiprocess_reader_matches_canonical_vector_and_cleans_children(
    suite_id: Suite,
    message: bytes,
) -> None:
    context = _context(suite_id)
    expected = evaluate(context, BytesSource(message))
    actual = evaluate_reader(
        context,
        io.BytesIO(message),
        max_memory_bytes=1,
        max_spool_bytes=len(message),
        read_size=1,
        backend=ProcessDeepBranchBackend(2),
    )
    assert actual == expected
    assert not multiprocessing.active_children()


def test_stable_file_detects_and_mmap_snapshot_isolates_toctou(tmp_path) -> None:
    path = tmp_path / "mutable.bin"
    path.write_bytes(b"original")
    stable = StableFileSource(path)
    mapped = MmapFileSource(path)
    assert b"".join(stable.iter_chunks(2)) == b"original"
    assert b"".join(mapped.iter_chunks(2)) == b"original"
    path.write_bytes(b"mutation")
    with pytest.raises(SourceChangedError):
        b"".join(stable.iter_chunks(2))
    assert b"".join(mapped.iter_chunks(2)) == b"original"
    stable.close()
    mapped.close()
    with pytest.raises(SourceClosedError):
        _ = stable.byte_length
    with pytest.raises(SourceClosedError):
        _ = mapped.byte_length


@pytest.mark.parametrize(
    "suite_id",
    (Suite.WIDE,),
)
def test_empty_mmap_file_is_a_valid_canonical_source(tmp_path, suite_id: Suite) -> None:
    path = tmp_path / "empty.bin"
    path.write_bytes(b"")
    context = _context(suite_id)
    with MmapFileSource(path) as source:
        actual = evaluate(context, source)
    assert actual == evaluate(context, BytesSource(b""))


class _CancellingSource(CanonicalSource):
    def __init__(self, token: CancellationToken) -> None:
        self._token = token

    @property
    def byte_length(self) -> int:
        return 2

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        self._token.cancel()
        yield b"xx"


def test_cancellation_is_checked_before_and_during_io() -> None:
    context = _context(Suite.WIDE)
    token = CancellationToken()
    token.cancel()
    with pytest.raises(EvaluationCancelled):
        evaluate(context, BytesSource(b"message"), cancellation=token)
    reader = io.BytesIO(b"message")
    with pytest.raises(EvaluationCancelled):
        evaluate_reader(context, reader, cancellation=token)
    assert reader.tell() == 0

    token = CancellationToken()
    with pytest.raises(EvaluationCancelled):
        evaluate(context, _CancellingSource(token), cancellation=token)


def test_cancelled_incremental_finalization_releases_spool() -> None:
    context = _context(Suite.WIDE)
    incremental = Hasher(
        context,
        max_memory_bytes=1,
        max_spool_bytes=8,
    )
    incremental.update(b"data")
    token = CancellationToken()
    token.cancel()
    with pytest.raises(EvaluationCancelled):
        incremental.finalize(cancellation=token)
    with pytest.raises((RuntimeError, SourceClosedError)):
        incremental.update(b"late")


class _CancelAfterProcessBackend(DeepBranchBackend):
    def __init__(self, token: CancellationToken) -> None:
        self._token = token
        self._process = ProcessDeepBranchBackend(2)

    @property
    def name(self) -> str:
        return "cancel-after-process"

    def execute(self, tasks: tuple[DeepBranchTask, ...]) -> tuple[DeepBranchResult, ...]:
        results = self._process.execute(tasks)
        self._token.cancel()
        return results


@pytest.mark.parametrize(
    ("suite_id", "message"),
    ((Suite.DEEP_VECTOR, b"R12.5-cancel"),),
)
def test_process_cancellation_is_controlled_and_cleans_workers(
    suite_id: Suite,
    message: bytes,
) -> None:
    token = CancellationToken()
    context = _context(suite_id)
    with pytest.raises(EvaluationCancelled):
        evaluate(
            context,
            BytesSource(message),
            backend=_CancelAfterProcessBackend(token),
            cancellation=token,
        )
    assert not multiprocessing.active_children()


def test_incremental_and_reader_resource_limits_are_enforced() -> None:
    source = IncrementalSpoolSource(max_memory_bytes=2, max_spool_bytes=3)
    source.update(b"abc")
    with pytest.raises(SourceLimitError):
        source.update(b"d")
    source.close()
    assert source.closed
    with pytest.raises(SourceClosedError):
        source.update(b"x")

    context = _context(Suite.WIDE)
    with pytest.raises(SourceLimitError):
        evaluate_reader(
            context,
            io.BytesIO(b"four"),
            max_memory_bytes=2,
            max_spool_bytes=3,
            read_size=2,
        )
