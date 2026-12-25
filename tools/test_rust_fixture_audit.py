"""Run these evidence regressions with the isolated installed Python reference."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

import sigma
import rust_fixture_audit as auditor

ROOT = Path(__file__).resolve().parents[1]


class FixtureAuditTests(unittest.TestCase):
    def test_installed_reference_content_must_match_before_parsing(self):
        original = auditor.sha256_file
        installed_init = Path(sigma.__file__).resolve()

        def altered_installed_digest(path):
            return "0" * 64 if path.resolve() == installed_init else original(path)

        with patch.object(auditor, "sha256_file", altered_installed_digest):
            with self.assertRaisesRegex(ValueError, "installed oracle source"):
                auditor.audit(ROOT)

    def test_repeated_claimed_hash_does_not_hide_a_different_message_descriptor(self):
        original = json.loads
        altered = False

        def changed_descriptor(raw, *args, **kwargs):
            nonlocal altered
            value = original(raw, *args, **kwargs)
            if isinstance(value, dict) and value.get("case_id") == "baseline/0321/0/0/file":
                value["input"]["message"]["hex"] = "01"
                altered = True
            return value

        # Simulate another descriptor after its identical size/hash has been seen.
        with patch.object(auditor.json, "loads", changed_descriptor):
            with self.assertRaisesRegex(ValueError, "message recipe"):
                auditor.audit(ROOT)
        self.assertTrue(altered)


if __name__ == "__main__":
    unittest.main()
