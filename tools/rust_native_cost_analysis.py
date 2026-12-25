"""Read-only paired software-cost analysis; never launches measurement clients."""
from __future__ import annotations

import argparse
import hashlib
import math
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.rust_native_cost import (calibrated_lot, canonical, identity, load_json,
    package_inventory, records, validate_response, write_new)
from tools.rust_performance_plan import CLIENTS, SEED, expand

BOOTSTRAP_REPLICATES = 50_000
BOOTSTRAP_SEED = SEED ^ 0x414E414C59534953
FAMILY_SIZE = 6
TAIL = .05 / (2 * FAMILY_SIZE)
RATIOS = {'A/D': ('A', 'D'), 'A/B': ('A', 'B'), 'C/B': ('C', 'B'),
          'D/C': ('D', 'C'), 'D/B': ('D', 'B')}


def percentile(sorted_values, probability):
    """Linear interpolation at (n-1)*p (type 7), including the endpoints."""
    position = (len(sorted_values) - 1) * probability
    lower = math.floor(position)
    fraction = position - lower
    return sorted_values[lower] * (1 - fraction) + sorted_values[math.ceil(position)] * fraction


def describe(values):
    if not values:
        return None
    ordered = sorted(values)
    return {'values': values, 'min': ordered[0], 'q1': percentile(ordered, .25),
            'median': percentile(ordered, .5), 'q3': percentile(ordered, .75), 'max': ordered[-1]}


def geometric_mean(log_values):
    return math.exp(math.fsum(log_values) / len(log_values))


def bootstrap(log_ratios, cell_id):
    rng = random.Random(f'{BOOTSTRAP_SEED}:{cell_id}')
    n = len(log_ratios)
    values = sorted(geometric_mean([log_ratios[rng.randrange(n)] for _ in range(n)])
                    for _ in range(BOOTSTRAP_REPLICATES))
    return [percentile(values, TAIL), percentile(values, 1 - TAIL)]


class Evidence:
    """Retain identities and detect changes while an analysis is reading files."""
    def __init__(self):
        self.inputs = {}

    def track(self, path, expected=None):
        actual = identity(path)
        if expected is not None and actual != expected:
            raise ValueError('input custody differs: ' + str(path))
        key = actual['path']
        if key in self.inputs and self.inputs[key] != actual:
            raise ValueError('input changed during analysis: ' + key)
        self.inputs[key] = actual
        return actual

    def json(self, path, expected=None):
        self.track(path, expected)
        value = load_json(path, 32 << 20)
        if not isinstance(value, dict):
            raise ValueError('evidence JSON must be an object: ' + str(path))
        return value

    def journal(self, path):
        if not path.exists():
            return []
        self.track(path)
        try:
            result = records(path)
        except AttributeError as error:
            raise ValueError('journal record must be an object: ' + str(path)) from error
        for row in result:
            canonical(row)  # Reject nonfinite JSON values anywhere in a journal.
        return result

    def verify(self):
        for path, expected in list(self.inputs.items()):
            self.track(path, expected)


