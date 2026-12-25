import tempfile
from pathlib import Path
import unittest

from conformance.native_reference import StreamValue, compare_stream, evaluate_file, streaming_reference
from reference.sigma_reference import evaluate_suite


class StreamingReferenceTests(unittest.TestCase):
    def test_adapter_matches_complete_materialized_reference_in_all_suites(self):
        for suite in (0x0321, 0x0323, 0x0324):
            for message in (b"", b"abc", bytes(range(251)) * 3):
                kwargs = dict(suite_id=suite, salt=b"\0reference", challenge=b"\xff", application_context=b"functional/transport")
                expected = evaluate_suite(message, **kwargs)
                expected.pop("message")
                with tempfile.TemporaryDirectory() as folder:
                    source = Path(folder) / "input"
                    source.write_bytes(message)
                    actual = evaluate_file(source, len(message), **kwargs)
                    frame = actual.pop("init_frame")
                    self.assertIsInstance(frame, StreamValue)
                    self.assertEqual(b"".join(frame.chunks()), expected.pop("init_frame"))
                    self.assertEqual(actual, expected)

    def test_comparison_checks_bytes_and_reports_the_first_offset(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "frame"
            expected = StreamValue(6, lambda: iter((b"ab", b"cd", b"ef")))
            path.write_bytes(b"abcdef")
            self.assertEqual(compare_stream(path, expected)["bytes_compared"], 6)
            for actual, offset in ((b"abXdef", 2), (b"abc", 3), (b"abcdefx", 6)):
                path.write_bytes(actual)
                result = compare_stream(path, expected)
                self.assertEqual(result["status"], "error")
                self.assertEqual(result["first_offset"], offset)

    def test_reference_functions_restore_after_an_exception(self):
        from reference import sigma_reference
        original = sigma_reference._hash
        with self.assertRaises(RuntimeError):
            with streaming_reference():
                raise RuntimeError("reference scope failed")
        self.assertIs(sigma_reference._hash, original)


if __name__ == "__main__":
    unittest.main()
