import contextlib
import gzip
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from conformance.driver import FIXTURE_SCHEMA, MAX_RECORD, RESULT_SCHEMA, canonical, compare, main


class DriverTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="sigma driver with spaces ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.engine = {"implementation": "test-native", "artifact_sha256": "a" * 64, "source_commit": "b" * 40}
        self.expected = {"context": {"hex": "0000ff"}, "states": [{"hex": "010203"}], "rounds": 2}
        (self.root / "expected.json.gz").write_bytes(gzip.compress(canonical(self.expected).encode(), mtime=0))
        self.fixture = self.root / "cases.jsonl"
        self.fixture.write_text("".join(canonical(dict(schema=FIXTURE_SCHEMA, case_id=case_id,
                                      expected_file="expected.json.gz")) + "\n" for case_id in ("one", "two")))
        self.results = self.root / "results.jsonl"
        self.seal()

    def seal(self):
        files = {}
        for path in (self.fixture, self.root / "expected.json.gz"):
            data = path.read_bytes()
            files[path.name] = {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        (self.root / "manifest.json").write_text(json.dumps({"schema": "sigma-conformance-manifest-v1", "files": files}))

    def row(self, case_id):
        return dict(schema=RESULT_SCHEMA, case_id=case_id, engine=self.engine, status="ok", outputs=self.expected)

    def check(self, rows):
        self.results.write_text("".join(canonical(row) + "\n" for row in rows))
        return compare(self.fixture, self.results, self.engine)

    def test_exact_complete_results_allow_arbitrary_order(self):
        self.assertEqual(self.check([self.row("two"), self.row("one")]), {"status": "ok", "cases": 2})

    def test_incorrect_response_rejected_with_first_field(self):
        wrong = self.row("one")
        wrong["outputs"] = {**self.expected, "states": [{"hex": "010204"}]}
        result = self.check([wrong, self.row("two")])
        self.assertEqual(result["reason"], "different-result")
        self.assertEqual(result["path"], "outputs.states[0].hex")

    def test_omitted_response_rejected(self):
        self.assertEqual(self.check([self.row("one")])["reason"], "missing-result")

    def test_repeated_response_rejected(self):
        self.assertEqual(self.check([self.row("one"), self.row("one")])["reason"], "duplicate-result")

    def test_wrong_engine_rejected(self):
        wrong = self.row("one")
        wrong["engine"] = {**self.engine, "implementation": "python-fallback"}
        self.assertEqual(self.check([wrong])["reason"], "wrong-engine")

    def test_extra_case_and_non_success_rejected(self):
        self.assertEqual(self.check([self.row("unexpected")])["reason"], "unexpected-result")
        wrong = self.row("one")
        wrong["status"] = "skipped"
        self.assertEqual(self.check([wrong])["reason"], "non-success-result")

    def test_boolean_cannot_substitute_integer(self):
        wrong = self.row("one")
        wrong["outputs"] = {**self.expected, "rounds": True}
        self.assertEqual(self.check([wrong])["reason"], "different-result")

    def test_duplicate_or_empty_fixture_rejected(self):
        content = self.fixture.read_text().splitlines()[0] + "\n"
        self.fixture.write_text(content * 2)
        self.seal()
        self.assertEqual(self.check([])["reason"], "invalid-input")
        self.fixture.write_text("")
        self.seal()
        self.assertEqual(self.check([])["reason"], "invalid-input")

    def test_expectation_path_cannot_escape_fixture_directory(self):
        self.fixture.write_text(canonical(dict(schema=FIXTURE_SCHEMA, case_id="one", expected_file="../escape.gz")) + "\n")
        self.seal()
        self.assertEqual(self.check([self.row("one")])["reason"], "invalid-input")

    def test_changed_frozen_expectation_is_rejected(self):
        (self.root / "expected.json.gz").write_bytes(gzip.compress(b"{}", mtime=0))
        self.assertEqual(self.check([self.row("one")])["reason"], "invalid-input")

    def test_large_sparse_expectation_rejected_before_whole_file_read(self):
        with (self.root / "expected.json.gz").open("r+b") as target:
            target.truncate(64 * 1024 * 1024)
        with mock.patch.object(Path, "read_bytes", side_effect=AssertionError("unbounded file read")):
            result = self.check([self.row("one")])
        self.assertEqual(result["reason"], "invalid-input")
        self.assertIn("size mismatch before reading", result["detail"])

    def test_large_sparse_manifest_rejected_before_json_read(self):
        with (self.root / "manifest.json").open("r+b") as target:
            target.truncate(MAX_RECORD + 1)
        result = self.check([self.row("one")])
        self.assertEqual(result["reason"], "invalid-input")
        self.assertIn("manifest exceeds", result["detail"])

    def test_non_object_and_non_finite_json_rejected(self):
        for raw in ("[]\n", '{"case_id":NaN}\n', '{"case_id":"one","case_id":"two"}\n'):
            self.results.write_text(raw)
            self.assertEqual(compare(self.fixture, self.results, self.engine)["reason"], "invalid-input")

    def test_non_object_manifest_rejected(self):
        (self.root / "manifest.json").write_text("[]")
        self.assertEqual(self.check([self.row("one")])["reason"], "invalid-input")

    def test_original_diagnostic_is_never_replaced(self):
        self.check([])
        engine = self.root / "engine.json"
        engine.write_text(json.dumps(self.engine))
        diagnostic = self.root / "first-failure.json"
        command = ["--fixtures", str(self.fixture), "--results", str(self.results),
                   "--engine", str(engine), "--diagnostic", str(diagnostic)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(command), 1)
            first = diagnostic.read_bytes()
            self.check([self.row("one"), self.row("two")])
            self.assertEqual(main(command), 2)
        self.assertEqual(diagnostic.read_bytes(), first)

    def test_deep_json_preserves_first_diagnostic(self):
        self.results.write_text('{"nested":' + "[" * 10000 + "0" + "]" * 10000 + "}\n")
        engine = self.root / "engine.json"
        engine.write_text(json.dumps(self.engine))
        diagnostic = self.root / "deep-failure.json"
        command = ["--fixtures", str(self.fixture), "--results", str(self.results),
                   "--engine", str(engine), "--diagnostic", str(diagnostic)]
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(command), 1)
            first = diagnostic.read_bytes()
            self.assertEqual(main(command), 2)
        self.assertEqual(json.loads(first)["reason"], "invalid-input")
        self.assertEqual(diagnostic.read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
