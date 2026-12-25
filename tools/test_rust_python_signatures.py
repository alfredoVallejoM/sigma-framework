"""The parity gate checks frozen interfaces, rather than ported module bytes."""

import copy
from pathlib import Path
import tempfile
import unittest

from tools.rust_python_signatures import authenticate_reference, compare


class RuntimeSignatures(unittest.TestCase):
    def setUp(self):
        self.expected = {"modules": {
            "sigma.one": {"sha256": "original", "exports": ["public"],
                          "signatures": {"public": "(value: int = 3) -> bytes",
                                         "_helper": "(x)", "Value.method": "(self)"}},
            "sigma.two": {"sha256": "other", "exports": None,
                          "signatures": {"function": "(flag=False)"}},
        }}
        self.actual = copy.deepcopy(self.expected)

    def test_module_bytes_and_extra_private_implementation_do_not_change_original_contract(self):
        self.actual["modules"]["sigma.one"]["sha256"] = "native-wrapper"
        self.actual["modules"]["sigma.one"]["signatures"]["_new_helper"] = "(value)"
        result = compare(self.expected, self.actual)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["expected_signatures"], 4)
        self.assertEqual(len(result["additional_implementation_signatures"]), 1)

    def test_missing_module_lists_its_original_entries(self):
        del self.actual["modules"]["sigma.one"]
        result = compare(self.expected, self.actual)
        self.assertEqual(result["missing_modules"], ["sigma.one"])
        self.assertEqual(len(result["missing_signatures"]), 3)
        self.assertEqual(result["status"], "FAIL")

    def test_missing_private_helper_and_method_are_required(self):
        del self.actual["modules"]["sigma.one"]["signatures"]["_helper"]
        del self.actual["modules"]["sigma.one"]["signatures"]["Value.method"]
        result = compare(self.expected, self.actual)
        self.assertEqual({row["name"] for row in result["missing_signatures"]},
                         {"_helper", "Value.method"})
        self.assertEqual(result["status"], "FAIL")

    def test_defaults_and_annotations_are_compared_without_rewriting(self):
        self.actual["modules"]["sigma.one"]["signatures"]["public"] = "(value: 'int' = 4) -> 'bytes'"
        result = compare(self.expected, self.actual)
        self.assertEqual(result["status"], "FAIL")
        self.assertEqual(result["different_signatures"], [{
            "module": "sigma.one", "name": "public",
            "expected": "(value: int = 3) -> bytes",
            "actual": "(value: 'int' = 4) -> 'bytes'",
        }])

    def test_exports_include_order_and_absence_of_all(self):
        self.actual["modules"]["sigma.one"]["exports"] = ["public", "extra"]
        self.actual["modules"]["sigma.two"]["exports"] = []
        result = compare(self.expected, self.actual)
        self.assertEqual(len(result["different_exports"]), 2)
        self.assertEqual(result["status"], "FAIL")

    def test_reference_requires_original_bytes_and_isolated_import(self):
        with tempfile.TemporaryDirectory() as temporary:
            reference = copy.deepcopy(self.expected)
            reference.update(prefix=temporary, package_root=str(Path(temporary) / 'site-packages/sigma'))
            for name in reference['modules']:
                reference['modules'][name]['file'] = name + '.py'
                self.expected['modules'][name]['file'] = name + '.py'
            # Generated runtime signatures may change with Python; source bytes
            # must remain the frozen originals before using such a baseline.
            reference['modules']['sigma.one']['signatures']['public'] = '(generated_on_other_python)'
            self.assertEqual(authenticate_reference(self.expected, reference), [])
            reference['modules']['sigma.one']['sha256'] = 'edited-original'
            issues = authenticate_reference(self.expected, reference)
            self.assertEqual(issues[0]['kind'], 'reference-source-mismatch')
            reference['package_root'] = '/different-checkout/sigma'
            self.assertEqual(authenticate_reference(self.expected, reference)[0]['kind'], 'reference-origin')


if __name__ == "__main__":
    unittest.main()
