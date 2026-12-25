"""Prepare/run separate consumer, checkpoint, cold-process and profile diagnostics."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from conformance.driver import expected_outputs, records as jsonl, verified_file
from conformance.generate import source_manifest
from conformance.native import materialize_input, selected_cases
from tools.rust_native_cost import (CostRun, append_record, canonical, execute, first_difference,
                                    generate_message, identity, load_json, records, write_new)

CLIENT = ROOT / 'benchmarks/native/python_diagnostics.py'
CHECKPOINT_OFFSETS = [16 << 20, 32 << 20, 48 << 20, 64 << 20]
IMPORT = """import json,pathlib,time
t=time.perf_counter_ns()
import sigma
elapsed=time.perf_counter_ns()-t
n=getattr(sigma,'_native',None)
print(json.dumps(dict(kind='import',client='D' if n else 'A',elapsed_ns=elapsed,module=str(pathlib.Path(sigma.__file__).resolve()),library=str(n.LIBRARY_PATH) if n else None)))
"""


def require_wire(expected, actual, label):
    if not isinstance(actual, str):
        raise ValueError('missing complete wire: ' + label)
    wire = bytes.fromhex(actual)
    if actual != wire.hex() or wire != expected:
        error = ValueError('diagnostic wire differs: ' + label)
        error.difference = first_difference(expected, wire)
        raise error


def validate_routes(rows, vectors):
    expected = [(vector, route) for vector in vectors for route in vector['routes']]
    if len(rows) != len(expected) + 1:
        raise ValueError('consumer diagnostic omitted/repeated results')
    for row, (vector, route) in zip(rows, expected):
        if (row.get('kind'), row.get('case_id'), row.get('route')) != ('route', vector['case_id'], route):
            raise ValueError('consumer diagnostic route order/identity differs')
        if type(row.get('elapsed_ns')) is not int or row['elapsed_ns'] <= 0:
            raise ValueError('invalid consumer diagnostic elapsed time')
        require_wire(bytes.fromhex(vector['wire_hex']), row.get('wire_hex'), vector['case_id'] + '/' + route)
    last = rows[-1]
    if (last.get('kind'), last.get('vectors'), last.get('routes')) != ('consumer-total', len(vectors), len(expected)):
        raise ValueError('consumer diagnostic total differs')
    if type(last.get('elapsed_ns')) is not int or last['elapsed_ns'] <= 0:
        raise ValueError('invalid consumer total elapsed time')


def validate_checkpoints(rows, reference, offsets, *, timed):
    expected_kinds = [('checkpoint', offset) for offset in offsets] + [('finalize', offsets[-1])]
    if len(rows) != len(expected_kinds) + int(timed):
        raise ValueError('checkpoint result count differs')
    for index, (kind, offset) in enumerate(expected_kinds):
        row = rows[index]
        if row.get('kind') != kind or type(row.get('offset')) is not int or row['offset'] != offset:
            raise ValueError('checkpoint identity/offset differs')
        if kind == 'checkpoint' and row.get('provisional') is not True:
            raise ValueError('checkpoint lost its provisional marker')
        if timed and (type(row.get('elapsed_ns')) is not int or row['elapsed_ns'] <= 0):
            raise ValueError('invalid checkpoint diagnostic elapsed time')
        require_wire(bytes.fromhex(reference[index]['wire_hex']), row.get('wire_hex'), kind + '/' + str(offset))
    if timed and (rows[-1].get('kind'), rows[-1].get('size'), rows[-1].get('checkpoints')) != (
            'checkpoint-total', offsets[-1], len(offsets)):
        raise ValueError('checkpoint continuing session total differs')
    if timed and (type(rows[-1].get('elapsed_ns')) is not int or rows[-1]['elapsed_ns'] <= 0):
        raise ValueError('invalid checkpoint total elapsed time')


def validate_prebuilt(rows, case):
    if len(rows) != 1 or (rows[0].get('kind'), rows[0].get('case_id')) != ('p7-prebuilt', case['case_id']):
        raise ValueError('prebuilt P7 diagnostic omitted or changed its case')
    row = rows[0]
    if type(row.get('elapsed_ns')) is not int or row['elapsed_ns'] <= 0 or row.get('verdict') is not True:
        raise ValueError('invalid prebuilt P7 elapsed time or verdict')
    require_wire(bytes.fromhex(case['wire_hex']), row.get('wire_hex'), case['case_id'])


def validate_engine(row, label, parent):
    package = Path(parent.manifest['original' if label == 'A' else 'native']['package_root']).resolve()
    if row.get('client') != label or not Path(row.get('module', '')).resolve().is_relative_to(package):
        raise ValueError('diagnostic imported a different engine/package')
    if (label == 'A' and row.get('library') is not None) or (label == 'D' and not row.get('library')):
        raise ValueError('diagnostic engine capability differs')


def command(parent, directory, name, arguments):
    parent.frozen()
    temporary = directory / 'tmp' / name; temporary.mkdir()
    stdout, stderr = (directory / 'streams' / (name + '.' + stream) for stream in ('stdout', 'stderr'))
    outcome = execute(arguments, directory / 'empty', temporary, stdout, stderr, parent.manifest['sampler_interval_ms'])
    parent.frozen()
    row = {'name': name, 'command': arguments, 'supervisor': outcome,
           'stdout': identity(stdout), 'stderr': identity(stderr)}
    append_record(directory / 'commands.jsonl', row)
    return row


def response(parent, directory, name, label, mode, request, extra=()):
    python = parent.manifest['config']['original_python' if label == 'A' else 'native_python']
    row = command(parent, directory, name, [python, '-I', '-B', str(CLIENT), mode, str(request), *map(str, extra)])
    if row['supervisor']['exit_code']:
        raise ValueError('diagnostic client failed; response streams preserved')
    values = list(jsonl(Path(row['stdout']['path'])))
    if not values or values[0].get('kind') != 'engine':
        raise ValueError('diagnostic omitted engine identity')
    validate_engine(values[0], label, parent)
    return values[1:], row


def prepare_prebuilt(parent, destination):
    """Use exactly six repetition-zero P7 cases, with original expectations only."""
    cases = []
    for suite in ('0321', '0323', '0324'):
        for size in (8192, 1 << 20):
            cells = [cell for cell in parent.plan['cells'] if cell['work'] == 'P7' and cell['suite'] == suite
                     and cell['size'] == size and cell['operation'] == 'verify_from_wire']
            if len(cells) != 1:
                raise ValueError('P7 historical case is absent or ambiguous in the frozen parent plan')
            blocks = [block for block in parent.plan['blocks'] if block['cell_id'] == cells[0]['cell_id']
                      and block['repetition'] == 0]
            if len(blocks) != 1:
                raise ValueError('P7 historical repetition-zero block is absent or ambiguous')
            block = blocks[0]
            metadata = parent.prepare_case('confirmation', block)
            paths = {}
            for name in ('context', 'message', 'evidence'):
                source = parent.directory / 'work' / (name + '.bin')
                before = identity(source)
                target = destination / 'corpus' / f'p7-{suite}-{size}-{name}.bin'
                shutil.copyfile(source, target)
                after = identity(target)
                if identity(source) != before or (after['bytes'], after['sha256']) != (before['bytes'], before['sha256']):
                    raise ValueError('P7 original input changed during copying')
                paths[name] = str(target)
            if (identity(paths['message'])['bytes'] != size or identity(paths['message'])['sha256'] != metadata['input_sha256']
                    or Path(paths['context']).read_bytes().hex() != metadata['context_hex']
                    or Path(paths['evidence']).read_bytes().hex() != metadata['wire_hex']):
                raise ValueError('P7 original inputs differ from their complete reference')
            request = destination / 'requests' / f'p7-{suite}-{size}.json'
            write_new(request, {'case_id': block['case_id'], **paths})
            cases.append({'suite': suite, 'size': size, 'case_id': block['case_id'], 'cell_id': block['cell_id'],
                'block_id': block['block_id'], 'request': str(request), 'wire_hex': metadata['wire_hex'],
                'input_sha256': metadata['input_sha256'], 'context_hex': metadata['context_hex']})
            # Copies are committed to the supplement before clearing parent scratch inputs.
            for name in paths:
                (parent.directory / 'work' / (name + '.bin')).unlink()
    return cases


def prepare_locked(parent, destination, perf=None):
    """Caller holds parent then supplement locks throughout all preparation."""
    parent.frozen()
    for name in ('empty', 'tmp', 'streams', 'corpus', 'requests'):
        (destination / name).mkdir()
    fixtures = ROOT / 'conformance/fixtures'
    fixture_manifest, cases = selected_cases(fixtures / 'cases.jsonl', 'routes', set())
    if source_manifest() != fixture_manifest['source_sha256']:
        raise ValueError('frozen consumer original source provenance differs')
    bases = [case for case in cases if case['route'] == 'bytes']
    if len(bases) != 102:
        raise ValueError('consumer diagnostic requires exactly 102 authenticated original vectors')
    vectors, custody = [], {fixtures / 'manifest.json', fixtures / 'cases.jsonl', CLIENT,
                           Path(__file__), ROOT / 'benchmarks/native/python_client.py'}
    for base in bases:
        prefix = base['case_id'].rsplit('/', 1)[0]
        selected = [case for case in cases if case['case_id'].rsplit('/', 1)[0] == prefix]
        outputs = expected_outputs(fixtures, base, fixture_manifest)
        wire = outputs['digest']['hex']
        for case in selected:
            if case['input'] != base['input'] or expected_outputs(fixtures, case, fixture_manifest)['digest']['hex'] != wire:
                raise ValueError('frozen route differs from its original byte vector')
            custody.add(verified_file(fixtures, case['expected_file'], fixture_manifest))
        message = materialize_input(base, fixtures, fixture_manifest, destination / 'corpus')
        if 'file' in base['input']['message']:
            custody.add(verified_file(fixtures, base['input']['message']['file'], fixture_manifest))
        context = destination / 'corpus' / (base['input']['message']['sha256'] + '-' + str(base['input']['suite_id']) + '.context')
        # Equal message bytes may occur with different contexts, so retain a case-specific name.
        context = context.with_name(prefix.replace('/', '_') + '.context')
        context.write_bytes(bytes.fromhex(base['input']['context_hex']))
        vectors.append({'case_id': prefix, 'suite': f"{base['input']['suite_id']:04x}",
            'context': str(context), 'message': str(message), 'routes': [case['route'] for case in selected],
            'wire_hex': wire, 'original_case_id': base['case_id']})
    consumer = destination / 'requests/consumer.json'
    write_new(consumer, {'vectors': [{key: value for key, value in vector.items() if key != 'wire_hex'} for vector in vectors]})
    prebuilt = prepare_prebuilt(parent, destination)
    sessions = []
    for suite in ('0321', '0323', '0324'):
        vector = next(vector for vector in vectors if vector['suite'] == suite)
        message = destination / 'corpus' / ('checkpoint-' + suite + '.bin')
        sha = generate_message(message, 'sigma-rust-engineering-checkpoint-v1', suite, CHECKPOINT_OFFSETS[-1])
        request = destination / 'requests' / ('checkpoint-' + suite + '.json')
        write_new(request, {'context': vector['context'], 'message': str(message), 'offsets': CHECKPOINT_OFFSETS})
        reference, _ = response(parent, destination, 'reference-checkpoints-' + suite, 'A', 'reference-checkpoints', request)
        validate_checkpoints(reference, reference, CHECKPOINT_OFFSETS, timed=False)
        if identity(message)['sha256'] != sha:
            raise ValueError('original checkpoint reference changed its prepared input')
        sessions.append({'suite': suite, 'request': str(request), 'input_sha256': sha, 'size': CHECKPOINT_OFFSETS[-1],
                         'offsets': CHECKPOINT_OFFSETS, 'expected': reference})
    profile_request = destination / 'requests/profile.json'
    # One small frozen vector, not a workload calibrated or selected by measured cost.
    profile_vector = next(vector for vector in vectors if Path(vector['message']).stat().st_size == 128)
    write_new(profile_request, {'context': profile_vector['context'], 'message': profile_vector['message']})
    perf_identity = None if perf is None else identity(perf)
    if perf_identity is not None:
        custody.add(Path(perf_identity['path']))
    custody.update(path for folder in ('corpus', 'requests') for path in (destination / folder).rglob('*') if path.is_file())
    custody.update(Path(value[key]['path']) for value in records(destination / 'commands.jsonl') for key in ('stdout', 'stderr'))
    manifest = {'schema': 'sigma-native-cost-diagnostics-v1', 'parent_run': str(parent.directory),
        'parent_manifest_sha256': parent.manifest_sha256, 'vectors': vectors, 'consumer_request': str(consumer),
        'p7_prebuilt': prebuilt, 'p7_prebuilt_cases_per_client': 6,
        'sessions': sessions, 'profile_request': str(profile_request), 'profile_wire_hex': profile_vector['wire_hex'],
        'artifacts': [identity(path) for path in sorted(custody)], 'perf': perf_identity,
        'perf_event_paranoid': Path('/proc/sys/kernel/perf_event_paranoid').read_text().strip() if Path('/proc/sys/kernel/perf_event_paranoid').exists() else None,
        'cold_repetitions': 5, 'clients': ['A', 'D'], 'vectors_per_client': 102, 'routes_per_client': len(cases),
        'checkpoint_bytes': 64 << 20, 'checkpoint_count': 4, 'separate_from_primary_and_observation_matrix': True,
        'measured_clients_executed': False,
        'method': 'Complete public route wires checked after client timing; no study modules imported or executed; original references prepared first.'}
    parent.frozen(); write_new(destination / 'manifest.json', manifest)
    return identity(destination / 'manifest.json')['sha256']


@contextmanager
def exclusive(path):
    with Path(path).open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def prepare(parent, destination, perf=None):
    """Lock parent before creating/preparing the independently locked supplement."""
    with exclusive(parent.directory / '.lock'):
        destination = Path(destination).absolute()
        if destination.exists() or destination.resolve().is_relative_to(ROOT):
            raise ValueError('use a fresh diagnostic directory outside the checkout')
        destination.mkdir(parents=True)
        with exclusive(destination / '.lock'):
            return prepare_locked(parent, destination, perf)


def run_locked(directory, manifest_sha256, parent):
    directory = Path(directory).absolute()
    if identity(directory / 'manifest.json')['sha256'] != manifest_sha256:
        raise ValueError('diagnostic manifest differs from its external anchor')
    manifest = load_json(directory / 'manifest.json', 8 << 20)
    if (directory / 'results.jsonl').exists() or (directory / 'first-diagnostic.json').exists():
        raise ValueError('diagnostic acquisition cannot be selectively repeated; preserve this run')
    def frozen():
        parent.frozen()
        if identity(directory / 'manifest.json')['sha256'] != manifest_sha256 or any(
                identity(value['path']) != value for value in manifest['artifacts']):
            raise ValueError('frozen diagnostic input/artifact changed')
    current = 'provenance'
    try:
        frozen()
        for label in ('A', 'D'):
            current = label + '-consumer'
            rows, transport = response(parent, directory, current, label, 'consumer', manifest['consumer_request'])
            validate_routes(rows, manifest['vectors']); frozen()
            append_record(directory / 'results.jsonl', {'name': current, 'status': 'PASS', 'values': rows, 'transport': transport})
            for case in manifest['p7_prebuilt']:
                current = label + '-p7-prebuilt-' + case['suite'] + '-' + str(case['size'])
                rows, transport = response(parent, directory, current, label, 'p7-prebuilt', case['request'])
                validate_prebuilt(rows, case); frozen()
                append_record(directory / 'results.jsonl', {'name': current, 'status': 'PASS', 'values': rows,
                    'case_id': case['case_id'], 'transport': transport,
                    'method': 'One descriptive verify with prebuilt Context/Digest; parsing, original reference and wire comparison outside timer; no interval or primary-ratio claim.'})
            for session in manifest['sessions']:
                current = label + '-checkpoints-' + session['suite']
                rows, transport = response(parent, directory, current, label, 'checkpoints', session['request'])
                validate_checkpoints(rows, session['expected'], session['offsets'], timed=True); frozen()
                append_record(directory / 'results.jsonl', {'name': current, 'status': 'PASS', 'values': rows, 'transport': transport})
            python = parent.manifest['config']['original_python' if label == 'A' else 'native_python']
            for repeat in range(manifest['cold_repetitions']):
                for kind, args in (('import', ['-c', IMPORT]), ('cli-help', ['-m', 'sigma.cli', '--help'])):
                    current = label + '-' + kind + '-' + str(repeat)
                    transport = command(parent, directory, current, [python, '-I', '-B', *args])
                    if transport['supervisor']['exit_code']:
                        raise ValueError('cold process failed')
                    if kind == 'import':
                        value = load_json(transport['stdout']['path']); validate_engine(value, label, parent)
                        if type(value.get('elapsed_ns')) is not int or value['elapsed_ns'] <= 0:
                            raise ValueError('cold import omitted its actual elapsed time')
                    elif b'usage:' not in Path(transport['stdout']['path']).read_bytes().lower():
                        raise ValueError('cold CLI help did not run')
                    frozen()
                    append_record(directory / 'results.jsonl', {'name': current, 'status': 'PASS', 'transport': transport,
                        'method': 'Fresh process, no warmups; filesystem caches are not flushed. End-to-end supervisor time includes process startup.'})
            current = label + '-python-profile'
            profile = directory / (current + '.pstats')
            rows, transport = response(parent, directory, current, label, 'python-profile', manifest['profile_request'], (profile,))
            if len(rows) != 1 or rows[0].get('kind') != 'functional':
                raise ValueError('functional profile omitted output')
            require_wire(bytes.fromhex(manifest['profile_wire_hex']), rows[0].get('wire_hex'), current)
            frozen()
            append_record(directory / 'results.jsonl', {'name': current, 'status': 'PASS', 'transport': transport,
                'profile': identity(profile), 'method': 'cProfile: Python boundary only; no Rust engine instruction/function profile claimed.'})
        current = 'D-native-profile'
        available = False
        if manifest['perf'] is not None:
            python = parent.manifest['config']['native_python']; data = directory / 'native-perf.data'
            probe_data = directory / 'native-perf-probe.data'
            probe = command(parent, directory, 'native-profile-capability', [manifest['perf']['path'], 'record', '-q', '-e', 'cycles',
                '--call-graph', 'dwarf', '-o', str(probe_data), '--', python, '-I', '-B', '-c', 'pass'])
            available = probe['supervisor']['exit_code'] == 0
            transport = None
            if available:
                transport = command(parent, directory, current, [manifest['perf']['path'], 'record', '-q', '-e', 'cycles',
                    '--call-graph', 'dwarf', '-o', str(data), '--', python, '-I', '-B', str(CLIENT), 'functional', manifest['profile_request']])
                if transport['supervisor']['exit_code']:
                    raise ValueError('native functional profile failed after successful host capability probe')
                values = list(jsonl(Path(transport['stdout']['path'])))
                validate_engine(values[0], 'D', parent)
                if len(values) != 2 or values[1].get('kind') != 'functional':
                    raise ValueError('perf functional client omitted output')
                require_wire(bytes.fromhex(manifest['profile_wire_hex']), values[1].get('wire_hex'), current)
            append_record(directory / 'results.jsonl', {'name': current, 'status': 'PASS' if available else 'UNAVAILABLE',
                'capability_probe': probe, 'probe_profile': identity(probe_data) if probe_data.exists() else None,
                'transport': transport, 'profile': identity(data) if data.exists() else None,
                'method': 'perf record cycles with DWARF call graph; process-wide Python/native samples, separate diagnostic, no global settings changed.'})
        else:
            append_record(directory / 'results.jsonl', {'name': current, 'status': 'UNAVAILABLE',
                'reason': 'No explicit frozen perf executable supplied; cProfile boundary evidence remains available.'})
        frozen()
        receipt = {'schema': 'sigma-native-cost-diagnostics-receipt-v1', 'status': 'PASS',
            'manifest_sha256': manifest_sha256, 'parent_manifest_sha256': parent.manifest_sha256,
            'results': identity(directory / 'results.jsonl'), 'commands': identity(directory / 'commands.jsonl'),
            'native_profile_available': available, 'separate_from_primary_and_observation_matrix': True}
        write_new(directory / 'receipt.json', receipt)
        return receipt
    except Exception as error:
        value = {'name': current, 'status': 'FAIL', 'reason': str(error), 'difference': getattr(error, 'difference', None),
                 'streams': [row for row in records(directory / 'commands.jsonl') if row['name'] == current]}
        write_new(directory / 'first-diagnostic.json', value)
        append_record(directory / 'results.jsonl', value)
        raise


def run(directory, manifest_sha256):
    directory = Path(directory).absolute()
    if identity(directory / 'manifest.json')['sha256'] != manifest_sha256:
        raise ValueError('diagnostic manifest differs from its external anchor')
    manifest = load_json(directory / 'manifest.json', 8 << 20)
    parent = CostRun(manifest['parent_run'], manifest['parent_manifest_sha256'])
    with exclusive(parent.directory / '.lock'):
        with exclusive(directory / '.lock'):
            return run_locked(directory, manifest_sha256, parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='mode', required=True)
    before = sub.add_parser('prepare')
    before.add_argument('--parent-run', type=Path, required=True); before.add_argument('--parent-manifest-sha256', required=True)
    before.add_argument('--output', type=Path, required=True); before.add_argument('--perf', type=Path)
    acquisition = sub.add_parser('run')
    acquisition.add_argument('--directory', type=Path, required=True); acquisition.add_argument('--manifest-sha256', required=True)
    args = parser.parse_args(argv)
    if args.mode == 'prepare':
        value = {'manifest_sha256': prepare(CostRun(args.parent_run, args.parent_manifest_sha256), args.output, args.perf),
                 'measured_clients_executed': False}
    else:
        value = run(args.directory, args.manifest_sha256)
    print(canonical(value))


if __name__ == '__main__':
    main()
