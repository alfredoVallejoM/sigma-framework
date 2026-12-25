"""Transport failures must preserve the complete first counterexample."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_wrapper_conformance as checker


class WrapperTransportTests(unittest.TestCase):
    def test_exact_authenticated_original_negative_inventory(self):
        manifest, suites = checker.negative_fixtures()
        self.assertEqual([row['suite'] for row in suites], [0x0321,0x0323,0x0324])
        self.assertEqual(sum(len(row['structural']) for row in suites), 36)
        self.assertEqual(sum(len(row['full']) for row in suites), 12)
        self.assertEqual(len(manifest['cases']), len(set(manifest['cases'])))
        self.assertTrue(all(name.startswith('negative/') for name in manifest['cases']))

    def test_duplicate_contract_response_is_rejected(self):
        with self.assertRaises(ValueError):
            checker.contract_results(b'contract close 6 0\ncontract close 6 0\n')

    def test_first_mismatch_preserves_full_stdout_stderr_before_comparing(self):
        artifact = checker.ROOT.parent.parent / '.sigma-runtime/rust/artifacts/python-native-20261225-2'
        # ROOT is a worktree under .sigma-worktrees, so use its known shared ancestor.
        self.assertTrue((artifact / 'manifest.json').is_file())
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            cpp, go = root/'cpp',root/'go';cpp.write_bytes(b'fake cpp');go.write_bytes(b'fake go')
            outgoing, errors = b'status 0\nwire 00\n', b'complete stderr including a final line\n'
            original_run = subprocess.run
            def execute(arguments, **kwargs):
                if arguments[0] not in (str(cpp),str(go)):
                    return original_run(arguments,**kwargs)
                kwargs['stdout'].write(outgoing);kwargs['stderr'].write(errors)
                return subprocess.CompletedProcess(arguments,0)
            with patch.object(checker,'common_run',return_value={}), patch.object(checker.subprocess,'run',side_effect=execute):
                with self.assertRaisesRegex(ValueError,'first offset'):
                    checker.run({'C++':cpp,'Go':go},artifact,root/'run')
            run = root/'run'
            self.assertEqual((run/'responses/0000.stdout').read_bytes(),outgoing)
            self.assertEqual((run/'responses/0000.stderr').read_bytes(),errors)
            diagnostic=json.loads((run/'first-diagnostic.json').read_text())
            self.assertEqual(diagnostic['completed'],[])
            self.assertEqual(diagnostic['response_index'],0)
            self.assertEqual(diagnostic['difference']['reason'],'field-bytes')
            self.assertGreater(diagnostic['difference']['expected_length'],len(outgoing))
            self.assertEqual(diagnostic['difference']['actual_length'],len(outgoing))
            self.assertEqual(len((run/'supplemental-results.jsonl').read_text().splitlines()),1)


if __name__ == '__main__': unittest.main()
