"""Independent recount of persisted primary endpoints; no acquisition imports called."""

import hashlib
import json
import math
import statistics
from collections import Counter
from fractions import Fraction
from pathlib import Path

from scipy.special import betainc
from scipy.stats import t as student_t

from experiments.runner import decode_payload  # Storage decoding only.

DATA = Path('/tmp/sigma-paper-data')
REPORT = DATA / 'report'
OUT = Path('/tmp/sigma-conclusion-review-20261216/statistics-independent.json')
manifest_path = Path(json.loads((DATA / 'active-confirmatory.json').read_bytes())['manifest'])
manifest_bytes = manifest_path.read_bytes()
manifest = json.loads(manifest_bytes)
manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
reported = {row['hypothesis']: row for row in json.loads((REPORT / 'primary-tests.json').read_bytes())}
window_report = json.loads((REPORT / 'window-exact.json').read_bytes())
source_hashes = {}
checks = Counter()
inputs = {f'H{i}': [] for i in range(1, 10)}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def select(section, **conditions):
    return sorted((b for b in manifest['blocks'] if b['parameters']['section'] == section
                   and all(b['parameters'].get(k) == v for k, v in conditions.items())),
                  key=lambda b: b['block_id'])


def record(block, decoded=True):
    directory = manifest_path.parent / block['battery'] / block['block_id']
    path = directory / 'record.json'
    raw = json.loads(path.read_bytes())
    assert raw['manifest_hash'] == manifest_hash
    assert raw['status'] in {'completed', 'no-match'}
    assert raw['run_key'] == [manifest['plan_hash'], block['battery'], block['cell'], block['block']]
    source_hashes[str(path)] = sha(path)
    checks['raw_record_identities'] += 1
    return decode_payload(raw['data'], directory) if decoded else raw['data']


def collisions(values):
    return sum(math.comb(count, 2) for count in Counter(values).values())


def add(hypothesis, block, metrics, favorable):
    inputs[hypothesis].append({'block_id': block['block_id'], 'metrics': metrics, 'favorable': favorable})


for block in select('T1'):
    data = record(block)
    cells = [cell for cell in data['cells'] if cell['n'] == cell['h'] == 8]
    assert len(cells) == 1 and cells[0]['histories'] == 256
    observed = {}
    for label, name in [('binding', 'BindingOnly'), ('history', 'HistoryFeedback'), ('hidden', 'HiddenState')]:
        treatment = cells[0]['treatments'][name]
        values = list(treatment['visible'])
        if name == 'BindingOnly':
            assert treatment['evaluations'] == 1 and treatment['represented_inputs'] == 256 and len(values) == 1
            values *= 256
        assert len(values) == 256
        count = collisions(values)
        assert count == treatment['visible_classes']['collision_pairs']
        observed['C_' + label] = count
        checks['T1_collision_recounts'] += 1
    a, b, c = observed['C_binding'], observed['C_history'], observed['C_hidden']
    add('H1', block, observed, a > 0 and 2*b <= a)
    add('H2', block, observed, b > 0 and c > 0 and b <= 2*c and c <= 2*b)


for block in select('shared-tables'):
    data = record(block)
    prepared = data['prepared']
    assert list(prepared['candidates']) == list(range(4096))
    anchors = list(prepared['anchors'])
    assert len(anchors) == len(prepared['xof16']) == 4096

    def window_pairs(table_name, k, anchored=False):
        table = data['tables'][table_name]
        assert table['t'] == 2 and k in table['k_values']
        stride = table['indices']
        assert len(table['states']) == 4096*stride
        values = [tuple(table['states'][i*stride+2:i*stride+2+k]) for i in range(4096)]
        if anchored:
            values = [(anchors[i], *values[i]) for i in range(4096)]
        count = collisions(values)
        key = table_name + '/' + str(k) + ('/anchor' if anchored else '')
        assert count == window_report[block['block_id']]['summaries'][key]['collision_pairs']
        checks['W_collision_recounts'] += 1
        return count

    binding, history = window_pairs('fixed/8/BindingOnly', 2), window_pairs('fixed/8/HistoryFeedback', 2)
    anchor = collisions(anchors)
    assert anchor == window_report[block['block_id']]['anchor_pairs']
    aw2, aw3 = window_pairs('derived/4/HistoryFeedback', 2, True), window_pairs('derived/4/HistoryFeedback', 3, True)
    axof = collisions([(a, value >> 4) for a, value in zip(anchors, prepared['xof16'])])
    add('H3', block, {'C_binding': binding, 'C_history': history}, binding > 0 and 2*history <= binding)
    add('H4', block, {'C_anchor': anchor, 'C_anchor_window': aw2}, anchor > 0 and 2*aw2 <= anchor)
    add('H5', block, {'C_anchor_xof': axof, 'C_anchor_window': aw3}, axof > 0 and aw3 < 2*axof)


