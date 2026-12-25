import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from conformance.driver import expected_outputs
from conformance.generate import source_manifest
from conformance.native import selected_cases
from tools.rust_c_conformance import ROOT, field_difference, parse_response, result_info, run_negatives
from tools.rust_wrapper_conformance import negative_fixtures


class CTransportTests(unittest.TestCase):
    def test_first_disagreement_preserves_offset_and_lengths(self):
        key = (7, 3, 0)
        for actual, offset in [(b"abX", 2), (b"ab", 2), (b"abcd", 3)]:
            difference = field_difference({key: b"abc"}, {key: actual})
            self.assertEqual(difference['offset'], offset)
            self.assertEqual(difference['actual_length'], len(actual))
        self.assertEqual(field_difference({key: b"abc"}, {key: b"abc"}), None)

    def test_duplicates_missing_metadata_and_malformed_fields_are_rejected(self):
        for raw in [b"1 0 0 aa\n", b"info 1 2 3 4 0\ninfo 1 2 3 4 0\n",
                    b"info 1 2 3 4 0\n1 0 0 aa\n1 0 0 aa\n",
                    b"info 1 2 3 4 0\n1 0 0 AA\n", b"info 1 2 3 4 0\n1 0 00\n"]:
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                parse_response(raw)

    def test_empty_fields_and_direct_hash_are_unambiguous(self):
        info, direct, fields = parse_response(b"direct aa\ninfo 1 2 3 4 0\n1 0 0 aa\n2 0 0 \n")
        self.assertEqual(info, (1, 2, 3, 4, 0))
        self.assertEqual(direct, b"\xaa")
        self.assertEqual(fields, {(1, 0, 0): b"\xaa", (2, 0, 0): b""})

    def test_large_metadata_comes_from_all_twelve_sealed_parameter_packets(self):
        manifest, cases = selected_cases(ROOT / "conformance/fixtures/cases.jsonl", "large", set())
        self.assertEqual(len(cases), 12)
        for case in cases:
            expected = expected_outputs(ROOT / "conformance/fixtures", case, manifest)
            info = result_info(expected, case, False)
            self.assertEqual(info[0], case["input"]["suite_id"])
            self.assertEqual(info[3:], (case["input"]["message"]["size"], 0))
            self.assertGreater(info[1], 0)
            self.assertGreater(info[2], 0)
            with self.assertRaises(ValueError):
                result_info({"parameters": {"hex": expected["parameters"]["hex"] + "00"}}, case, False)

    def test_exact_original_negative_arguments_and_verdicts(self):
        manifest, fixtures = negative_fixtures()
        expected = []
        for fixture in fixtures:
            expected.extend((case_id, "--inspect", [wire], b"status 2\n")
                            for case_id, wire in fixture["structural"])
            expected.extend((case_id, "--verify", [context, message, wire], b"status 0\nmatch 0\n")
                            for case_id, message, wire, context in fixture["full"])
        calls = []
        def fake(argv, *, cwd, env, stdout, stderr):
            case_id, mode, blobs, response = expected[len(calls)]
            self.assertEqual(env, {"PATH": "", "LANG": "C"})
            self.assertEqual(list(Path(cwd).iterdir()), [])
            self.assertEqual(argv[1], mode)
            if mode == "--inspect":
                self.assertEqual(argv[2], "1")
                actual = [Path(argv[3]).read_bytes()]
            else:
                self.assertEqual(argv[4], "1")
                actual = [Path(argv[index]).read_bytes() for index in (2, 3, 5)]
            self.assertEqual(actual, blobs)
            calls.append(case_id)
            stdout.write(response)
            return SimpleNamespace(returncode=0)
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "fake-client"
            binary.write_bytes(b"not a compiled client")
            destination = Path(folder) / "run"
            original = source_manifest()
            with patch("tools.rust_c_conformance.source_manifest", return_value=original), \
                    patch("tools.rust_c_conformance.subprocess.run", side_effect=fake):
                receipt = run_negatives(binary, destination)
            self.assertEqual(calls, manifest["cases"])
            self.assertEqual(receipt["selected_case_ids"], calls)
            self.assertEqual((receipt["syntax_rejections"], receipt["verification_mismatches"]), (36, 12))
            self.assertEqual(len((destination / "results.jsonl").read_text().splitlines()), 48)
            self.assertTrue(all(json.loads(row)["verdict"] == "PASS"
                for row in (destination / "results.jsonl").read_text().splitlines()))
            self.assertFalse((destination / "first-diagnostic.json").exists())

    def test_first_negative_disagreement_preserves_case_and_raw_streams(self):
        manifest, _ = negative_fixtures()
        def fake(argv, *, stdout, stderr, **kwargs):
            stdout.write(b"status 0\n")
            stderr.write(b"first native diagnostic\n")
            return SimpleNamespace(returncode=0)
        with tempfile.TemporaryDirectory() as folder:
            binary = Path(folder) / "fake-client"
            binary.write_bytes(b"not a compiled client")
            destination = Path(folder) / "run"
            original = source_manifest()
            with patch("tools.rust_c_conformance.source_manifest", return_value=original), \
                    patch("tools.rust_c_conformance.subprocess.run", side_effect=fake), self.assertRaises(ValueError):
                run_negatives(binary, destination)
            diagnostic = json.loads((destination / "first-diagnostic.json").read_text())
            self.assertEqual(diagnostic["case_id"], manifest["cases"][0])
            self.assertEqual(diagnostic["completed"], [])
            self.assertEqual(diagnostic["difference"]["offset"], 7)
            self.assertEqual((destination / "responses/0000.stderr").read_bytes(), b"first native diagnostic\n")
            self.assertEqual(len((destination / "results.jsonl").read_text().splitlines()), 1)
            self.assertEqual(json.loads((destination / "results.jsonl").read_text())["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
