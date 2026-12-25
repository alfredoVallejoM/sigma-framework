import argparse
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from conformance.driver import canonical, records, strict_json
from conformance.native import materialize_input, run, sha256


class NativeRunnerTests(unittest.TestCase):
    def test_cached_input_is_rechecked_by_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            message = b"frozen"
            case = {"input":{"message":{"size":len(message), "sha256":hashlib.sha256(message).hexdigest(), "hex":message.hex()}}}
            path = materialize_input(case, root, {}, root)
            self.assertEqual(path.read_bytes(), message)
            path.chmod(0o644)
            path.write_bytes(b"thawed")
            with self.assertRaisesRegex(ValueError, "cached message identity"):
                materialize_input(case, root, {}, root)

    def make_run(self, folder, *, wrong=False):
        root = Path(folder)
        fixtures = root / "fixtures"
        fixtures.mkdir()
        (fixtures / "cases.jsonl").write_text("")
        (fixtures / "manifest.json").write_text(canonical({"schema":"sigma-conformance-manifest-v1", "files":{"cases.jsonl":sha256(fixtures / "cases.jsonl")}}))
        codecs = root / "codecs"
        codecs.mkdir()
        case = {"case_id":"codec/context/test/000", "parser":"context", "mutation_class":"test", "index":0,
                "input_hex":"00", "input_sha256":hashlib.sha256(b"\0").hexdigest(),
                "expected":{"accepted":False, "canonical_hex":None}}
        (codecs / "cases.jsonl").write_text(canonical(case) + "\n")
        (codecs / "manifest.json").write_text(canonical({"schema":"sigma-conformance-codec-manifest-v1", "files":{"cases.jsonl":sha256(codecs / "cases.jsonl")}}))
        binary = root / "candidate"
        binary.write_text('''#!/usr/bin/env python3
import hashlib, json, pathlib, sys
engine = {"implementation":"rust-core-native-test", "artifact_sha256":hashlib.sha256(pathlib.Path(sys.argv[0]).read_bytes()).hexdigest(), "source_commit":sys.argv[1]}
for line in sys.stdin:
    request = json.loads(line)
    assert set(request) == {"schema", "case_id", "mode", "parser", "input_hex"}
    assert request["input_hex"] == "00"
    print(json.dumps({"schema":"sigma-conformance-result-v1", "case_id":request["case_id"], "engine":engine, "status":"ok", "outputs":{"accepted":WRONG, "canonical_hex":None}}), flush=True)
'''.replace("WRONG", repr(wrong)))
        binary.chmod(0o755)
        return argparse.Namespace(run=root / "run", binary=binary, fixtures=fixtures / "cases.jsonl", codecs=codecs / "cases.jsonl",
                                  group="codec", case_id=[case["case_id"]])

    def test_runner_binds_copied_binary_and_sends_only_raw_codec_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.make_run(folder)
            with patch("conformance.native.source_manifest", return_value={}), patch("conformance.native.candidate_sources", return_value={"source":"frozen"}):
                receipt = run(args)
            self.assertEqual(receipt["cases"], 1)
            self.assertEqual(receipt["engine"]["artifact_sha256"], sha256(args.run / "native-conformance")["sha256"])
            self.assertEqual(receipt["comparison"]["status"], "ok")
            request, = records(args.run / "native-requests.jsonl")
            self.assertNotIn("expected", request)
            self.assertFalse((args.run / "first-diagnostic.json").exists())
            with self.assertRaises(FileExistsError):
                run(args)

    def test_first_disagreement_keeps_raw_stdout_and_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.make_run(folder, wrong=True)
            cases = list(records(args.codecs))
            second = {**cases[0], "case_id":"codec/context/test/001", "index":1}
            args.codecs.write_text("".join(canonical(case) + "\n" for case in [*cases, second]))
            manifest = args.codecs.parent / "manifest.json"
            data = strict_json(manifest.read_text())
            data["files"]["cases.jsonl"] = sha256(args.codecs)
            manifest.write_text(canonical(data))
            args.case_id.append(second["case_id"])
            with patch("conformance.native.source_manifest", return_value={}), patch("conformance.native.candidate_sources", return_value={}):
                with self.assertRaisesRegex(ValueError, "immediate native outputs"):
                    run(args)
            diagnostic = args.run / "first-diagnostic.json"
            first = diagnostic.read_bytes()
            self.assertEqual(strict_json(first)["status"], "error")
            self.assertEqual(strict_json(first)["path"], "outputs.accepted")
            self.assertEqual(len(list(records(args.run / "native-requests.jsonl"))), 1)
            self.assertEqual(len(list(records(args.run / "native-results.jsonl"))), 1)
            self.assertIn(b'"accepted": true', (args.run / "native-results.jsonl").read_bytes())
            with self.assertRaises(FileExistsError):
                run(args)
            self.assertEqual(diagnostic.read_bytes(), first)


if __name__ == "__main__":
    unittest.main()