def analyze(directory, manifest_sha256):
    directory = Path(directory).absolute()
    evidence = Evidence()
    manifest_path = directory / 'manifest.json'
    if evidence.track(manifest_path)['sha256'] != manifest_sha256:
        raise ValueError('manifest differs from the external SHA256 anchor')
    manifest = evidence.json(manifest_path)
    plan = manifest['matrix']
    if plan != expand():
        raise ValueError('frozen matrix differs from the complete predeclared engineering plan')
    for expected in manifest['artifacts']:
        evidence.track(expected['path'], expected)
    for package, expected in manifest.get('packages', {}).items():
        if package_inventory(package) != expected:
            raise ValueError('installed package inventory differs from the frozen manifest')
    cells = {cell['cell_id']: cell for cell in plan['cells']}
    failures, pending, by_phase = [], [], {}

    def fail(phase, block, client, reason, **detail):
        failures.append(dict(phase=phase, block_id=block, client=client, reason=reason, **detail))

    references = {}
    for row in evidence.journal(directory / 'cases.jsonl'):
        for field in ('stdout', 'stderr'):
            evidence.track(row[field]['path'], row[field])
        value = evidence.json(row['metadata']['path'], row['metadata'])
        original_response = evidence.json(row['stdout']['path'], row['stdout'])
        if any(value.get(name) != item for name, item in original_response.items()):
            raise ValueError('original case metadata differs from its preserved oracle stdout')
        key = (value['domain'], value['case_id'])
        if key in references or value['reference_artifact_id'] != manifest_sha256:
            raise ValueError('duplicate or foreign original reference case')
        references[key] = value

    def schedule(phase):
        if phase == 'pilot':
            selected = [dict(next(block for block in plan['blocks'] if block['cell_id'] == cell),
                block_id='pilot/' + cell) for cell in cells]
        else:
            selected = [block for block in plan['blocks']
                if phase == 'confirmation' or cells[block['cell_id']]['work'] == 'P1']
        return [(block, client, order) for block in selected
                for order, client in enumerate(block['clients'])]

    for phase in ('pilot', 'confirmation', 'observe'):
        rows = evidence.journal(directory / (phase + '.jsonl'))
        expected_schedule = schedule(phase)
        if len(rows) > len(expected_schedule):
            raise ValueError('journal has measurements outside the frozen schedule')
        seen = set()
        for index, row in enumerate(rows):
            block, client, order = expected_schedule[index]
            key = (row['block_id'], row['client'])
            if key in seen:
                raise ValueError('duplicate block/client measurement')
            seen.add(key)
            cell = cells[block['cell_id']]
            operation = 'observe_hash_bytes' if phase == 'observe' else cell['operation']
            expected = dict(index=index, block_id=block['block_id'], cell_id=block['cell_id'],
                case_id=block['case_id'], client=client, order=order, phase=phase,
                artifact_id=manifest_sha256, run_id=manifest['run_id'], suite=cell['suite'],
                size=cell['size'], backend_requested=cell['backend'], operation=operation,
                flags=['counts'] if phase == 'observe' else [])
            if any(row.get(name) != value or type(row.get(name)) is not type(value)
                   for name, value in expected.items()):
                raise ValueError('measurement identity/order differs from the frozen schedule')
            for stream in ('stdout', 'stderr'):
                if stream in row:
                    evidence.track(row[stream]['path'], row[stream])
                elif row['status'] == 'PASS':
                    raise ValueError('successful measurement omitted its response stream')
            if row['status'] == 'FAIL':
                fail(phase, block['block_id'], client, row.get('reason') or 'measurement failed',
                     difference=row.get('difference'), streams={key: row.get(key) for key in ('stdout', 'stderr')})
                continue
            if row['status'] != 'PASS':
                raise ValueError('unknown measurement status')
            value = evidence.json(row['stdout']['path'], row['stdout'])
            if value != row['measurement']:
                raise ValueError('journal measurement differs from its preserved stdout')
            domain = plan['pilot_domain'] if phase == 'pilot' else plan['input_domain']
            reference = references.get((domain, row['case_id']))
            if reference is None:
                raise ValueError('successful measurement has no preserved original reference')
            wire = bytes.fromhex(reference['wire_hex'])
            for name in ('input_sha256', 'context_hex', 'suite', 'size', 't', 'k', 'r', 'window_bytes'):
                if row[name] != reference[name]:
                    raise ValueError('measurement differs from its paired original reference: ' + name)
            if row['reference_wire_sha256'] != hashlib.sha256(wire).hexdigest():
                raise ValueError('original wire hash differs from its preserved bytes')
            lot = row['lot']
            if type(lot) is not int or not 1 <= lot <= 8192 or (phase != 'confirmation' and lot != 1):
                raise ValueError('invalid measurement lot')
            paths = {name: str(directory / 'work' / (name + '.bin'))
                     for name in ('context', 'message', 'evidence')}
            command = [*manifest['config']['commands'][client], operation, paths['context'],
                paths['message'], paths['evidence'] if operation in ('structure_from_wire', 'verify_from_wire')
                else '-', cell['backend'], str(lot), str(cell['chunk_size'] or 0)]
            if row['command'] != command:
                raise ValueError('client command differs from its frozen configuration and inputs')
            if row['wire_sha256'] != (hashlib.sha256(wire).hexdigest()
                    if operation not in ('structure_from_wire', 'verify_from_wire') else None):
                raise ValueError('journal output wire hash differs from the checked response')
            try:
                validate_response(value, client, cell, lot, wire, operation)
                if row['backend_used'] != value['backend_used']:
                    raise ValueError('journal backend differs from actual client response')
                if value['elapsed_ns'] <= 0:
                    raise ValueError('nonpositive elapsed time cannot be a cost ratio')
                ns_per_op = value['elapsed_ns'] / lot
                if not math.isfinite(ns_per_op) or row.get('ns_per_op') != ns_per_op:
                    raise ValueError('recorded ns_per_op differs from elapsed_ns / lot')
            except ValueError as error:
                fail(phase, block['block_id'], client, str(error))
        by_phase[phase] = rows

    calibration_path = directory / 'calibration.json'
    calibration = None
    if calibration_path.exists():
        calibration = evidence.json(calibration_path,
            evidence.json(directory / 'calibration.identity.json'))
        pilots = by_phase['pilot']
        lots = [dict(cell_id=row['cell_id'], client=row['client'], lot=calibrated_lot(
            row['measurement']['elapsed_ns'], cells[row['cell_id']]['fixed_lot']))
            for row in pilots if row['status'] == 'PASS']
        if (len(pilots) != 296 or len(lots) != 296 or calibration['lots'] != lots
                or calibration['artifact_id'] != manifest_sha256
                or calibration['pilot_sha256'] != evidence.track(directory / 'pilot.jsonl')['sha256']
                or calibration.get('frozen_before_confirmation') is not True
                or (calibration.get('target_ns'), calibration.get('minimum'), calibration.get('maximum'))
                   != (100_000_000, 1, 8192)):
            raise ValueError('calibration differs from the complete pilot and frozen lot rule')
        frozen_lots = {(row['cell_id'], row['client']): row['lot'] for row in lots}
        if any(row['lot'] != frozen_lots[(row['cell_id'], row['client'])]
               for row in by_phase['confirmation']):
            raise ValueError('confirmation changed the predeclared calibrated lot')
    else:
        pending.append('complete pilot calibration is absent')

    complete_receipt = False
    for phase in by_phase:
        path = directory / (phase + '-complete.json')
        if path.exists():
            receipt = evidence.json(path)
            if (receipt.get('phase'), receipt.get('artifact_id'), receipt.get('status'), receipt.get('measurements')) != (
                    phase, manifest_sha256, 'PASS', len(schedule(phase))):
                raise ValueError('completed phase receipt identity differs')
            if (len(by_phase[phase]) != len(schedule(phase))
                    or any(row['status'] != 'PASS' for row in by_phase[phase])):
                raise ValueError('completed phase receipt claims incomplete or failed data')
            evidence.track(directory / (phase + '.jsonl'), receipt['journal'])
            evidence.track(calibration_path, receipt['calibration'])
            if phase == 'confirmation':
                complete_receipt = True
    if not complete_receipt:
        pending.append('confirmation-complete receipt is absent')
    if not (directory / 'pilot-complete.json').exists():
        pending.append('pilot-complete receipt is absent')
    if (len(by_phase['observe']) != len(schedule('observe'))
            or not (directory / 'observe-complete.json').exists()):
        pending.append('separate P1 observations or their completion receipt are incomplete')
    diagnostic_path = directory / 'first-diagnostic.json'
    if diagnostic_path.exists():
        detail = evidence.json(diagnostic_path)
        fail(detail.get('phase'), detail.get('block_id'), detail.get('client'),
             detail.get('reason') or 'preserved acquisition diagnostic', diagnostic=detail)
    state_path = directory / 'state.json'
    if state_path.exists():
        active = evidence.json(state_path).get('inflight')
        if active and active['index'] >= len(by_phase[active['phase']]):
            fail(active['phase'], active['block_id'], active['client'], 'inflight measurement has unknown outcome')
    for row in evidence.journal(directory / 'observation-comparisons.jsonl'):
        if row.get('artifact_id') != manifest_sha256 or row.get('status') not in ('PASS', 'FAIL'):
            raise ValueError('foreign or malformed observation comparison')
        if row['status'] == 'FAIL':
            fail('observe', row.get('block_id'), row.get('client'), 'compatible counters diverged', diagnostic=row)
    observed = {}
    for row in by_phase['observe']:
        if row['status'] == 'PASS':
            observed.setdefault(row['block_id'], {})[row['client']] = row['measurement']['counts']
    for block, values in observed.items():
        if set(values) == set(CLIENTS) and any(value != values['A'] for value in values.values()):
            fail('observe', block, None, 'compatible counters diverged in raw paired observations')

    invalid_pairs = {(row['block_id'], row['client']) for row in failures if row['phase'] == 'confirmation'}
    measured = {(row['block_id'], row['client']): row for row in by_phase['confirmation']}
    results = []
    for cell in plan['cells']:
        paired, missing = [], []
        for block in plan['blocks']:
            if block['cell_id'] != cell['cell_id']:
                continue
            values = {}
            for client in CLIENTS:
                row = measured.get((block['block_id'], client))
                if row and row['status'] == 'PASS' and (block['block_id'], client) not in invalid_pairs:
                    values[client] = row['measurement']['elapsed_ns'] / row['lot']
                else:
                    reason = 'not acquired' if row is None else row.get('reason') or 'invalid measurement'
                    missing.append({'block_id': block['block_id'], 'client': client,
                        'reason': reason})
            if set(values) == set(CLIENTS):
                paired.append({'block_id': block['block_id'], 'ns_per_op': values})
        ratios = {}
        for name, (left, right) in RATIOS.items():
            logs = [math.log(row['ns_per_op'][left]) - math.log(row['ns_per_op'][right]) for row in paired]
            ratios[name] = {'geometric_mean': geometric_mean(logs) if logs else None,
                'values': [math.exp(value) for value in logs]}
        results.append({'cell': cell, 'n_planned': cell['repetitions'], 'n_valid': len(paired),
            'excluded_or_missing': missing, 'paired_blocks': paired, 'ratios': ratios,
            'clients': {client: describe([row['ns_per_op'][client] for row in paired]) for client in CLIENTS},
            'resource_costs': {client: {
                **{field + '_per_op': describe([measured[(block['block_id'], client)]['measurement'][field]
                    / measured[(block['block_id'], client)]['lot'] for block in paired])
                   for field in ('own_cpu_ns', 'child_cpu_ns')},
                **{field: describe([measured[(block['block_id'], client)]['measurement'][field]
                    for block in paired]) for field in ('rss_bytes', 'child_rss_bytes')}} for client in CLIENTS},
            'uncertainty': 'descriptive_only' if cell['repetitions'] == 5 else 'no_interval_declared'})
    primary = [row for row in results if row['cell']['work'] == 'P1'
               and row['cell']['size'] in (1 << 20, 64 << 20)]
    if len(primary) != FAMILY_SIZE:
        raise ValueError('primary family must contain exactly six predeclared cells')
    if any(row['n_valid'] != row['n_planned'] for row in results):
        pending.append('paired confirmation matrix is incomplete')
    status = 'INVALID' if failures else ('PENDING' if pending else 'COMPLETE')
    if status == 'COMPLETE':
        for row in primary:
            logs = [math.log(value['ns_per_op']['A']) - math.log(value['ns_per_op']['D'])
                    for value in row['paired_blocks']]
            lower, upper = bootstrap(logs, row['cell']['cell_id'])
            classification = ('substantial_improvement' if lower > 1.25 else
                'improvement' if lower > 1 else 'material_regression' if upper < .95 else 'uncertain')
            row['uncertainty'] = {'ratio': 'A/D', 'interval': [lower, upper],
                'classification': classification, 'approximate_percentile_interval': True}
    evidence.verify()
    return {'schema': 'sigma-native-cost-analysis-v1', 'status': status,
        'manifest_sha256': manifest_sha256, 'inputs': list(evidence.inputs.values()),
        'conditions': {name: manifest.get(name) for name in ('host', 'git',
            'original_interpreter', 'native_interpreter', 'sampler_interval_ms')},
        'ordinary_comparison_only': True,
        'observations_complete': (directory / 'observe-complete.json').exists(),
        'analysis_source': identity(Path(__file__)), 'analysis_python': sys.version,
        'bootstrap': {'replicates': BOOTSTRAP_REPLICATES, 'seed': BOOTSTRAP_SEED,
            'cell_seed_recipe': 'random.Random(f"{seed}:{cell_id}")', 'unit': 'paired block',
            'family_size': FAMILY_SIZE, 'family_confidence': .95,
            'two_sided_percentiles': [TAIL, 1 - TAIL], 'quantile': 'linear interpolation at (n-1)*p'},
        'cells': results, 'primary_cell_ids': [row['cell']['cell_id'] for row in primary],
        'failures': failures, 'pending': pending,
        'decision': 'INVALID' if failures else 'PENDING' if pending else 'REVIEW_MATERIAL_REGRESSION'
            if any(row['uncertainty']['classification'] == 'material_regression' for row in primary)
            else 'PRIMARY_CELL_RESULTS_ONLY',
        'general_speedup_claim': None, 'default_engine_change_authorized': False,
        'limits': ['Ratios describe these software implementations and host conditions; they do not isolate causal interpreter overhead.',
            'RSS resources are getrusage process-lifetime peaks including setup and warmups; child RSS is the maximum of one waited child, not an aggregate.',
            'Unmeasured allocation/copy/source/spool fields remain null in the preserved client responses; no zero is inferred.',
            'Five-repeat cells are descriptive only. No tail estimate or overall speedup is inferred.',
            'Functional, delivery and default-engine decisions require separate review.'],
        'scientific_acquisition_performed': False, 'measurements_acquired_by_analysis': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--manifest-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(args.run.resolve()):
        parser.error('write a fresh analysis output outside the immutable run directory')
    try:
        result = analyze(args.run, args.manifest_sha256)
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as error:
        result = {'schema': 'sigma-native-cost-analysis-v1', 'status': 'INVALID',
            'decision': 'INVALID', 'reason': str(error), 'manifest_sha256': args.manifest_sha256,
            'analysis_source': identity(Path(__file__)), 'measurements_acquired_by_analysis': False}
    write_new(args.output, result)
    print(canonical({'status': result['status'], 'output': str(args.output)}))
    return 0 if result['status'] == 'COMPLETE' else 2


if __name__ == '__main__':
    raise SystemExit(main())
