"""Supervisor contract tests. All subprocess clients and references here are fake."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_native_cost as cost


FAKE_CLIENT = r'''
import json,os,pathlib,sys
label=sys.argv[1].split('=',1)[1]
operation,context,message,evidence,backend,lot,chunk=sys.argv[2:]
assert os.environ['PATH']==''
assert not list(pathlib.Path.cwd().iterdir())
temporary=pathlib.Path(os.environ['TMPDIR']);assert temporary.is_dir()
(temporary/'temporary').write_bytes(b'12345')
assert pathlib.Path(context).read_bytes()==b'context'
assert pathlib.Path(message).is_file()
if evidence!='-':assert pathlib.Path(evidence).read_bytes()==bytes.fromhex('010203')
row=dict(algorithm=1,domain=1,calls=COUNTS if label=='D' else 1,input_bytes=7,output_bytes=64)
observed=operation=='observe_hash_bytes'
value=dict(client=label,operation=operation,backend_requested=backend,backend_used=backend,
    lot=int(lot),elapsed_ns=50000000,own_cpu_ns=1000000,child_cpu_ns=0,
    rss_bytes=1000,child_rss_bytes=0,
    rss_method='Linux getrusage ru_maxrss KiB; process-lifetime peaks, including warmups',
    wire_hex=WIRE if operation not in ('structure_from_wire','verify_from_wire') else None,
    verdict=True,counts=[row] if observed else None,
    physical_counts=[row] if observed and label in ('B','D') else None)
for key in ('aggregate_rss_bytes','allocations','copies','source_bytes','internal_bytes',
            'source_replays','spool_bytes','aggregate_temporary_bytes'):value[key]=None
print(json.dumps(value,sort_keys=True));print('fake client '+label,file=sys.stderr)
'''


def small_plan():
    cells = [dict(cell_id='P1/0321/4/hash_bytes/None/serial', work='P1', suite='0321',
                  size=4, operation='hash_bytes', chunk_size=None, backend='serial', repetitions=2, fixed_lot=None),
             dict(cell_id='P5/0321/8/hash_reader/None/serial', work='P5', suite='0321',
                  size=8, operation='hash_reader', chunk_size=None, backend='serial', repetitions=1, fixed_lot=1)]
    blocks = []
    for cell in cells:
        for repeat in range(cell['repetitions']):
            family = 'p1' if cell['work'] == 'P1' else 'stream'
            blocks.append(dict(block_id=cell['cell_id'] + '/' + str(repeat), cell_id=cell['cell_id'],
                case_id=f"{family}/0321/{cell['size']}/{repeat}", clients=['D', 'B', 'A', 'C'], repetition=repeat))
    return dict(cells=cells, blocks=blocks, input_domain='fake-final', pilot_domain='fake-pilot')


class Harness:
    def __init__(self, path, *, wire='010203', counts=1, plan=None):
        self.path = Path(path)
        self.client = self.path / 'client with spaces.py'
        self.client.write_text(FAKE_CLIENT.replace('WIRE', repr(wire)).replace('COUNTS', str(counts)))
        self.directory = self.path / 'run'
        self.directory.mkdir()
        self.git = {'commit': 'fake-commit', 'dirty': ''}
        manifest = dict(root=str(self.path), git=self.git, run_id='fake-only', sampler_interval_ms=1,
            matrix=plan or small_plan(), config={'commands': {label: [sys.executable, '-I', '-B',
                str(self.client), '--client=' + label] for label in cost.CLIENTS}},
            packages={}, artifacts=[cost.identity(self.client), cost.identity(sys.executable)])
        cost.write_new(self.directory / 'manifest.json', manifest)
        self.sha = cost.identity(self.directory / 'manifest.json')['sha256']
        self.reference_calls = 0

    def engine(self):
        engine = cost.CostRun(self.directory, self.sha)
        engine.original = self.original
        return engine

    def original(self, request, stdout, stderr, temporary):
        # A fixed independent oracle fixture, not a Sigma engine or measurement.
        self.reference_calls += 1
        value = dict(context_hex=b'context'.hex(), wire_hex='010203', suite=request['suite'],
            t=1, k=1, r=1, window_bytes=3, wire_bytes=3, module='fake-reference', prefix='fake')
        cost.write_new(stdout, value)
        Path(stderr).write_bytes(b'fake original reference\n')
        return value

    def frozen(self):
        return patch.object(cost, 'git_state', return_value=self.git)


class SupervisorContracts(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='sigma-cost-fake-')
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name)

    def test_exact_matrix_expansion_and_observation_schedule_without_execution(self):
        harness = Harness(self.path, plan=cost.expand())
        engine = harness.engine()
        self.assertEqual(len(engine.schedule('pilot')), 296)
        self.assertEqual(len(engine.schedule('confirmation')), 4120)
        self.assertEqual(len(engine.schedule('observe')), 960)
        self.assertEqual(harness.reference_calls, 0)
        self.assertFalse((harness.directory / 'pilot.jsonl').exists())

    def test_initialization_authenticates_all_original_module_bytes_without_acquisition(self):
        baseline = json.loads((cost.ROOT / 'docs/rust-implementation/evidence/freeze.json').read_bytes())['installed']
        snapshots = []
        for label in ('original', 'native'):
            prefix = self.path / label
            package = prefix / 'sigma'
            package.mkdir(parents=True)
            for module in baseline['modules'].values():
                target = package / module['file']; target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(cost.ROOT / 'sigma' / module['file'], target)
            snapshots.append({**baseline, 'package_root': str(package), 'prefix': str(prefix)})
        bundle = self.path / 'bundle'; bundle.mkdir()
        for filename in ('B', 'C', 'sigma-worker', 'libsigma.so'):
            (bundle / filename).write_bytes(b'fake explicit artifact')
        client = self.path / 'python-client.py'; client.write_text('raise AssertionError("must not execute")')
        config = dict(profile='release', original_python=sys.executable, native_python=sys.executable,
            commands={label: [sys.executable, '-I', '-B', str(client)] if label in ('A', 'D') else [str(bundle / label)]
                      for label in cost.CLIENTS})
        destination = self.path / 'frozen-only'
        with patch.object(cost, 'capture', side_effect=[(snapshots[0], []), (snapshots[1], [])]), \
             patch.object(cost, 'interpreter_identity', return_value=dict(implementation='cpython', version=[3, 13, 18], cache_tag='cpython-313')), \
             patch.object(cost, 'git_state', return_value={'commit': 'fake-clean', 'dirty': ''}), \
             patch.object(cost, 'execute', side_effect=AssertionError('initialization must not acquire')):
            digest = cost.initialize(config, destination)
        self.assertEqual(len(baseline['modules']), 38)
        self.assertEqual(digest, cost.identity(destination / 'manifest.json')['sha256'])
        manifest = cost.load_json(destination / 'manifest.json')
        self.assertEqual((manifest['pilot_measurements'], manifest['confirmation_measurements'], manifest['observation_measurements']),
                         (296, 4120, 960))
        self.assertEqual(set(path.name for path in destination.iterdir()), {'manifest.json'})
        self.assertIsNone(manifest['cpu_or_wall_time_limits'])
        self.assertFalse(manifest['executed'])

    def test_fake_complete_run_freezes_calibration_before_confirmation(self):
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine()
            with self.assertRaisesRegex(ValueError, 'blocked'):
                engine.calibration()
            result = engine.run('all')
            self.assertEqual(result['counts'], dict(pilot=8, confirmation=12, observe=8))
            self.assertFalse(result['first_diagnostic'])
            pilot = cost.records(harness.directory / 'pilot.jsonl')
            final = cost.records(harness.directory / 'confirmation.jsonl')
            self.assertTrue(all(row['lot'] == 1 for row in pilot))
            self.assertTrue(all(row['lot'] == (2 if row['operation'] == 'hash_bytes' else 1) for row in final))
            lots = engine.calibration()
            self.assertEqual(len(lots), 8)
            self.assertEqual(harness.reference_calls, 5)  # two pilot cases and three final; observations reuse.
            self.assertEqual(len(cost.records(harness.directory / 'observation-comparisons.jsonl')), 2)
            self.assertFalse(list((harness.directory / 'work').iterdir()))
            self.assertFalse(list((harness.directory / 'tmp').iterdir()))
            calibration = cost.identity(harness.directory / 'calibration.json')
            before = {phase: cost.identity(harness.directory / (phase + '.jsonl'))
                      for phase in ('pilot', 'confirmation', 'observe')}
            self.assertEqual(harness.engine().run('all')['counts'], result['counts'])
            self.assertEqual(calibration, cost.identity(harness.directory / 'calibration.json'))
            self.assertEqual(before, {phase: cost.identity(harness.directory / (phase + '.jsonl')) for phase in before})
            supervisor = final[0]['supervisor']
            self.assertIn('sampled lower bound', supervisor['sampling_method'])
            self.assertIsNone(final[0]['measurement']['aggregate_rss_bytes'])
            self.assertGreaterEqual(supervisor['sampled_temporary_logical_bytes'], 0)

    def test_stop_finishes_pair_then_resume_never_repeats_a_measurement(self):
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine()
            measure = engine.measure
            def stop_after_first(*arguments):
                measure(*arguments)
                engine.stop_requested = True
            engine.measure = stop_after_first
            self.assertEqual(engine.run('pilot')['counts']['pilot'], 4)
            rows = cost.records(harness.directory / 'pilot.jsonl')
            streams = [row['stdout'] for row in rows]
            self.assertFalse((harness.directory / 'calibration.json').exists())
            self.assertEqual(harness.engine().run('pilot')['counts']['pilot'], 8)
            self.assertEqual(streams, [row['stdout'] for row in cost.records(harness.directory / 'pilot.jsonl')[:4]])

    def test_last_journal_record_cannot_override_preserved_measurement_or_schedule(self):
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine()
            block, client, position = engine.schedule('pilot')[0]
            metadata = engine.prepare_case('pilot', block)
            engine.measure('pilot', 0, block, client, position, metadata, 1)
            path = harness.directory / 'pilot.jsonl'
            original = path.read_bytes()
            cases = [('measurement', {'elapsed_ns': 1}), ('cell_id', 'other'),
                     ('case_id', 'other'), ('ns_per_op', 1)]
            for field, replacement in cases:
                row = json.loads(original)
                row[field] = replacement
                path.write_text(cost.canonical(row) + '\n')
                self.assertEqual(len(cost.records(path)), 1)
                with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'journal'):
                    engine.journal('pilot')
            path.write_bytes(original)
            self.assertEqual(len(engine.journal('pilot')), 1)

    def test_completed_inflight_record_recovers_but_unknown_outcome_fails_closed(self):
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine()
            block, client, position = engine.schedule('pilot')[0]
            metadata = engine.prepare_case('pilot', block)
            engine.measure('pilot', 0, block, client, position, metadata, 1)
            row = cost.records(harness.directory / 'pilot.jsonl')[0]
            cost.replace_json(harness.directory / 'state.json', {'inflight': dict(phase='pilot', index=0,
                block_id=row['block_id'], client=client, command=row['command'])})
            self.assertEqual(harness.engine().run('pilot')['counts']['pilot'], 8)
            self.assertEqual(row['stdout'], cost.records(harness.directory / 'pilot.jsonl')[0]['stdout'])
            cost.replace_json(harness.directory / 'state.json', {'inflight': dict(phase='confirmation', index=0,
                block_id='not-completed', client='A', command=['never-repeat'])})
            with self.assertRaisesRegex(ValueError, 'unknown exit status'):
                harness.engine().run('confirmation')
            diagnostic = cost.load_json(harness.directory / 'first-diagnostic.json')
            self.assertEqual(diagnostic['phase'], 'recovery-or-provenance')
            self.assertFalse((harness.directory / 'confirmation.jsonl').exists())

    def test_wire_failure_retains_first_offset_and_streams_and_cannot_retry(self):
        harness = Harness(self.path, wire='010903')
        with harness.frozen():
            with self.assertRaisesRegex(ValueError, 'wire differs'):
                harness.engine().run('pilot')
            path = harness.directory / 'first-diagnostic.json'
            before = cost.identity(path)
            diagnostic = cost.load_json(path)
            self.assertEqual(diagnostic['difference']['offset'], 1)
            self.assertEqual(diagnostic['difference']['expected_hex'], '0203')
            self.assertEqual(diagnostic['difference']['actual_hex'], '0903')
            self.assertTrue(Path(diagnostic['stdout']['path']).is_file())
            self.assertTrue(Path(diagnostic['stderr']['path']).is_file())
            with self.assertRaisesRegex(ValueError, 'already failed'):
                harness.engine().run('pilot')
            self.assertEqual(before, cost.identity(path))
            self.assertEqual(len(cost.records(harness.directory / 'pilot.jsonl')), 1)

    def test_observations_compare_compatible_counts_with_original_a(self):
        harness = Harness(self.path, counts=2)
        with harness.frozen():
            with self.assertRaisesRegex(ValueError, 'counters differ'):
                harness.engine().run('all')
            diagnostic = cost.load_json(harness.directory / 'first-diagnostic.json')
            self.assertEqual(diagnostic['client'], 'D')
            self.assertEqual(diagnostic['expected'][0]['calls'], 1)
            self.assertEqual(diagnostic['actual'][0]['calls'], 2)
            self.assertEqual(set(diagnostic['streams']), set(cost.CLIENTS))
            self.assertEqual(len(cost.records(harness.directory / 'confirmation.jsonl')), 12)
            self.assertFalse((harness.directory / 'observe-complete.json').exists())

    def test_mutated_artifact_blocks_confirmation_before_any_client(self):
        harness = Harness(self.path)
        with harness.frozen():
            harness.engine().run('pilot')
            harness.client.write_text(harness.client.read_text() + '\n# changed\n')
            with self.assertRaisesRegex(ValueError, 'artifact mutated'):
                harness.engine().run('confirmation')
            self.assertFalse((harness.directory / 'confirmation.jsonl').exists())

    def test_partial_or_mutated_calibration_is_rejected(self):
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine()
            with self.assertRaisesRegex(ValueError, 'partial pilot'):
                engine.freeze_calibration()
            engine.run('pilot')
            path = harness.directory / 'calibration.json'
            value = cost.load_json(path); value['lots'][0]['lot'] += 1
            cost.replace_json(path, value)
            with self.assertRaisesRegex(ValueError, 'calibration mutated'):
                engine.calibration()

    def test_completed_receipt_and_reference_stream_custody_checked(self):
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine(); engine.run('pilot')
            receipt = harness.directory / 'pilot-complete.json'
            value = cost.load_json(receipt); value['measurements'] -= 1
            cost.replace_json(receipt, value)
            with self.assertRaisesRegex(ValueError, 'receipt differs'):
                engine.check()
            value['measurements'] += 1; cost.replace_json(receipt, value)
            original = cost.records(harness.directory / 'cases.jsonl')[0]
            Path(original['stderr']['path']).write_text('mutated')
            with self.assertRaisesRegex(ValueError, 'reference custody differs'):
                engine.check()

    def test_input_recipe_is_streamed_reproducible_and_pilot_independent(self):
        first, second = self.path / 'first', self.path / 'second'
        size = (1 << 20) + 7
        sha = cost.generate_message(first, 'domain', 'p1/0321/size/00', size)
        self.assertEqual(sha, cost.generate_message(second, 'domain', 'p1/0321/size/00', size))
        seed = b'domain/p1/0321/size/00'
        expected = hashlib.shake_256(seed + bytes(8)).digest(1 << 20)
        expected += hashlib.shake_256(seed + (1).to_bytes(8, 'big')).digest(7)
        self.assertEqual(first.read_bytes(), expected)
        self.assertNotEqual(sha, cost.generate_message(second, 'pilot', 'p1/0321/size/00', size))

    def test_strict_json_metrics_counter_capabilities_and_lot_bounds(self):
        bad = self.path / 'duplicate.json'; bad.write_text('{"a":1,"a":2}')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            cost.load_json(bad)
        self.assertEqual([cost.calibrated_lot(value) for value in (0, 1, 50_000_000, 100_000_001)], [8192, 8192, 2, 1])
        self.assertEqual(cost.calibrated_lot(1, 1), 1)
        harness = Harness(self.path)
        with harness.frozen():
            engine = harness.engine()
            block, client, position = engine.schedule('pilot')[0]
            engine.measure('pilot', 0, block, client, position, engine.prepare_case('pilot', block), 1)
            good = cost.records(harness.directory / 'pilot.jsonl')[0]['measurement']
            cell = engine.cells[block['cell_id']]
            for key, replacement in (('elapsed_ns', True), ('elapsed_ns', 0),
                    ('lot', True), ('copies', 0), ('counts', [])):
                value = copy.deepcopy(good); value[key] = replacement
                with self.subTest(key=key), self.assertRaises(ValueError):
                    cost.validate_response(value, client, cell, 1, b'\1\2\3', 'hash_bytes')
            value = copy.deepcopy(good); value['operation'] = 'verify_from_wire'; del value['wire_hex']
            with self.assertRaisesRegex(ValueError, 'wire capability'):
                cost.validate_response(value, client, cell, 1, b'\1\2\3', 'verify_from_wire')
            value = copy.deepcopy(good); value['operation'] = 'observe_hash_bytes'
            with self.assertRaisesRegex(ValueError, 'counter capability'):
                cost.validate_response(value, client, cell, 1, b'\1\2\3', 'observe_hash_bytes')
            value['counts'] = [dict(algorithm=1, domain=1, calls=0, input_bytes=7, output_bytes=64)]
            with self.assertRaisesRegex(ValueError, 'provider calls'):
                cost.validate_response(value, client, cell, 1, b'\1\2\3', 'observe_hash_bytes')

    def test_journal_preserves_chains_and_refuses_partial_tail(self):
        path = self.path / 'raw.jsonl'
        cost.append_record(path, {'large': 'x' * 20000})
        cost.append_record(path, {'second': True})
        self.assertEqual(len(cost.records(path)), 2)
        with path.open('ab') as output:
            output.write(b'{')
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            cost.append_record(path, {'never': 'repair'})
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            cost.records(path)


if __name__ == '__main__':
    unittest.main()
