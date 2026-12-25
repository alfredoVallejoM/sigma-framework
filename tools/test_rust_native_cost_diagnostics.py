"""Small fake providers/transports only; no real cost acquisition or compilation."""
from __future__ import annotations

import copy
import fcntl
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.native import python_diagnostics as client
from tools import rust_native_cost_diagnostics as diagnostic
from tools.rust_native_cost import append_record, canonical, identity, load_json, records, write_new


class Digest:
    def __init__(self, value):
        self.value = value

    def to_bytes(self):
        return b'wire:' + self.value


class Hasher:
    def __init__(self, context, **options):
        self.value = b''

    def update(self, value):
        self.value += value

    def checkpoint(self):
        return SimpleNamespace(offset=len(self.value), digest=Digest(self.value), provisional=True)

    def finalize(self):
        return Digest(self.value)

    @property
    def rolled_to_disk(self):
        return len(self.value) > 2

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def fake_api():
    calls = []
    def reader(source, context, **options):
        value = bytearray()
        while chunk := source.read(options.get('read_size', 2)):
            value.extend(chunk)
        return Digest(bytes(value))
    sigma = SimpleNamespace(Context=SimpleNamespace(from_bytes=lambda data: data),
        Hasher=Hasher, hash_reader=reader, evaluate=lambda message, context: Digest(message))
    def operation(name, context, message, path, evidence, backend, chunk):
        calls.append((name, backend, chunk))
        return Digest(path.read_bytes() if name == 'hash_file_snapshot' else message).to_bytes(), True
    return {'sigma': sigma, 'operation': operation, 'ThreadDeepBranchBackend': lambda n: ('threads', n),
            'ProcessDeepBranchBackend': lambda n: ('processes', n)}, calls


