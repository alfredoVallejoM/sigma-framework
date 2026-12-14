import os
from pathlib import Path

import pytest

from sigma import Context, Suite, hash_bytes, hash_file
from sigma.sources import SourceChangedError, StableFileSource
from sigma.sources.io import _immutable_snapshot


def test_private_snapshot_is_immutable_after_source_change(tmp_path: Path) -> None:
    path = tmp_path / "input.bin"
    path.write_bytes(b"original")
    with _immutable_snapshot(path, None) as snapshot:
        assert snapshot != path
        assert snapshot.read_bytes() == b"original"
        path.write_bytes(b"changed!")
        assert snapshot.read_bytes() == b"original"


@pytest.mark.parametrize("operation", ("modify", "truncate", "replace"))
def test_stable_source_rejects_file_changes(tmp_path: Path, operation: str) -> None:
    path = tmp_path / "input.bin"
    path.write_bytes(b"original content")
    with StableFileSource(path) as source:
        assert b"".join(source.iter_chunks(3)) == b"original content"
        if operation == "modify":
            path.write_bytes(b"modified content")
        elif operation == "truncate":
            path.write_bytes(b"")
        else:
            replacement = tmp_path / "replacement.bin"
            replacement.write_bytes(b"original content")
            os.replace(replacement, path)
        with pytest.raises(SourceChangedError):
            b"".join(source.iter_chunks(3))


def test_public_file_hash_preserves_canonical_bytes(tmp_path: Path) -> None:
    path = tmp_path / "message"
    path.write_bytes(b"stable snapshot bytes")
    context = Context.for_suite(Suite.WIDE)
    assert hash_file(path, context) == hash_bytes(path.read_bytes(), context)


def test_non_regular_files_are_rejected(tmp_path: Path) -> None:
    with pytest.raises((OSError, ValueError)), StableFileSource(tmp_path):
        pass
