"""Statistical and custody checks using fabricated timings; no Sigma engine runs."""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import rust_native_cost as cost
from tools import rust_native_cost_analysis as analysis


def journal(path, rows):
    previous, output = None, []
    for row in rows:
        value = {**row, 'previous_sha256': previous}
        raw = (cost.canonical(value) + '\n').encode()
        output.append(raw)
        previous = hashlib.sha256(raw).hexdigest()
    path.write_bytes(b''.join(output))


class FakeRun:
    def __init__(self, path, limit=24, fail_at=None):
        self.path = Path(path)
        self.plan = cost.expand()
        self.cells = {cell['cell_id']: cell for cell in self.plan['cells']}
        self.references, self.streams, self.case_rows = {}, {}, []
        self.artifact = self.path / 'fake-accepted-artifact'
        self.artifact.write_text('fake-only')
        self.commands = {client: ['/fake/' + client] for client in cost.CLIENTS}
        self.manifest = dict(matrix=self.plan, run_id='fake-only', artifacts=[cost.identity(self.artifact)],
            config={'commands': self.commands}, packages={}, host={'fixture': True}, git={'commit': 'fake'})
        cost.write_new(self.path / 'manifest.json', self.manifest)
        self.sha = cost.identity(self.path / 'manifest.json')['sha256']
        pilots, lots = [], []
        for cell in self.plan['cells']:
            block = next(block for block in self.plan['blocks'] if block['cell_id'] == cell['cell_id'])
            block = {**block, 'block_id': 'pilot/' + cell['cell_id']}
            for order, client in enumerate(block['clients']):
                pilots.append(self.row('pilot', len(pilots), block, client, order, 1))
                lots.append(dict(cell_id=cell['cell_id'], client=client,
                    lot=cost.calibrated_lot(50_000_000, cell['fixed_lot'])))
        journal(self.path / 'pilot.jsonl', pilots)
        calibration = dict(lots=lots, artifact_id=self.sha, frozen_before_confirmation=True,
            pilot_sha256=cost.identity(self.path / 'pilot.jsonl')['sha256'],
            target_ns=100_000_000, minimum=1, maximum=8192)
        cost.write_new(self.path / 'calibration.json', calibration)
        cost.write_new(self.path / 'calibration.identity.json', cost.identity(self.path / 'calibration.json'))
        self.receipt('pilot', 296)
        frozen_lots = {(row['cell_id'], row['client']): row['lot'] for row in lots}
        confirmation = []
        for block in self.plan['blocks']:
            for order, client in enumerate(block['clients']):
                if len(confirmation) == limit:
                    break
                row = self.row('confirmation', len(confirmation), block, client, order,
                    frozen_lots[(block['cell_id'], client)])
                if len(confirmation) == fail_at:
                    row.update(status='FAIL', reason='fake canonical wire divergence',
                        difference={'offset': 1, 'expected_hex': '02', 'actual_hex': '03'})
                confirmation.append(row)
            if len(confirmation) == limit:
                break
        journal(self.path / 'confirmation.jsonl', confirmation)
        journal(self.path / 'cases.jsonl', self.case_rows)
        if limit == 4120 and fail_at is None:
            self.receipt('confirmation', 4120)
            observed = []
            for block in self.plan['blocks']:
                if self.cells[block['cell_id']]['work'] != 'P1':
                    continue
                for order, client in enumerate(block['clients']):
                    observed.append(self.row('observe', len(observed), block, client, order, 1))
            journal(self.path / 'observe.jsonl', observed)
            self.receipt('observe', 960)
        if fail_at is not None:
            cost.write_new(self.path / 'first-diagnostic.json', dict(phase='confirmation',
                block_id=confirmation[fail_at]['block_id'], client=confirmation[fail_at]['client'],
                reason='fake canonical wire divergence'))

    def receipt(self, phase, count):
        cost.write_new(self.path / (phase + '-complete.json'), dict(phase=phase, status='PASS',
            artifact_id=self.sha, measurements=count, journal=cost.identity(self.path / (phase + '.jsonl')),
            calibration=cost.identity(self.path / 'calibration.json')))

    def reference(self, phase, block):
        cell = self.cells[block['cell_id']]
        domain = self.plan['pilot_domain'] if phase == 'pilot' else self.plan['input_domain']
        key = (domain, block['case_id'])
        if key not in self.references:
            value = dict(domain=domain, case_id=block['case_id'], reference_artifact_id=self.sha,
                input_sha256=hashlib.sha256(block['case_id'].encode()).hexdigest(), context_hex='00',
                wire_hex='0102', suite=cell['suite'], size=cell['size'], t=1, k=1, r=1, window_bytes=2)
            path = self.path / ('case-' + str(len(self.references)) + '.json')
            cost.write_new(path, value)
            self.references[key] = value
            self.case_rows.append(dict(metadata=cost.identity(path), stdout=cost.identity(path),
                stderr=cost.identity(path)))
        return self.references[key]

    def row(self, phase, index, block, client, order, lot):
        cell = self.cells[block['cell_id']]
        reference = self.reference(phase, block)
        operation = 'observe_hash_bytes' if phase == 'observe' else cell['operation']
        elapsed = 50_000_000 if phase == 'pilot' else (
            {'A': 400, 'B': 100, 'C': 150, 'D': 200}[client] * (block['repetition'] + 1) * lot)
        measurement = dict(client=client, operation=operation, backend_requested=cell['backend'],
            backend_used=cell['backend'], lot=lot, elapsed_ns=elapsed, own_cpu_ns=1, child_cpu_ns=1,
            rss_bytes=100, child_rss_bytes=10, rss_method=cost.RSS_METHOD,
            wire_hex=None if operation in ('structure_from_wire', 'verify_from_wire') else '0102',
            verdict=True, counts=None, physical_counts=None)
        if phase == 'observe':
            measurement['counts'] = [dict(algorithm=1, domain=1, calls=1, input_bytes=7, output_bytes=64)]
            if client in ('B', 'D'):
                measurement['physical_counts'] = copy.deepcopy(measurement['counts'])
        for field in (*cost.MISSING_METRICS, 'aggregate_rss_bytes', 'aggregate_temporary_bytes'):
            measurement[field] = None
        encoded = cost.canonical(measurement)
        if encoded not in self.streams:
            path = self.path / ('stream-' + str(len(self.streams)) + '.json')
            cost.write_new(path, measurement)
            self.streams[encoded] = cost.identity(path)
        command = [*self.commands[client], operation, str(self.path / 'work/context.bin'),
            str(self.path / 'work/message.bin'), str(self.path / 'work/evidence.bin')
            if operation in ('structure_from_wire', 'verify_from_wire') else '-',
            cell['backend'], str(lot), str(cell['chunk_size'] or 0)]
        return dict(phase=phase, index=index, block_id=block['block_id'], cell_id=block['cell_id'],
            case_id=block['case_id'], client=client, order=order, artifact_id=self.sha, run_id='fake-only',
            suite=cell['suite'], size=cell['size'], operation=operation,
            flags=['counts'] if phase == 'observe' else [], lot=lot,
            backend_requested=cell['backend'], backend_used=cell['backend'], status='PASS', reason=None,
            measurement=measurement, ns_per_op=elapsed / lot, command=command,
            stdout=self.streams[encoded], stderr=self.streams[encoded],
            reference_wire_sha256=hashlib.sha256(b'\x01\x02').hexdigest(),
            wire_sha256=hashlib.sha256(b'\x01\x02').hexdigest() if measurement['wire_hex'] else None,
            **{name: reference[name] for name in ('input_sha256', 'context_hex', 't', 'k', 'r', 'window_bytes')})


class CostAnalysisTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='sigma-analysis-fake-')
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name)

    def test_complete_known_paired_ratios_and_exact_primary_family(self):
        fixture = FakeRun(self.path, limit=4120)
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual(result['status'], 'COMPLETE')
        self.assertEqual(len(result['cells']), 74)
        self.assertEqual(len(result['primary_cell_ids']), 6)
        self.assertEqual(result['bootstrap']['replicates'], 50_000)
        self.assertEqual(result['bootstrap']['two_sided_percentiles'], [.05 / 12, 1 - .05 / 12])
        self.assertIsNone(result['general_speedup_claim'])
        for cell in result['cells']:
            self.assertEqual(cell['n_valid'], cell['n_planned'])
            self.assertAlmostEqual(cell['ratios']['A/D']['geometric_mean'], 2)
            self.assertAlmostEqual(cell['ratios']['A/B']['geometric_mean'], 4)
            self.assertAlmostEqual(cell['ratios']['C/B']['geometric_mean'], 1.5)
            self.assertAlmostEqual(cell['ratios']['D/C']['geometric_mean'], 4 / 3)
            if cell['n_planned'] == 5:
                self.assertEqual(cell['uncertainty'], 'descriptive_only')
            if cell['cell']['cell_id'] in result['primary_cell_ids']:
                for endpoint in cell['uncertainty']['interval']:
                    self.assertAlmostEqual(endpoint, 2)
        self.assertEqual(result['cells'][0]['clients']['A']['median'], 4200)

    def test_bootstrap_seed_is_reproducible_and_quantiles_are_documented(self):
        logs = [index / 10 for index in range(20)]
        self.assertEqual(analysis.bootstrap(logs, 'test-cell'), analysis.bootstrap(logs, 'test-cell'))
        self.assertEqual(analysis.percentile([1, 2, 3, 4], .25), 1.75)

    def test_malformed_or_nonfinite_evidence_is_rejected(self):
        path = self.path / 'not-an-object.json'
        path.write_text('[]')
        with self.assertRaisesRegex(ValueError, 'object'):
            analysis.Evidence().json(path)
        path.write_text('null\n')
        with self.assertRaisesRegex(ValueError, 'object'):
            analysis.Evidence().journal(path)
        path.write_text('{"previous_sha256":null,"metric":NaN}\n')
        with self.assertRaises(ValueError):
            analysis.Evidence().journal(path)

    def test_partial_pairs_are_excluded_and_decision_is_pending(self):
        fixture = FakeRun(self.path, limit=23)
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual((result['status'], result['decision']), ('PENDING', 'PENDING'))
        self.assertEqual(result['cells'][0]['n_valid'], 5)
        self.assertEqual(len(result['cells'][0]['clients']['A']['values']), 5)
        self.assertTrue(result['cells'][0]['excluded_or_missing'])
        self.assertTrue(all(isinstance(row['uncertainty'], str) for row in result['cells']))

    def test_complete_confirmation_without_observations_is_pending_without_intervals(self):
        fixture = FakeRun(self.path, limit=4120)
        observed = self.path / 'observe.jsonl'
        original_rows = cost.records(observed)
        observed.unlink()
        receipt = self.path / 'observe-complete.json'
        with self.assertRaisesRegex(ValueError, 'incomplete or failed'):
            analysis.analyze(self.path, fixture.sha)
        receipt.unlink()
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual((result['status'], result['decision']), ('PENDING', 'PENDING'))
        self.assertTrue(all(row['n_valid'] == row['n_planned'] for row in result['cells']))
        self.assertTrue(any('observations' in reason for reason in result['pending']))
        self.assertTrue(all(isinstance(row['uncertainty'], str) for row in result['cells']))
        journal(observed, original_rows)
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual(result['status'], 'PENDING')
        self.assertFalse(result['observations_complete'])

    def test_failed_measurement_is_never_a_fast_sample(self):
        fixture = FakeRun(self.path, limit=14, fail_at=13)
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual((result['status'], result['decision']), ('INVALID', 'INVALID'))
        self.assertEqual(result['cells'][0]['n_valid'], 3)
        self.assertTrue(any('wire divergence' in row['reason'] for row in result['failures']))
        self.assertEqual(result['failures'][0]['difference']['offset'], 1)

    def test_zero_time_and_changed_calibrated_lot_are_rejected(self):
        fixture = FakeRun(self.path, limit=1)
        path = self.path / 'confirmation.jsonl'
        row = cost.records(path)[0]
        row['measurement']['elapsed_ns'] = 0
        row['ns_per_op'] = 0
        stream = self.path / 'zero-time.json'
        cost.write_new(stream, row['measurement'])
        row['stdout'] = cost.identity(stream)
        journal(path, [row])
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual(result['status'], 'INVALID')
        self.assertEqual(result['cells'][0]['n_valid'], 0)
        self.assertTrue(any('elapsed' in failure['reason'] and 'positive' in failure['reason']
                            for failure in result['failures']))
        row['measurement'].update(elapsed_ns=300, lot=3)
        stream.write_text(cost.canonical(row['measurement']))
        row.update(stdout=cost.identity(stream), lot=3, ns_per_op=100)
        row['command'][-2] = '3'
        journal(path, [row])
        with self.assertRaisesRegex(ValueError, 'calibrated lot'):
            analysis.analyze(self.path, fixture.sha)

    def test_observation_counter_divergence_and_unknown_outcome_invalidate(self):
        fixture = FakeRun(self.path, limit=4)
        block = fixture.plan['blocks'][0]
        observed = [fixture.row('observe', index, block, client, index, 1)
                    for index, client in enumerate(block['clients'])]
        row = next(row for row in observed if row['client'] == 'D')
        row['measurement']['counts'][0]['calls'] = 2
        stream = self.path / 'counter-mismatch.json'
        cost.write_new(stream, row['measurement'])
        row['stdout'] = cost.identity(stream)
        journal(self.path / 'observe.jsonl', observed)
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual(result['status'], 'INVALID')
        self.assertTrue(any('counters diverged' in failure['reason'] for failure in result['failures']))
        (self.path / 'observe.jsonl').unlink()
        cost.write_new(self.path / 'state.json', dict(inflight=dict(phase='confirmation', index=4,
            block_id=fixture.plan['blocks'][1]['block_id'], client='A')))
        result = analysis.analyze(self.path, fixture.sha)
        self.assertEqual(result['status'], 'INVALID')
        self.assertTrue(any('unknown outcome' in failure['reason'] for failure in result['failures']))

    def test_duplicate_and_modified_journal_are_rejected(self):
        fixture = FakeRun(self.path)
        path = self.path / 'confirmation.jsonl'
        original = cost.records(path)
        duplicated = copy.deepcopy(original)
        duplicated[1]['block_id'], duplicated[1]['client'] = duplicated[0]['block_id'], duplicated[0]['client']
        journal(path, duplicated)
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            analysis.analyze(self.path, fixture.sha)
        journal(path, original)
        raw = path.read_bytes().replace(b'"elapsed_ns":800', b'"elapsed_ns":801', 1)
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, 'chain'):
            analysis.analyze(self.path, fixture.sha)

    def test_artifact_calibration_and_frozen_matrix_mutations_are_rejected(self):
        fixture = FakeRun(self.path)
        fixture.artifact.write_text('modified')
        with self.assertRaisesRegex(ValueError, 'custody'):
            analysis.analyze(self.path, fixture.sha)
        fixture.artifact.write_text('fake-only')
        calibration = self.path / 'calibration.json'
        calibration.write_text(calibration.read_text() + ' ')
        with self.assertRaisesRegex(ValueError, 'custody'):
            analysis.analyze(self.path, fixture.sha)
        fixture.manifest['matrix']['seed'] += 1
        (self.path / 'manifest.json').write_text(cost.canonical(fixture.manifest))
        with self.assertRaisesRegex(ValueError, 'matrix'):
            analysis.analyze(self.path, cost.identity(self.path / 'manifest.json')['sha256'])

    def test_cli_writes_new_output_and_never_mutates_input_run(self):
        fixture = FakeRun(self.path)
        output = self.path.parent / (self.path.name + '-analysis.json')
        self.addCleanup(lambda: output.unlink(missing_ok=True))
        before = {path.name: cost.identity(path) for path in self.path.iterdir()}
        arguments = ['analysis', '--run', str(self.path), '--manifest-sha256', fixture.sha,
                     '--output', str(output)]
        with patch.object(sys, 'argv', arguments):
            self.assertEqual(analysis.main(), 2)
            with self.assertRaises(SystemExit):
                analysis.main()
        self.assertEqual(before, {path.name: cost.identity(path) for path in self.path.iterdir()})
        self.assertEqual(json.loads(output.read_text())['status'], 'PENDING')


if __name__ == '__main__':
    unittest.main()
