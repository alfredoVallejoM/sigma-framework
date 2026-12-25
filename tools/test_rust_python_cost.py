"""Functional checks of the A/D client, without acquiring cost measurements."""
import gzip
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('sigma_python_cost', ROOT / 'benchmarks/native/python_client.py')
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class PythonCostClientTests(unittest.TestCase):
    def test_all_operation_routes_match_the_original_known_answers(self):
        fixtures = ROOT / 'conformance/fixtures'
        manifest = json.loads((fixtures / 'manifest.json').read_bytes())
        cases = [json.loads(line) for line in (fixtures / 'cases.jsonl').read_text().splitlines()]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'message.bin'
            for case in (case for case in cases if case['case_class'] == 'original-kat'):
                raw = (fixtures / case['expected_file']).read_bytes()
                self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest['files'][case['expected_file']]['sha256'])
                expected = bytes.fromhex(json.loads(gzip.decompress(raw))['digest']['hex'])
                message = bytes.fromhex(case['input']['message']['hex'])
                context = client.sigma.Context.from_bytes(bytes.fromhex(case['input']['context_hex']))
                path.write_bytes(message)
                for name in sorted(client.OPERATIONS):
                    with self.subTest(suite=context.suite_id, operation=name):
                        wire, verdict = client.operation(name, context, message, path, expected, None, 4096)
                        self.assertTrue(verdict)
                        self.assertEqual(wire, None if name in ('structure_from_wire', 'verify_from_wire') else expected)
                self.assertFalse(client.operation('verify_from_wire', context,
                    message + b'changed', path, expected, None, 0)[1])

    def test_invalid_controls_fail_before_input_read_or_timing(self):
        cases = [[], ['bad', '-', '-', '-', 'serial', '1', '0'],
            ['hash_bytes', '-', '-', '-', 'serial', '0', '0'],
            ['incremental', '-', '-', '-', 'serial', '1', '3'],
            ['hash_reader', '-', '-', '-', 'serial', '2', '0'],
            ['observe_hash_bytes', '-', '-', '-', 'serial', '2', '0'],
            ['hash_bytes', '-', '-', '-', 'other', '1', '0']]
        for args in cases:
            with self.subTest(args=args), self.assertRaises(ValueError):
                client.run(args)

    def test_observed_route_excludes_warmups_and_does_not_capture_inputs(self):
        from sigma.instrumentation import active_capture, count_primitives
        context = client.sigma.Context.for_suite(client.sigma.Suite.DEEP,
            salt=b'', challenge=b'', application_context=b'')
        with count_primitives() as expected:
            wire = client.sigma.hash_bytes(b'abc', context).to_bytes()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'context').write_bytes(context.to_bytes())
            (root / 'message').write_bytes(b'abc')
            result = client.run(['observe_hash_bytes', str(root / 'context'),
                str(root / 'message'), '-', 'serial', '1', '0'])
        self.assertEqual(result['counts'], client.count_rows(expected.counts))
        self.assertEqual(result['wire_hex'], wire.hex())
        self.assertIsNone(active_capture())
        physical = getattr(expected, 'physical_counts', None)
        self.assertEqual(result['physical_counts'],
            None if physical is None else client.count_rows(physical))


if __name__ == '__main__':
    print('Functional client checks only; Sigma:', client.sigma.__file__, 'prefix:', sys.prefix)
    unittest.main()
