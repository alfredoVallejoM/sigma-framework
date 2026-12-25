"""Run frozen engineering cases through an isolated installed Python SDK."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

from conformance.driver import canonical, difference, expected_outputs, records, read_manifest, verified_file
from conformance.native import materialize_input, selected_cases, sha256

ROOT = Path(__file__).resolve().parents[1]
PRODUCER = ROOT / 'conformance/python/producer.py'
LIBRARY_SHA = '83a1b69c1156bc89bd4b9a9f0598ba06639b84ed2313cbf8da996b66ec79be82'


def run(python, destination, selected=()):
    destination.mkdir(parents=True, exist_ok=False)
    empty = destination / 'empty'; empty.mkdir()
    snapshot = destination / 'producer.py'; shutil.copyfile(PRODUCER, snapshot)
    sources = {name: sha256(ROOT / name) for name in ('conformance/python/producer.py',
        'tools/rust_python_conformance.py', 'conformance/native.py', 'conformance/driver.py')}
    fixture_path = ROOT / 'conformance/fixtures/cases.jsonl'
    manifest, cases = selected_cases(fixture_path, 'all', set(selected))
    _, routes = selected_cases(fixture_path, 'routes', set(selected))
    # Separate groups retain the deliberate overlap of102 byte-route recipes.
    groups = {'core': [x for x in cases if x['case_class'] != 'engineering-large-operational'],
              'routes': routes, 'large': [x for x in cases if x['case_class'] == 'engineering-large-operational']}
    stage = ROOT.parents[1] / '.sigma-runtime/rust/artifacts/python-packaging-20261225-9/stage'
    expected_modules = {name: value for name, value in json.loads((stage / '_python_sources.json').read_text()).items()
                        if name.startswith('sigma/') and name.endswith('.py')}
    command = [str(python), '-I', '-B', str(snapshot)]
    environment = {'PATH': '', 'LANG': 'C', 'TMPDIR': str(empty)}
    failure = None
    summary = collections.Counter()
    child = None
    with (destination / 'producer.stderr').open('xb') as errors, (destination / 'requests.jsonl').open('x') as requests, (destination / 'responses.jsonl').open('x') as responses, (destination / 'comparisons.jsonl').open('x') as comparisons:
        child = subprocess.Popen(command, cwd=empty, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=errors, encoding='utf-8', text=True, bufsize=1)
        def request(row):
            requests.write(canonical(row) + '\n'); requests.flush()
            child.stdin.write(canonical(row) + '\n'); child.stdin.flush()
            line = child.stdout.readline(16 * 1024 * 1024 + 1)
            responses.write(line); responses.flush()
            if not line or len(line) > 16 * 1024 * 1024: raise ValueError('missing or oversized SDK response')
            answer = json.loads(line)
            if answer.get('case_id') != row['case_id'] or answer.get('status') != 'ok':
                raise ValueError('SDK failed: ' + canonical(answer))
            return answer['outputs']
        def check_inventory(value):
            if value['modules'] != expected_modules or value['library']['sha256'] != LIBRARY_SHA or value['imported_study_modules']:
                raise ValueError('isolated SDK sources, native library or imports differ')
        try:
            before = request({'mode': 'identity', 'case_id': 'custody/before'})
            check_inventory(before)
            (destination / 'identity-before.json').write_text(canonical(before) + '\n')
            for group, group_cases in groups.items():
                count = 0
                for case in group_cases:
                    current = group + '/' + case['case_id']
                    message = materialize_input(case, fixture_path.parent, manifest, destination)
                    input_before = sha256(message)
                    mode = 'core' if group == 'core' or case['route'] == 'bytes' and group == 'routes' else 'large' if group == 'large' else 'route'
                    row = {'mode': mode, 'case_id': current, 'context_hex': case['input']['context_hex'],
                        'route': case['route'], 'message_file': str(message), 'message_size': case['input']['message']['size']}
                    actual = request(row)
                    expected = expected_outputs(fixture_path.parent, case, manifest)
                    path = difference(expected, actual)
                    check = {'group': group, 'case_id': case['case_id'], 'status': 'PASS' if path is None else 'FAIL',
                        'input': input_before, 'expected_file': case['expected_file'], 'actual_sha256': hashlib.sha256(canonical(actual).encode()).hexdigest()}
                    comparisons.write(canonical(check) + '\n'); comparisons.flush()
                    if path is not None:
                        failure = {'case_id': current, 'reason': 'different-result', 'path': path}
                        raise ValueError(canonical(failure))
                    if sha256(message) != input_before: raise ValueError('SDK changed its borrowed input file')
                    count += 1; summary[group] += 1
                    if count % 25 == 0 or group == 'large': print(f'{group} {count}/{len(group_cases)} {case["case_id"]}', flush=True)
                if count != len(group_cases): raise ValueError('incomplete functional group')
            after = request({'mode': 'identity', 'case_id': 'custody/after'})
            check_inventory(after)
            (destination / 'identity-after.json').write_text(canonical(after) + '\n')
            if before != after: raise ValueError('installed SDK custody changed during replay')
            child.stdin.close()
            extra = child.stdout.read()
            status = child.wait()
            if status or extra: raise ValueError('SDK producer exit or trailing output differs')
            if {name: sha256(ROOT / name) for name in sources} != sources: raise ValueError('validator sources changed during replay')
            if not selected and dict(summary) != {'core': 384, 'routes': 814, 'large': 12}: raise ValueError('required case matrix incomplete')
            receipt = {'schema': 'sigma-installed-python-common-functional-v1', 'status': 'PASS', 'cases': dict(summary),
                'python_command': command, 'cwd': str(empty), 'environment': environment, 'source_files': sources,
                'producer_snapshot': sha256(snapshot), 'installed_before': sha256(destination / 'identity-before.json'),
                'installed_after': sha256(destination / 'identity-after.json'), 'fixture_manifest': sha256(fixture_path.parent / 'manifest.json'),
                'responses': sha256(destination / 'responses.jsonl'), 'requests': sha256(destination / 'requests.jsonl'),
                'comparisons': sha256(destination / 'comparisons.jsonl'), 'compilers_invoked': False, 'scientific_campaigns_executed': False,
                'formal_acceptance': False, 'source_clean': False,
                'scope': 'Actual installed SDK: core full intermediate/frame inventory plus direct hash_bytes and verify; every814 public route;12 large routes compare sealed complete context/digest. No new expected result was generated. Large INIT stream byte comparison is not part of this receipt.'}
            (destination / 'receipt.json').write_text(json.dumps(receipt, sort_keys=True, indent=2) + '\n')
            return receipt
        except BaseException as error:
            failure = failure or {'reason': type(error).__name__, 'message': str(error)}
            (destination / 'first-failure.json').write_text(json.dumps(failure, sort_keys=True, indent=2) + '\n')
            raise
        finally:
            if child is not None and child.poll() is None:
                child.stdin.close(); child.terminate(); child.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--case-id', action='append', default=[])
    args = parser.parse_args()
    print(canonical(run(args.python.absolute(), args.run.resolve(), args.case_id)))