component_only = []
dependency_links = {}
for block in select('D3'):
    data = record(block)
    assert data['source_pair_index'] == block['block'] and data['absolute_index'] == 2
    dependency_links[block['block']] = data
    sums = {}
    for treatment_name, treatment in data['treatments'].items():
        base = [int(value, 16) for value in treatment['base_hex']]
        matrix = [[(int(value, 16) ^ base[j]).bit_count() for j, value in enumerate(intervention)]
                  for intervention in treatment['interventions_hex']]
        assert matrix == treatment['changed_bits_matrix']
        total = sum(matrix[i][j] for i in range(4) for j in range(4) if i != j)
        assert total == treatment['off_diagonal_changed_bits_sum']
        sums[treatment_name] = total
        checks['D3_endpoint_matrix_recounts'] += 1
    component_only.append(sums['ComponentOnly'])
    add('H6', block, {'off_diagonal_changed_bits': sums['VectorCoupled']}, sums['VectorCoupled'] > 1536)


suite_order = ('Sigma-Wide', 'Sigma-Deep', 'Sigma-DeepVector')
algorithm_counts = {name: [] for name in (*suite_order, 'SHA-512', 'SHAKE256-512')}
for block in select('D1-D2', size=128, corpus='uniform'):
    data = record(block, decoded=False)
    assert data['pair_index'] == block['block']
    changed = {}
    for name, pair in data['pairs'].items():
        assert len(bytes.fromhex(pair['left_endpoint_hex'])) == len(bytes.fromhex(pair['right_endpoint_hex'])) == 64
        difference = int(pair['left_endpoint_hex'], 16) ^ int(pair['right_endpoint_hex'], 16)
        changed[name] = difference.bit_count()
        assert changed[name] == pair['projection']['changed_bits']
        assert difference == int(pair['projection']['difference_hex'], 16)
        algorithm_counts[name].append(changed[name])
        checks['D1_endpoint_hamming_recounts'] += 1
        if name in suite_order:
            for side in ('left', 'right'):
                trace = pair[side + '_trace']
                first_public = next(row['hex'] for row in trace['states'] if row['index'] == trace['target_round'])
                assert pair[side + '_endpoint_hex'] == first_public[:128]
                checks['D1_endpoint_first_public_512bit_support'] += 1
    if data['pair_index'] < 40:
        linked = dependency_links[data['pair_index']]
        trace = data['pairs']['Sigma-DeepVector']['left_trace']
        assert linked['context_hex'] == trace['context_hex'] and linked['binding_hex'] == trace['binding_hex']
        assert linked['state_hex'] == next(row['hex'] for row in trace['states'] if row['index'] == 2)
        assert linked['history_hex'] == next(row['hex'] for row in trace['histories'] if row['index'] == 2)
        assert linked['seed'] == data['seed']
        checks['D3_first40_left_D1_dependency_support'] += 1
    for i, suite in enumerate(suite_order, 7):
        inputs['H' + str(i)].append({'block_id': block['block_id'], 'sigma_changed_bits': changed[suite],
                                    'xof_changed_bits': changed['SHAKE256-512'],
                                    'difference_bits': changed[suite]-changed['SHAKE256-512']})


results = {}
for i in range(1, 7):
    key = 'H' + str(i)
    rows = inputs[key]
    assert len(rows) == len({row['block_id'] for row in rows}) == 40
    successes = sum(row['favorable'] for row in rows)
    p = Fraction(sum(math.comb(40, j) for j in range(successes, 41)), 2**40)
    results[key] = {'observed_blocks': 40, 'favorable_blocks': successes, 'p_value': float(p), 'p_value_exact': str(p)}
    if successes == 40:
        results[key]['q_ci95'] = {'lower': 0.025**(1/40), 'upper': 1.0}

for key in ('H7', 'H8', 'H9'):
    rows = inputs[key]
    assert len(rows) == len({row['block_id'] for row in rows}) == 400
    differences = [row['difference_bits'] for row in rows]
    mean, sd = statistics.fmean(differences), statistics.stdev(differences)
    se = sd / 20
    # Student-t positive-tail formula via the incomplete beta, independently of stats.t.sf/cdf.
    def tail(value):
        return 0.5*float(betainc(399/2, 0.5, 399/(399+value*value)))
    left, right = tail((mean+4)/se), tail((4-mean)/se)
    radius = float(student_t.ppf(0.95, 399))*se
    results[key] = {'observed_blocks': 400, 'mean_difference_bits': mean, 'sd_difference_bits': sd,
                    'p_left': left, 'p_right': right, 'p_value': max(left, right),
                    'descriptive_90pct_t_ci': [mean-radius, mean+radius],
                    'conservative_bonferroni_sufficient_t_ci': [
                        mean-float(student_t.ppf(1-0.05/9, 399))*se,
                        mean+float(student_t.ppf(1-0.05/9, 399))*se]}

running = 0.0
for rank, key in enumerate(sorted(results, key=lambda key: results[key]['p_value'])):
    running = max(running, min(1.0, (9-rank)*results[key]['p_value']))
    results[key]['p_holm'] = running
    results[key]['reject'] = running <= 0.05

