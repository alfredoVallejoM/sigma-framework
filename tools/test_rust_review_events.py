import json
from pathlib import Path
import tempfile
import unittest

from rust_review_events import append, validate


class ReviewHistoryTests(unittest.TestCase):
    def test_append_preserves_git_prefix_and_rejects_rewrites_duplicates_and_torn_events(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "events.jsonl"
            event = dict(event_id="first", ticket="0.3", candidate="fixture-manifest",
                         author="reviewer", role="reviewer", action="OPEN", defect_id="bounds",
                         severity="mandatory", evidence=[], reason="regression")
            append(path, event)
            previous = path.read_bytes()
            append(path, dict(event, event_id="second", action="FIXED"))
            raw = path.read_bytes()
            self.assertEqual(len(validate(raw, previous)[0]), 2)
            for corrupted in (raw.replace(b"bounds", b"rewritten", 1), raw[:-1], raw + previous):
                with self.assertRaises(ValueError):
                    validate(corrupted, previous)
            with self.assertRaises(ValueError):
                append(path, event)
            self.assertEqual(path.read_bytes(), raw)
            altered = json.loads(raw.splitlines()[1])
            altered["seq"] = True
            with self.assertRaises(ValueError):
                validate(previous + json.dumps(altered).encode() + b"\n")


if __name__ == "__main__":
    unittest.main()
