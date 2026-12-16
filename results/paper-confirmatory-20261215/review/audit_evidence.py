"""Archival source of the read-only inline evidence audit, consolidated for review.

The final receipt was produced by three inline stages, not by executing this
archival file. The two intermediate receipts remain beside it. They document
two corrected reviewer assumptions: D3 inherits its D1 source seed, and the
ledger policy envelope retains one historical field absent from the report.

This consolidation preserves the checks and calculations used by those stages,
including the corrected predicates. It has not been re-executed. It never
imports project code, generates observations, runs a bootstrap, or changes the
frozen sources, raw data, report, ledger, seeds or custody copies. Its only
optional output is a NEW local audit receipt; existing receipts are refused.
"""

from __future__ import annotations

import argparse
import ast
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import time

DATA = Path('/tmp/sigma-paper-data')
REPORT = DATA / 'report'
FROZEN = Path('/tmp/sigma-paper-automatic-work')
EDITORIAL = Path('/tmp/sigma-paper-unlimited-work')
MIRRORS = (
    Path('/var/tmp/sigma-framework-resume-20261214/paper-automatic-campaign'),
    Path('/home/alfred/Documentos/python/sigma-framework-r15-local-data/paper-automatic-campaign'),
)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    return sha(path.read_bytes())


def load(path):
    return json.loads(path.read_bytes())


def directory_hash(directory):
    return sha(canonical([
        (p.relative_to(directory).as_posix(), digest(p))
        for p in sorted(directory.rglob('*')) if p.is_file()
    ]))