class DiagnosticsContracts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='sigma-diag-fake-')
        self.addCleanup(temporary.cleanup); self.root = Path(temporary.name)
        self.context, self.message = self.root / 'context', self.root / 'message'
        self.context.write_bytes(b'context'); self.message.write_bytes(b'abcd')
        self.api, self.calls = fake_api()

    def test_all_public_route_adapters_and_complete_outside_timer_wire_check(self):
        routes = ['bytes', 'file', 'reader-4096', 'reader-65536', 'incremental-1', 'incremental-4096',
                  'incremental-1048576', 'thread-2', 'thread-4', 'process-2', 'process-4']
        vector = dict(case_id='fake/vector', context=str(self.context), message=str(self.message), routes=routes)
        values = []
        module = SimpleNamespace(digest_from_evaluation=lambda value: value)
        with patch.object(client, 'emit', side_effect=values.append), patch.dict(sys.modules, {'sigma.outputs.digest': module}):
            client.consumer(self.api, {'vectors': [vector]})
        expected = [{**vector, 'wire_hex': Digest(b'abcd').to_bytes().hex()}]
        diagnostic.validate_routes(values, expected)
        self.assertIn(('incremental', None, 1), self.calls)
        self.assertIn(('hash_bytes', ('processes', 4), 0), self.calls)
        changed = copy.deepcopy(values); changed[3]['wire_hex'] = Digest(b'abce').to_bytes().hex()
        with self.assertRaisesRegex(ValueError, 'wire differs') as caught:
            diagnostic.validate_routes(changed, expected)
        self.assertEqual(caught.exception.difference['offset'], 8)
        with self.assertRaisesRegex(ValueError, 'omitted/repeated'):
            diagnostic.validate_routes(values[:-1], expected)

    def test_one_continuing_hasher_matches_independent_prefix_reference_and_final(self):
        request = dict(context=str(self.context), message=str(self.message), offsets=[1, 2, 3, 4])
        reference, measured = [], []
        with patch.object(client, 'emit', side_effect=reference.append):
            client.checkpoints(self.api, request, reference=True)
        with patch.object(client, 'emit', side_effect=measured.append):
            client.checkpoints(self.api, request)
        diagnostic.validate_checkpoints(measured, reference, request['offsets'], timed=True)
        self.assertEqual(len(reference), 5)
        self.assertEqual(measured[-1]['checkpoints'], 4)
        self.assertTrue(measured[-1]['rolled_to_disk'])
        self.assertEqual(bytes.fromhex(reference[0]['wire_hex']), b'wire:a')
        self.assertEqual(reference[-1]['wire_hex'], reference[-2]['wire_hex'])
        altered = copy.deepcopy(measured); altered[0]['offset'] = 0
        with self.assertRaisesRegex(ValueError, 'offset differs'):
            diagnostic.validate_checkpoints(altered, reference, request['offsets'], timed=True)
        request['offsets'] = [1, 2, 3]
        with self.assertRaisesRegex(ValueError, 'end at the full'):
            client.checkpoints(self.api, request)

    def test_prefix_reader_and_python_profile_are_bounded_and_honestly_labelled(self):
        reader = client.PrefixReader(io.BytesIO(b'abcd'), 2)
        self.assertEqual(reader.read(100), b'ab')
        self.assertEqual(reader.read(100), b'')
        values, path = [], self.root / 'profile.pstats'
        with patch.object(client, 'emit', side_effect=values.append):
            client.functional(self.api, dict(context=str(self.context), message=str(self.message)), path)
        self.assertTrue(path.is_file())
        self.assertEqual(values[0]['wire_hex'], b'wire:abcd'.hex())
        self.assertIn('no Rust engine', values[0]['profile_scope'])

    def test_total_elapsed_must_be_present_positive_integer_for_both_sessions(self):
        vector = dict(case_id='fake', routes=['file'], wire_hex=b'wire:abcd'.hex())
        consumer = [dict(kind='route', case_id='fake', route='file', elapsed_ns=1, wire_hex=vector['wire_hex']),
                    dict(kind='consumer-total', vectors=1, routes=1, elapsed_ns=1)]
        reference = [dict(kind='checkpoint', offset=4, provisional=True, wire_hex=vector['wire_hex']),
                     dict(kind='finalize', offset=4, wire_hex=vector['wire_hex'])]
        checkpoint = [{**value, 'elapsed_ns': 1} for value in reference]
        checkpoint.append(dict(kind='checkpoint-total', size=4, checkpoints=1, elapsed_ns=1))
        for value in (None, 0, -1, True, '1', 1.0):
            for kind, good in (('consumer', consumer), ('checkpoint', checkpoint)):
                changed = copy.deepcopy(good)
                if value is None:
                    del changed[-1]['elapsed_ns']
                else:
                    changed[-1]['elapsed_ns'] = value
                with self.subTest(kind=kind, value=value), self.assertRaisesRegex(ValueError, 'total elapsed'):
                    if kind == 'consumer':
                        diagnostic.validate_routes(changed, [vector])
                    else:
                        diagnostic.validate_checkpoints(changed, reference, [4], timed=True)
        diagnostic.validate_routes(consumer, [vector])
        diagnostic.validate_checkpoints(checkpoint, reference, [4], timed=True)

    def test_prebuilt_verify_parses_outside_clock_and_checks_wire_and_verdict(self):
        events, values = [], []
        evidence = self.root / 'evidence'; evidence.write_bytes(b'wire:abcd')
        class Prebuilt:
            def to_bytes(self):
                events.append('wire'); return b'wire:abcd'
        self.api['sigma'].Context = SimpleNamespace(from_bytes=lambda data: events.append('context') or data)
        self.api['sigma'].Digest = SimpleNamespace(from_bytes=lambda data: events.append('digest') or Prebuilt())
        self.api['sigma'].verify = lambda *args, **kwargs: events.append('verify') or True
        def clock():
            events.append('clock'); return len(events)
        request = dict(case_id='p7/fake', context=str(self.context), message=str(self.message), evidence=str(evidence))
        with patch.object(client, 'emit', side_effect=values.append), patch.object(client, 'perf_counter_ns', side_effect=clock):
            client.prebuilt_verify(self.api, request)
        self.assertEqual(events, ['context', 'digest', 'wire', 'clock', 'verify', 'clock'])
        case = {'case_id': request['case_id'], 'wire_hex': b'wire:abcd'.hex()}
        diagnostic.validate_prebuilt(values, case)
        for value in (False, 1, None):
            changed = copy.deepcopy(values); changed[0]['verdict'] = value
            with self.subTest(verdict=value), self.assertRaisesRegex(ValueError, 'verdict'):
                diagnostic.validate_prebuilt(changed, case)
        changed = copy.deepcopy(values); changed[0]['wire_hex'] = b'wire:abce'.hex()
        with self.assertRaisesRegex(ValueError, 'wire differs') as caught:
            diagnostic.validate_prebuilt(changed, case)
        self.assertEqual(caught.exception.difference['offset'], 8)

    def test_prepare_prebuilt_uses_six_original_parent_cases_and_copies_before_cleanup(self):
        destination = self.root / 'supplement'; destination.mkdir()
        (destination / 'corpus').mkdir(); (destination / 'requests').mkdir()
        parent_dir = self.root / 'parent'; parent_dir.mkdir(); (parent_dir / 'work').mkdir()
        cells, blocks, calls = [], [], []
        for suite in ('0321', '0323', '0324'):
            for size in (8192, 1 << 20):
                key = f'P7/{suite}/{size}/verify_from_wire'
                cells.append(dict(work='P7', suite=suite, size=size, operation='verify_from_wire', cell_id=key))
                blocks.append(dict(cell_id=key, block_id=key + '/00', case_id=key + '/case', repetition=0))
        def prepare_case(phase, block):
            calls.append((phase, block['block_id']))
            cell = next(cell for cell in cells if cell['cell_id'] == block['cell_id'])
            message = b'x' * cell['size']
            for name, value in (('message', message), ('context', b'context'), ('evidence', b'wire')):
                (parent_dir / 'work' / (name + '.bin')).write_bytes(value)
            return dict(input_sha256=hashlib.sha256(message).hexdigest(), context_hex=b'context'.hex(), wire_hex=b'wire'.hex())
        parent = SimpleNamespace(directory=parent_dir, plan={'cells': cells, 'blocks': blocks}, prepare_case=prepare_case)
        cases = diagnostic.prepare_prebuilt(parent, destination)
        self.assertEqual(len(cases), 6)
        self.assertEqual(len(calls), 6)
        self.assertTrue(all(phase == 'confirmation' for phase, _ in calls))
        self.assertEqual({(case['suite'], case['size']) for case in cases},
                         {(suite, size) for suite in ('0321', '0323', '0324') for size in (8192, 1 << 20)})
        self.assertFalse(list((parent_dir / 'work').iterdir()))
        for case in cases:
            request = load_json(case['request'])
            self.assertNotIn('wire_hex', request)
            self.assertEqual(identity(request['message'])['bytes'], case['size'])
            self.assertEqual(identity(request['message'])['sha256'], case['input_sha256'])
            self.assertEqual(Path(request['evidence']).read_bytes(), b'wire')

    def test_busy_parent_rejects_prepare_and_run_before_any_preparation_or_client(self):
        directory, parent, transport, response = self.setup_run()
        output = self.root / 'must-not-be-created'
        with (parent.directory / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(diagnostic, 'prepare_locked', side_effect=AssertionError('preparation started')) as before, \
                 patch.object(diagnostic, 'run_locked', side_effect=AssertionError('acquisition started')) as acquire, \
                 patch.object(diagnostic, 'CostRun', return_value=parent):
                with self.assertRaises(BlockingIOError):
                    diagnostic.prepare(parent, output)
                with self.assertRaises(BlockingIOError):
                    diagnostic.run(directory, identity(directory / 'manifest.json')['sha256'])
                before.assert_not_called(); acquire.assert_not_called()
        self.assertFalse(output.exists())
        self.assertFalse((directory / 'results.jsonl').exists())
        self.assertFalse((directory / '.lock').exists())

    def setup_run(self, *, mismatch=False):
        directory = self.root / 'diagnostics'; directory.mkdir()
        for folder in ('streams', 'tmp', 'empty'):
            (directory / folder).mkdir()
        vector = dict(case_id='fake', routes=['file'], wire_hex=b'wire:abcd'.hex())
        expected = [dict(kind='checkpoint', offset=n, provisional=True, wire_hex=(b'wire:' + b'abcd'[:n]).hex()) for n in (1, 2, 3, 4)]
        expected.append(dict(kind='finalize', offset=4, wire_hex=b'wire:abcd'.hex()))
        parent_dir = self.root / 'parent-run'; parent_dir.mkdir()
        prebuilt = [dict(suite=suite, size=size, case_id=f'p7/{suite}/{size}', request=f'p7/{suite}/{size}', wire_hex=b'wire:abcd'.hex())
                    for suite in ('0321', '0323', '0324') for size in (8192, 1 << 20)]
        manifest = dict(parent_run=str(parent_dir), parent_manifest_sha256='parent-anchor', artifacts=[], p7_prebuilt=prebuilt,
            vectors=[vector], consumer_request='unused', sessions=[dict(suite='fake', request='unused', offsets=[1, 2, 3, 4], expected=expected)],
            cold_repetitions=1, profile_request='unused', profile_wire_hex=b'wire:abcd'.hex(), perf=None)
        write_new(directory / 'manifest.json', manifest)
        parent = SimpleNamespace(directory=parent_dir, frozen=lambda: None, manifest={'config': dict(original_python=sys.executable, native_python=sys.executable),
            'original': {'package_root': str(self.root / 'A')}, 'native': {'package_root': str(self.root / 'D')}}, manifest_sha256='parent-anchor')
        def transport(parent, directory, name, arguments):
            path, errors = directory / 'streams' / (name + '.stdout'), directory / 'streams' / (name + '.stderr')
            label = name[0]
            value = {'client': label, 'kind': 'import', 'elapsed_ns': 1,
                'module': str(self.root / label / '__init__.py'), 'library': None if label == 'A' else '/fake/native.so'}
            path.write_bytes(b'usage: fake cli\n' if 'cli-help' in name else (canonical(value) + '\n').encode())
            errors.write_bytes(b'')
            row = dict(name=name, command=arguments, supervisor={'exit_code': 0}, stdout=identity(path), stderr=identity(errors))
            append_record(directory / 'commands.jsonl', row)
            return row
        def response(parent, directory, name, label, mode, request, extra=()):
            row = transport(parent, directory, name, [])
            if mode == 'consumer':
                wire = b'wire:abce' if mismatch else b'wire:abcd'
                values = [dict(kind='route', case_id='fake', route='file', elapsed_ns=1, wire_hex=wire.hex()),
                          dict(kind='consumer-total', vectors=1, routes=1, elapsed_ns=1)]
            elif mode == 'checkpoints':
                values = [{**value, 'elapsed_ns': 1} for value in expected]
                values.append(dict(kind='checkpoint-total', size=4, checkpoints=4, elapsed_ns=1))
            elif mode == 'p7-prebuilt':
                case = next(case for case in prebuilt if case['request'] == request)
                values = [dict(kind='p7-prebuilt', case_id=case['case_id'], elapsed_ns=1, wire_hex=case['wire_hex'], verdict=True)]
            else:
                Path(extra[0]).write_bytes(b'fake profile')
                values = [dict(kind='functional', wire_hex=b'wire:abcd'.hex())]
            return values, row
        return directory, parent, transport, response

    def test_fake_transport_complete_supplement_remains_separate_and_perf_unavailable(self):
        directory, parent, transport, response = self.setup_run()
        with patch.object(diagnostic, 'CostRun', return_value=parent), patch.object(diagnostic, 'command', side_effect=transport), \
             patch.object(diagnostic, 'response', side_effect=response):
            result = diagnostic.run(directory, identity(directory / 'manifest.json')['sha256'])
            self.assertTrue(result['separate_from_primary_and_observation_matrix'])
            self.assertFalse(result['native_profile_available'])
            self.assertEqual(records(directory / 'results.jsonl')[-1]['status'], 'UNAVAILABLE')
            with self.assertRaisesRegex(ValueError, 'cannot be selectively repeated'):
                diagnostic.run(directory, identity(directory / 'manifest.json')['sha256'])

    def test_fake_transport_failure_preserves_first_streams_and_offset_without_retry(self):
        directory, parent, transport, response = self.setup_run(mismatch=True)
        with patch.object(diagnostic, 'CostRun', return_value=parent), patch.object(diagnostic, 'command', side_effect=transport), \
             patch.object(diagnostic, 'response', side_effect=response):
            with self.assertRaisesRegex(ValueError, 'wire differs'):
                diagnostic.run(directory, identity(directory / 'manifest.json')['sha256'])
        first = load_json(directory / 'first-diagnostic.json')
        self.assertEqual(first['difference']['offset'], 8)
        self.assertEqual(first['name'], 'A-consumer')
        self.assertEqual(len(first['streams']), 1)
        self.assertTrue(Path(first['streams'][0]['stderr']['path']).is_file())
        self.assertEqual(records(directory / 'results.jsonl')[0]['status'], 'FAIL')


if __name__ == '__main__':
    unittest.main()
