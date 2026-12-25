import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_cli_check as check


class CorpusIntegrityTests(unittest.TestCase):
    def exercise(self, *, changed):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixtures = root / "conformance/fixtures"
            fixtures.mkdir(parents=True)
            cases = fixtures / "cases.jsonl"
            case = {"case_id":"same", "route":"bytes", "case_class":"original-kat"}
            values = [case] * 3 + [{**case, "case_class":"engineering-independent-reference"}] * 102
            cases.write_text("".join(json.dumps(value) + "\n" for value in values))
            manifest = {"schema":"sigma-conformance-manifest-v1", "files":{"cases.jsonl":check.sha256(cases)}}
            (fixtures / "manifest.json").write_text(json.dumps(manifest))
            if changed:
                cases.write_text(cases.read_text() + "\n")
            executable = root / "never executed"
            executable.write_bytes(b"not an executable")
            with patch.object(check, "ROOT", root), patch.object(check, "source_manifest", return_value={}), patch.object(check.subprocess, "run") as called:
                with self.assertRaises(ValueError):
                    check.run(executable, executable, root / "run")
                called.assert_not_called()
                self.assertFalse((root / "run/receipt.json").exists())

    def test_changed_case_catalog_is_rejected_before_launching_candidate(self):
        self.exercise(changed=True)

    def test_repeated_case_ids_cannot_accredit_105_distinct_inputs(self):
        self.exercise(changed=False)


if __name__ == "__main__":
    unittest.main()