for key, result in results.items():
    saved = reported[key]
    assert saved['status'] == 'available' and saved['family_size'] == 9
    for field in ('observed_blocks', 'favorable_blocks', 'p_value', 'p_holm', 'p_left', 'p_right', 'mean_difference_bits', 'sd_difference_bits', 'reject'):
        if field in result:
            assert math.isclose(result[field], saved[field], rel_tol=2e-12, abs_tol=1e-14), (key, field, result[field], saved[field])

runner_report = json.loads((REPORT / 'runner-report.json').read_bytes())
assert runner_report['hypotheses'] == list(reported.values())
descriptives = json.loads((REPORT / 'descriptives.json').read_bytes())
paired = [row for row in descriptives if row['metric'] == 'paired_difference_from_xof'
          and json.loads(row['condition']).get('size') == 128
          and json.loads(row['condition']).get('corpus') == 'uniform']
assert len(paired) == 3
for row in paired:
    hypothesis = 'H' + str(7 + suite_order.index(row['series']))
    assert row['clusters'] == 400
    assert set(row['resampling_unit_ids']) == {entry['block_id'] for entry in inputs[hypothesis]}
    assert row['estimate'] == results[hypothesis]['mean_difference_bits']
    checks['paired_bootstrap_support_and_mean'] += 1

def describe(values):
    return {'min': min(values), 'mean': statistics.fmean(values), 'max': max(values)}

effects = {
 'H1_history_over_binding': describe([r['metrics']['C_history']/r['metrics']['C_binding'] for r in inputs['H1']]),
 'H2_history_over_hidden': describe([r['metrics']['C_history']/r['metrics']['C_hidden'] for r in inputs['H2']]),
 'H3_history_over_binding': describe([r['metrics']['C_history']/r['metrics']['C_binding'] for r in inputs['H3']]),
 'H4_anchor_window_over_anchor': describe([r['metrics']['C_anchor_window']/r['metrics']['C_anchor'] for r in inputs['H4']]),
 'H5_anchor_window_over_anchor_xof12': describe([r['metrics']['C_anchor_window']/r['metrics']['C_anchor_xof'] for r in inputs['H5']]),
 'H5_context_counts_versus_XOF12': {
     'window_more_collisions': sum(r['metrics']['C_anchor_window'] > r['metrics']['C_anchor_xof'] for r in inputs['H5']),
     'equal_collisions': sum(r['metrics']['C_anchor_window'] == r['metrics']['C_anchor_xof'] for r in inputs['H5']),
     'window_fewer_collisions': sum(r['metrics']['C_anchor_window'] < r['metrics']['C_anchor_xof'] for r in inputs['H5'])},
 'H6_normalized_off_diagonal': describe([r['metrics']['off_diagonal_changed_bits']/(12*512) for r in inputs['H6']]),
 'D3_ComponentOnly_off_diagonal': describe(component_only),
 'D1_algorithm_changed_bits': {key: describe(values) for key, values in algorithm_counts.items()},
}
payload = {
 'schema': 'sigma-independent-primary-conclusion-review-v1', 'reviewer': 'library_validation',
 'source_commit': '8736a6face6b9d7b00d76b27c964364332cbd4af',
 'source_hash': manifest['source_hash'], 'manifest_hash': manifest_hash,
 'method': 'Persisted raw endpoint and state-array recounts; independent integer predicates, exact rational binomial tails, Student-t tails via incomplete beta, Holm over all nine. Shared runner codec only decodes stored arrays; no evaluation or acquisition function is called.',
 'checks': dict(checks), 'results': results, 'effects': effects,
 'reported_descriptive_paired_intervals': paired, 'primary_inputs': inputs,
 'input_file_sha256': {**source_hashes, **{str(REPORT/name): sha(REPORT/name) for name in ['primary-tests.json','runner-report.json','window-exact.json','descriptives.json','coverage.json','provenance.json']}},
 'all_primary_results_match': True, 'new_acquisition_performed': False,
 'supported': list(results), 'not_supported': [], 'unavailable': [],
 'limitations': ['H1-H5 concern finite reduced models and context-level criteria; no extrapolation to full-width attacks.',
                 'H2 is factor-two context consistency, not equivalence of functions.',
                 'H6 is intervention coupling at a fixed state/index, not proof of cryptographic independence.',
                 'H7-H9 establish the specified mean four-bit TOST endpoint under paired Student-t assumptions; not equality of distributions or security.',
                 'Ordinary bootstrap intervals and effect ranges are descriptive and pointwise; familywise adjustment applies to the nine declared tests.',
                 'This review does not certify external audit, timing isolation, resource compliance or production readiness.'],
}
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(payload, sort_keys=True, indent=2)+'\n')
print(json.dumps({'artifact': str(OUT), 'sha256': sha(OUT), 'checks': dict(checks), 'results': results, 'effects': effects}, indent=2))
