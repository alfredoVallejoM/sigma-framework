"""Private file helpers preserve the real path and metadata contracts."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sigma.sources import MmapFileSource, SourceChangedError, StableFileSource
from sigma.sources.canonical import _path_content_digest, _stat_fingerprint
from sigma.sources.io import _immutable_snapshot


class FileHelperTests(unittest.TestCase):
    def test_initial_fingerprint_never_restats_and_remains_available_after_close(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'original')
            original = path.stat()
            for source_type in (StableFileSource, MmapFileSource):
                source = source_type(path)
                self.assertEqual(source._initial_fingerprint, _stat_fingerprint(original))
                with patch.object(Path, 'stat', side_effect=AssertionError('unexpected stat')):
                    source._require_initial_stat(original)
                    source.close()
                    source._require_initial_stat(original)
            with StableFileSource(path) as source:
                path.write_bytes(b'new length')
                with self.assertRaises(SourceChangedError):
                    source._require_initial_stat(path.stat())

    def test_operational_digest_preserves_exact_length_errors_and_io_cause(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'abc')
            self.assertEqual(_path_content_digest(path, 3), hashlib.sha256(b'abc').digest())
            for size in (2, 4, -1, 1 << 200):
                with self.assertRaises(SourceChangedError):
                    _path_content_digest(path, size)
            path.unlink()
            with self.assertRaises(SourceChangedError) as caught:
                _path_content_digest(path, 3)
            self.assertIsInstance(caught.exception.__cause__, OSError)

    def test_snapshot_yields_real_independent_path_and_cleans_up_on_unwind(self):
        failure = RuntimeError('snapshot caller sentinel')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'original')
            captured = None
            with self.assertRaises(RuntimeError) as caught:
                with _immutable_snapshot(path, None) as captured:
                    self.assertIsInstance(captured, Path)
                    self.assertEqual(captured.name, 'input.bin')
                    self.assertNotEqual(captured.parent, path.parent)
                    path.write_bytes(b'replaced')
                    self.assertEqual(captured.read_bytes(), b'original')
                    raise failure
            self.assertIs(caught.exception, failure)
            self.assertFalse(captured.exists())
            self.assertFalse(captured.parent.exists())


if __name__ == '__main__':
    unittest.main()
