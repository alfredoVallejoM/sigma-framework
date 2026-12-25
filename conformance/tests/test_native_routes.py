import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from conformance.native import (FIXED_BUILD_INPUTS, NATIVE_CRATES, ROOT, binary_build_id,
                                candidate_sources, expected_build_id, selected_cases)


class OperationalRunnerTests(unittest.TestCase):
    def test_selects_exact_original_814_routes_without_kats_windows_or_large_cases(self):
        _, cases = selected_cases(ROOT / "conformance/fixtures/cases.jsonl", "routes", set())
        self.assertEqual(len(cases), 814)
        self.assertEqual(len({case["case_id"] for case in cases}), 814)
        self.assertEqual({case["case_class"] for case in cases}, {"engineering-independent-reference"})
        self.assertTrue(all(case["case_id"].startswith("baseline/") for case in cases))
        selected = cases[0]["case_id"]
        _, subset = selected_cases(ROOT / "conformance/fixtures/cases.jsonl", "routes", {selected})
        self.assertEqual([case["case_id"] for case in subset], [selected])

    def test_inventory_includes_all_crates_and_rejects_uncommitted_source(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = set(FIXED_BUILD_INPUTS)
            for crate in NATIVE_CRATES:
                paths.update((f"crates/{crate}/Cargo.toml", f"crates/{crate}/src/lib.rs"))
            for name in paths:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.encode())
            committed = "\0".join(sorted(paths)) + "\0"
            with patch("conformance.native.ROOT", root), patch("conformance.native.subprocess.check_output", return_value=committed), patch("conformance.native.subprocess.run"):
                result = candidate_sources()
                self.assertEqual(set(result), paths)
                (root / "crates/sigma-cli/src/uncommitted.rs").write_text("fn uncommitted() {}")
                with self.assertRaisesRegex(ValueError, "untracked"):
                    candidate_sources()

    def test_build_identity_binds_content_order_target_and_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "b").write_bytes(b"second")
            (root / "a").write_bytes(b"first")
            sources = {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in ("b", "a")}
            with patch("conformance.native.ROOT", root):
                expected = expected_build_id(sources, "x86_64-unknown-linux-gnu", "release")
                self.assertEqual(expected_build_id(dict(reversed(list(sources.items()))), "x86_64-unknown-linux-gnu", "release"), expected)
                self.assertNotEqual(expected_build_id(sources, "aarch64-unknown-linux-gnu", "release"), expected)
                self.assertNotEqual(expected_build_id(sources, "x86_64-unknown-linux-gnu", "debug"), expected)
                (root / "a").write_bytes(b"changed")
                with self.assertRaisesRegex(ValueError, "input changed"):
                    expected_build_id(sources, "x86_64-unknown-linux-gnu", "release")

    def test_binary_identity_query_is_bounded_and_validated(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "identity with spaces"
            path.write_text("#!/bin/sh\nprintf '%s\\n' '" + "a" * 64 + "'\n")
            path.chmod(0o700)
            self.assertEqual(binary_build_id(path), "a" * 64)
            path.write_text("#!/bin/sh\nprintf '%s\\n' '" + "b" * 200 + "'\n")
            with self.assertRaisesRegex(ValueError, "bounded build identity"):
                binary_build_id(path)


if __name__ == "__main__":
    unittest.main()