def audit(output):
    started, cpu_started = time.monotonic_ns(), time.process_time_ns()
    checks = {}
    result = {
        'schema': 'sigma-conclusion-evidence-independent-v1',
        'reviewer': 'library_surface',
        'scope': 'Read-only existing-evidence verification; no acquisition or bootstrap',
        'checks': checks,
        'archival_consolidation': True,
    }

    def check(name, condition, detail=None):
        if not condition:
            raise ValueError(name)
        checks[name] = {'passed': True}
        if detail is not None:
            checks[name]['detail'] = detail

    def close(a, b):
        return math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-8)

    try:
        report = load(REPORT / 'runner-report.json')
        index = load(REPORT / 'evidence-index.json')
        provenance = load(REPORT / 'provenance.json')
        coverage = load(REPORT / 'coverage.json')
        ledger = load(DATA / 'resource-ledger.json')
        policy = load(REPORT / 'execution-policy.json')
        artifacts = report['artifacts']
        check('declared_52_maps_agree', len(artifacts) == 52 and artifacts == index['artifacts'])
        for name, metadata in artifacts.items():
            path = REPORT / name
            check('artifact:' + name, path.is_file() and not path.is_symlink()
                  and path.stat().st_size == metadata['bytes']
                  and digest(path) == metadata['sha256'])
        check('report_directory_55_files', {p.name for p in REPORT.iterdir()} == set(artifacts)
              | {'runner-report.json', 'evidence-index.json', 'execution-policy.json'})
        result['report_files'] = {
            p.name: {'sha256': digest(p), 'bytes': p.stat().st_size}
            for p in sorted(REPORT.iterdir())
        }
        manifest_path = Path(load(DATA / 'active-confirmatory.json')['manifest'])
        base = manifest_path.parent
        manifest = load(manifest_path)
        manifest_hash = sha(canonical(manifest))
        source_hash = sha(canonical(manifest['source_files']))
        check('manifest_and_source_identity', manifest_path.read_bytes() == canonical(manifest)
              and manifest_hash == base.name == provenance['manifest_hash']
              and source_hash == manifest['source_hash'] == provenance['source_hash']
              == policy['source_hash'])
        check('frozen_72_files_unchanged', len(manifest['source_files']) == 72
              and all(digest(FROZEN / name) == value
                      for name, value in manifest['source_files'].items()))
        commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=FROZEN,
                                         text=True).strip()
        clean = subprocess.check_output(['git', 'status', '--porcelain'], cwd=FROZEN,
                                        text=True).strip()
        check('frozen_commit_clean', commit == '8736a6face6b9d7b00d76b27c964364332cbd4af'
              and not clean)
        result['identities'] = {'commit': commit, 'source_hash': source_hash,
                                'manifest_hash': manifest_hash, 'plan_hash': manifest['plan_hash']}
        blocks = {b['block_id']: b for b in manifest['blocks']}
        check('4153_unique_manifest_blocks', len(blocks) == len(manifest['blocks']) == 4153)
        observed = {p.name for battery in ('C', 'T', 'W', 'D', 'A', 'P')
                    for p in (base / battery).iterdir() if p.is_dir()}
        check('exact_raw_directory_coverage', observed == set(blocks))
        attempts = {a['output']: a for a in ledger['attempts']
                    if a.get('output', '').startswith(str(base / 'jobs') + '/')}
        records, censored = {}, []
        statuses, groups = collections.Counter(), collections.Counter()
        conformance = dict.fromkeys(('reference_vectors', 'routes', 'negative_cases',
                                    'mutation_trials'), 0)
        accepted = 0
        for identity, block in blocks.items():
            key = [manifest['plan_hash'], block['battery'], block['cell'], block['block']]
            directory = base / block['battery'] / identity
            receipt_path = directory / 'receipt.json'
            receipt = load(receipt_path)
            raw = (directory / 'record.json').read_bytes()
            record = json.loads(raw)
            summary_path = base / 'jobs' / (identity + '.json')
            summary = load(summary_path)
            attempt = attempts[str(summary_path)]
            if not (sha(canonical(key)) == identity
                    and receipt['run_key'] == record['run_key'] == key
                    and receipt['manifest_hash'] == record['manifest_hash'] == manifest_hash
                    and record['schema'] == 'sigma-paper-block-v1'
                    and receipt['schema'] == 'sigma-paper-block-receipt-v1'
                    and receipt['files']['record.json'] == {'bytes': len(raw), 'sha256': sha(raw)}
                    and summary['block_id'] == identity
                    and summary['receipt_sha256'] == digest(receipt_path)
                    and summary['status'] == record['status']
                    and attempt['status'] == 'completed'
                    and digest(summary_path) == attempt['output_sha256']):
                raise ValueError('record/receipt/summary/ledger binding: ' + identity)
            records[identity] = record
            statuses[record['status']] += 1
            groups[block['battery'] + '/' + block['parameters']['section']] += 1
            if record['status'] == 'censored':
                censored.append(identity)
            if block['battery'] != 'C':
                continue
            data, section = record['data'], block['parameters']['section']
            if section == 'C1-C2':
                conformance['reference_vectors'] += data['reference_vectors']
                conformance['routes'] += len(data['routes'])
                if not all(x['equal'] is True and x['status'] == 'completed'
                           and all(x['intermediate_checks'].values()) for x in data['routes']):
                    raise ValueError('conformance route: ' + identity)
            elif section == 'C3-negative':
                conformance['negative_cases'] += len(data['cases'])
                if not all(x['satisfied'] is True for x in data['cases']):
                    raise ValueError('negative contract: ' + identity)
            else:
                conformance['mutation_trials'] += len(data['trials'])
                accepted += sum(x['accepted'] for x in data['trials'])
                if not all(x['satisfied'] is True for x in data['trials']):
                    raise ValueError('mutation contract: ' + identity)
        check('all_4153_record_receipt_summary_ledger_bindings', True)
        check('coverage_and_status_agree', dict(statuses) == coverage['status_counts']
              == {'completed': 4149, 'censored': 4} and coverage['exact_complete'] is True
              and coverage['expected_count'] == coverage['valid_count']
              == coverage['observed_unique_count'] == 4153
              and all(not coverage[k] for k in ('missing', 'invalid', 'duplicates',
                                               'unexpected', 'analysis_issues'))
              and report['runner_audit']['complete'] is True)
        check('coverage_groups_agree', set(groups) == set(coverage['groups']) and all(
            len(coverage['groups'][key]['expected']) == len(coverage['groups'][key]['valid']) == count
            and not coverage['groups'][key]['invalid'] and not coverage['groups'][key]['missing']
            for key, count in groups.items()))
        check('conformance_counts', conformance == {'reference_vectors': 102, 'routes': 814,
                                                  'negative_cases': 48, 'mutation_trials': 12288})
        t1 = load(REPORT / 'T1-construction_and_conformance.json')['rows']
        check('T1_table_matches_raw', len(t1) == 153 and all(x['status'] == 'completed' for x in t1)
              and {key: sum(x[key] for x in t1) for key in conformance} == conformance)
        result['conformance'] = {**conformance, 'accepted_mutations_satisfying_contract': accepted,
                                 'all_contracts_satisfied': True}
        selected = {next(i for i, b in blocks.items()
                         if b['battery'] + '/' + b['parameters']['section'] == group)
                    for group in groups} | set(censored)
        selected |= {i for i, b in blocks.items() if b['block'] == 0 and b['battery'] == 'P'
                     and b['parameters']['section'] in ('P1', 'P8')
                     and b['parameters'].get('size') == 1048576}
        samples, files, byte_count = [], 0, 0
        for identity in sorted(selected):
            block = blocks[identity]
            directory = base / block['battery'] / identity
            receipt = load(directory / 'receipt.json')
            check('sample_fileset:' + identity, {p.name for p in directory.iterdir()}
                  == set(receipt['files']) | {'receipt.json'})
            for name, metadata in receipt['files'].items():
                path = directory / name
                if not (Path(name).name == name and path.is_file() and not path.is_symlink()
                        and path.stat().st_size == metadata['bytes']
                        and digest(path) == metadata['sha256']):
                    raise ValueError('sample file integrity: ' + identity + '/' + name)
                files += 1
                byte_count += metadata['bytes']
            data = records[identity]['data']
            if isinstance(data.get('seed'), str):
                expected_seed = block['input_seed_hex']
                if block['parameters']['section'] == 'D3':
                    parent = next(b for b in blocks.values() if b['parameters']
                                  == {'section': 'D1-D2', 'size': 128, 'corpus': 'uniform'}
                                  and b['block'] == block['block'])
                    expected_seed = parent['input_seed_hex']
                    check('D3_seed_binds_D1_source', data['seed']
                          == records[parent['block_id']]['data']['seed'] == expected_seed)
                else:
                    check('sample_seed:' + identity, data['seed'] == expected_seed)
            metrics = data.get('metrics', {})
            if metrics.get('wire_hex'):
                check('sample_wire:' + identity,
                      sha(bytes.fromhex(metrics['wire_hex'])) == metrics['output_sha256'])
            if metrics.get('baseline_output_sha256') and block['parameters']['section'] == 'P8':
                check('sample_backend_parity:' + identity,
                      metrics['output_sha256'] == metrics['baseline_output_sha256'])
            samples.append({'block_id': identity, 'battery': block['battery'],
                            'parameters': block['parameters'], 'status': records[identity]['status'],
                            'receipt_sha256': digest(directory / 'receipt.json'),
                            'files': len(receipt['files'])})
        result['raw_sample'] = {'blocks': samples, 'files_checked': files, 'bytes_checked': byte_count}
        result['coverage'] = {'groups': dict(groups), 'status_counts': dict(statuses),
                              'not_applicable_top_level': 0, 'censored': censored}
        check('censored_A2_are_retained_not_success', all(
            blocks[i]['parameters']['section'] == 'A2'
            and records[i]['data']['selected_index'] is None
            and records[i]['data']['examined_candidates'] == 40 for i in censored))
        f5 = load(REPORT / 'F5-computational_performance.json')['observations']
        f6 = load(REPORT / 'F6-structural_cost_adaptivity.json')['observations']
        f7 = load(REPORT / 'F7-algorithm_tradeoffs.json')['observations']
        t3 = load(REPORT / 'T3-computational_evaluation.json')['rows']
        check('T3_is_exact_F5_F6_F7_rows', collections.Counter(canonical(x) for x in t3)
              == collections.Counter(canonical(x) for x in f5 + f6 + f7))
        numeric_checks = 0
        for row in f5:
            metric = row['metric']
            if metric in ('wall_time_ns', 'throughput_mib_s', 'rss_peak_bytes',
                          'rss_aggregate_sample_peak_bytes', 'source_read_bytes',
                          'spool_highwater_bytes') and row['estimate'] is not None:
                values = [records[i]['data']['metrics'][metric] for i in row['source_ids']]
                if not close(sum(values) / len(values), row['estimate']):
                    raise ValueError('F5 descriptive arithmetic: ' + row['condition'] + metric)
                numeric_checks += 1
            elif metric in ('speedup', 'parallel_efficiency'):
                condition = json.loads(row['condition'])
                ids = list(dict.fromkeys(row['source_ids']))
                serial = [records[i]['data']['metrics']['wall_time_ns'] for i in ids
                          if blocks[i]['parameters']['backends'] == 'serial']
                parallel = [records[i]['data']['metrics']['wall_time_ns'] for i in ids
                            if blocks[i]['parameters']['backends'] == condition['backends']]
                expected = sum(serial) / sum(parallel)
                if metric == 'parallel_efficiency':
                    expected /= (int(condition['backends'].rsplit('-', 1)[1])
                                 if condition['backends'] != 'serial' else 1)
                if not close(expected, row['estimate']):
                    raise ValueError('P8 ratio arithmetic: ' + row['condition'])
                numeric_checks += 1
        for row in f6:
            if row['metric'] == 'control_over_sigma_ratio':
                baseline = [i for i in row['source_ids']
                            if blocks[i]['parameters']['section'] == 'P1']
                controls = [i for i in row['source_ids']
                            if blocks[i]['parameters']['section'] != 'P1']
                expected = (sum(records[i]['data']['metrics']['wall_time_ns'] for i in controls)
                            / sum(records[i]['data']['metrics']['wall_time_ns'] for i in baseline))
                if not close(expected, row['estimate']):
                    raise ValueError('F6 control ratio arithmetic: ' + row['condition'])
                numeric_checks += 1
        for row in f7:
            if row['metric'] == 'output_bytes':
                expected = (sum(records[i]['data']['metrics']['output_bytes']
                                for i in row['source_ids']) / len(row['source_ids']))
                if not close(expected, row['estimate']):
                    raise ValueError('F7 output arithmetic: ' + row['condition'])
                numeric_checks += 1
        check('performance_point_estimates_match_existing_raw', True,
              {'rows_recomputed': numeric_checks, 'bootstrap_or_new_inference_run': False})
        result['performance_rows'] = {'F5': f5, 'F6': f6, 'F7': f7}
        report_jobs = [a for a in ledger['attempts'] if a.get('output') == str(REPORT)]
        job = report_jobs[-1]
        report_hash = directory_hash(REPORT)
        check('report_directory_bound_by_completed_ledger_job', len(report_jobs) == 1
              and job['status'] == 'completed' and report_hash == job['output_sha256'])
        policy_hash = sha(canonical(policy))
        stored_policy = ledger['unlimited_execution_policy']
        report_policy = report['resource_provenance']['unlimited_execution_policy']
        controller = EDITORIAL / 'operations/paper_unlimited.py'
        check('unlimited_provenance_receipt_consistent',
              policy == stored_policy['receipt'] == report_policy['receipt']
              and policy_hash == stored_policy['sha256'] == report_policy['sha256']
              == job['effective_resource_policy_sha256']
              and policy['confirmatory_manifest_hash'] == manifest_hash
              and policy['source_commit'] == commit and policy['source_hash'] == source_hash
              and policy['original_started_wall_ns'] == ledger['started_wall_ns']
              and digest(controller) == policy['controller_sha256']
              and report['resource_provenance']['effective_limits']
              == ledger['effective_resource_policy']
              and report['resource_provenance']['original_plan_resource_pass_claimed'] is False)
        text = (FROZEN / 'experiments/performance.py').read_text()
        function = next(n for n in ast.parse(text).body
                        if isinstance(n, ast.FunctionDef) and n.name == 'run_block')
        fragment = ''.join(text.splitlines(keepends=True)[function.lineno - 1:function.end_lineno])
        check('performance_driver_source_reference',
              sha(fragment.encode()) == policy['performance_driver_source_sha256'])
        limits = ledger['effective_resource_policy']
        check('preserved_worker_and_disk_caps', limits['max_workers'] == 4
              and limits['retained_bytes'] == limits['scratch_bytes'] == 2 << 30
              and ledger['retained_bytes'] <= 2 << 30 and ledger['scratch_bytes'] <= 2 << 30)
        check('temporal_ceilings_removed_explicitly', limits['wall_ns'] is None
              and limits['total_cpu_ns'] is None
              and all(value is None for value in limits['phase_cpu_ns'].values()))
        phases = ledger['phase_cpu_ns']
        result['resources'] = {
            'ledger_sha256': digest(DATA / 'resource-ledger.json'),
            'report_directory_sha256': report_hash,
            'execution_policy_sha256': policy_hash,
            'controller_sha256': digest(controller),
            'original_started_wall_ns': ledger['started_wall_ns'],
            'last_wall_ns': ledger['last_wall_ns'],
            'elapsed_wall_hours': ledger['elapsed_wall_ns'] / 3.6e12,
            'all_charged_cpu_hours': sum(phases.values()) / 3.6e12,
            'current_confirmatory_children_cpu_hours':
                sum(a['charged_child_cpu_ns'] for a in attempts.values()) / 3.6e12,
            'cpu_hours_by_phase': {key: value / 3.6e12 for key, value in phases.items()},
            'retained_bytes_at_last_guard': ledger['retained_bytes'],
            'scratch_bytes_at_last_guard': ledger['scratch_bytes'],
            'retained_original_768_confirmatory_before_waiver': policy['retained_confirmatory_count'],
            'new_jobs_under_unlimited_policy':
                sum(a.get('effective_resource_policy_sha256') == policy_hash for a in attempts.values()),
            'report_worker_charged_cpu_seconds': job['charged_child_cpu_ns'] / 1e9,
            'original_plan_resource_pass_claimed': False,
        }
        custody = []
        for mirror in MIRRORS:
            directory = mirror / 'data/report'
            mirror_hash = directory_hash(directory)
            check('custody_report:' + str(mirror), {p.name for p in directory.iterdir()}
                  == {p.name for p in REPORT.iterdir()} and mirror_hash == report_hash
                  and all(digest(directory / name) == metadata['sha256']
                          for name, metadata in result['report_files'].items()))
            check('custody_report_log:' + str(mirror), digest(mirror / 'data/report.log')
                  == digest(DATA / 'report.log') == job['log_sha256'])
            for sample in samples:
                source = base / sample['battery'] / sample['block_id']
                target = mirror / 'data' / source.relative_to(DATA)
                receipt = load(source / 'receipt.json')
                if (digest(target / 'receipt.json') != sample['receipt_sha256']
                        or any(digest(target / name) != metadata['sha256']
                               for name, metadata in receipt['files'].items())):
                    raise ValueError('raw sample custody: ' + str(mirror) + sample['block_id'])
            custody.append({'mirror': str(mirror), 'st_dev': mirror.stat().st_dev,
                            'report_files_verified': len(result['report_files']),
                            'report_directory_sha256': mirror_hash,
                            'runner_report_sha256': digest(directory / 'runner-report.json'),
                            'report_log_sha256': digest(mirror / 'data/report.log'),
                            'sample_raw_blocks_verified': len(samples)})
        check('two_distinct_custody_devices', len({entry['st_dev'] for entry in custody}) == 2)
        result['custody'] = custody
        check('report_files_remain_unchanged', all(
            digest(REPORT / name) == metadata['sha256']
            for name, metadata in result['report_files'].items()))
        result['passed'] = True
    except Exception as error:
        result['passed'] = False
        result['error'] = {'type': type(error).__name__, 'message': str(error)}
    result['audit_cpu_ns'] = time.process_time_ns() - cpu_started
    result['audit_wall_ns'] = time.monotonic_ns() - started
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x') as stream:
        json.dump(result, stream, sort_keys=True, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='NEW local audit receipt')
    args = parser.parse_args()
    audited = audit(args.output)
    print(json.dumps({'passed': audited['passed'], 'receipt': str(args.output),
                      'sha256': digest(args.output)}))
