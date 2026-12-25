"""Frozen, resumable software-cost supervisor. Init/check never acquire measurements."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import threading
from time import monotonic_ns

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.rust_performance_plan import CLIENTS, expand
from tools.rust_python_signatures import authenticate_reference, capture, interpreter_identity

MAX_RESPONSE = 1 << 20
TARGET_NS = 100_000_000
HASH_OPERATIONS = {'hash_bytes', 'hash_reader', 'incremental', 'hash_file_snapshot', 'observe_hash_bytes'}
MISSING_METRICS = ('allocations', 'copies', 'source_bytes', 'internal_bytes', 'source_replays', 'spool_bytes')
RSS_METHOD = 'Linux getrusage ru_maxrss KiB; process-lifetime peaks, including warmups'


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def load_json(path, limit=MAX_RESPONSE):
    path = Path(path)
    if path.stat().st_size > limit:
        raise ValueError('JSON transport exceeded its size bound')
    return json.loads(path.read_bytes(), object_pairs_hook=unique_object,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON value')))


def identity(path):
    path = Path(path).absolute()
    resolved = path.resolve(strict=True)
    if not resolved.is_file():
        raise ValueError(f'artifact is not a regular file: {path}')
    digest, size = hashlib.sha256(), 0
    with resolved.open('rb') as source:
        for chunk in iter(lambda: source.read(1 << 20), b''):
            digest.update(chunk); size += len(chunk)
    return {'path': str(path), 'resolved': str(resolved), 'bytes': size,
            'sha256': digest.hexdigest(), 'mode': resolved.stat().st_mode & 0o777}


def write_new(path, value):
    with Path(path).open('x', encoding='utf-8') as output:
        output.write(canonical(value) + '\n'); output.flush(); os.fsync(output.fileno())


def replace_json(path, value):
    temporary = Path(str(path) + '.new')
    with temporary.open('w', encoding='utf-8') as output:
        output.write(canonical(value) + '\n'); output.flush(); os.fsync(output.fileno())
    temporary.replace(path)


def records(path):
    if not Path(path).exists():
        return []
    rows, previous = [], None
    with Path(path).open('rb') as source:
        for line in source:
            if not line.endswith(b'\n'):
                raise ValueError('incomplete journal record; never silently repair acquisition')
            row = json.loads(line, object_pairs_hook=unique_object)
            if row.get('previous_sha256') != previous:
                raise ValueError('journal custody chain differs')
            previous = hashlib.sha256(line).hexdigest(); rows.append(row)
    return rows


def append_record(path, value):
    previous = None
    if Path(path).exists() and Path(path).stat().st_size:
        with Path(path).open('rb') as source:
            source.seek(0, os.SEEK_END); end = source.tell(); width = min(end, 8192)
            while True:
                source.seek(end - width); tail = source.read(width)
                if not tail.endswith(b'\n'):
                    raise ValueError('incomplete journal record')
                start = tail[:-1].rfind(b'\n')
                if start >= 0 or width == end:
                    previous = hashlib.sha256(tail[start + 1:]).hexdigest(); break
                width = min(end, width * 2)
    row = {**value, 'previous_sha256': previous}
    with Path(path).open('ab') as output:
        output.write((canonical(row) + '\n').encode()); output.flush(); os.fsync(output.fileno())
    return row


def git_state(root):
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    dirty = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=root, text=True)
    return {'commit': commit, 'dirty': dirty}


def package_inventory(package):
    root = Path(package)
    files = [path for path in root.rglob('*.py') if '__pycache__' not in path.parts]
    if (root / '_lib').exists():
        files += [path for path in (root / '_lib').iterdir() if path.is_file()]
    if any(path.is_symlink() for path in files):
        raise ValueError('installed package inventory contains a symlink')
    return sorted(str(path.absolute()) for path in files)


def host_information(path):
    def read(name):
        try:
            return Path(name).read_text().strip()
        except OSError:
            return None
    model = next((line.split(':', 1)[1].strip() for line in (read('/proc/cpuinfo') or '').splitlines()
                  if line.startswith('model name')), None)
    temperatures = {str(file): read(file) for file in Path('/sys/class/thermal').glob('thermal_zone*/temp')}
    mounts = []
    for line in (read('/proc/self/mountinfo') or '').splitlines():
        fields = line.split(); marker = fields.index('-')
        point = fields[4].replace('\\040', ' ')
        if Path(path).is_relative_to(point):
            mounts.append((len(point), point, fields[marker + 1]))
    mount = max(mounts) if mounts else None
    cgroup = read('/proc/self/cgroup')
    current = next((line[3:] for line in (cgroup or '').splitlines() if line.startswith('0::')), None)
    limits = []
    if current is not None:
        directory = Path('/sys/fs/cgroup') / current.lstrip('/')
        while directory.is_relative_to('/sys/fs/cgroup'):
            limits.append({'path': str(directory), **{name: read(directory / name)
                for name in ('cpu.max', 'memory.max', 'cpuset.cpus.effective')}})
            directory = directory.parent
    return {'uname': list(platform.uname()), 'cpu_model': model,
            'affinity': sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None,
            'temperatures': temperatures or None, 'filesystem': None if mount is None else {'mount': mount[1], 'type': mount[2]},
            'cgroup': cgroup, 'cgroup_v2_ancestor_limits': limits or None,
            'cpu_max': read('/sys/fs/cgroup/cpu.max'),
            'memory_max': read('/sys/fs/cgroup/memory.max'),
            'cache_policy': 'Two client warmups; no cold-cache claim. Shared preparation and custody checks are outside client timing.'}


REFERENCE = r'''
import hashlib,json,pathlib,sys
import sigma
from sigma.spec.ids import Suite
r=json.loads(sys.argv[1]); key=(r['domain']+'/'+r['case_id']).encode()
c=sigma.Context.for_suite(Suite(int(r['suite'],16)),salt=hashlib.sha256(b'salt/'+key).digest(),
    challenge=hashlib.sha256(b'challenge/'+key).digest(),application_context=b'sigma-rust-engineering-cost-v1')
d=sigma.hash_file(r['message'],c,snapshot=True,use_mmap=False)
wire=d.to_bytes(); context=c.to_bytes(); p=d.header.parameters
print(json.dumps({'context_hex':context.hex(),'wire_hex':wire.hex(),'suite':r['suite'],
    't':p.target_round,'k':p.state_count,'r':p.target_round+p.state_count-1,
    'window_bytes':sum(len(v) for v in d.window.states),'wire_bytes':len(wire),
    'module':str(pathlib.Path(sigma.__file__).resolve()),'prefix':sys.prefix},sort_keys=True))
'''


def initialize(config, destination):
    """Freeze provenance only. No input generation, pilot or final client runs."""
    if sys.platform != 'linux':
        raise ValueError('only Linux has an accredited supervisor here')
    destination = Path(destination).absolute()
    if destination.exists() or destination.resolve().is_relative_to(ROOT):
        raise ValueError('use a fresh run directory outside the source checkout')
    if set(config['commands']) != set(CLIENTS) or config.get('profile') != 'release':
        raise ValueError('four explicit release-profile client commands are required')
    original, native = Path(config['original_python']).absolute(), Path(config['native_python']).absolute()
    for label, python in (('A', original), ('D', native)):
        command = config['commands'][label]
        if not command or Path(command[0]).absolute() != python or '-I' not in command:
            raise ValueError('Python client commands must use their exact isolated interpreter with -I')
    baseline = json.loads((ROOT / 'docs/rust-implementation/evidence/freeze.json').read_bytes())['installed']
    source, errors = capture(original, sorted(baseline['modules']))
    if errors or authenticate_reference(baseline, source):
        raise ValueError('original isolated package is not the frozen 38-module baseline')
    candidate, errors = capture(native, sorted(baseline['modules']))
    if errors or not Path(candidate['package_root']).is_relative_to(candidate['prefix']):
        raise ValueError('native package must import from its isolated installation')
    original_id, native_id = interpreter_identity(original), interpreter_identity(native)
    if any(original_id[key] != native_id[key] for key in ('implementation', 'version', 'cache_tag')):
        raise ValueError('A and D must use the same Python interpreter version')
    if original_id['implementation'] != 'cpython' or original_id['version'][:2] != [3, 13]:
        raise ValueError('the frozen comparison requires CPython 3.13 for A and D')
    git = git_state(ROOT)
    if git['dirty']:
        raise ValueError('commit the exact reviewed sources before freezing a cost run')
    packages = {source['package_root']: package_inventory(source['package_root']),
                candidate['package_root']: package_inventory(candidate['package_root'])}
    paths = {Path(value).absolute() for value in config.get('artifacts', [])}
    for command in config['commands'].values():
        if not command or not Path(command[0]).is_absolute():
            raise ValueError('client commands require an absolute executable')
        for argument in command:
            if argument.startswith('/'):
                if not Path(argument).is_file():
                    raise ValueError('absolute command arguments must be immutable files')
                paths.add(Path(argument).absolute())
            elif not argument.startswith('-'):
                raise ValueError('use absolute script paths, without shell or module-name lookup')
    for label in ('B', 'C'):
        folder = Path(config['commands'][label][0]).parent
        paths.add(folder / 'sigma-worker')
        if label == 'C':
            paths.add(folder / 'libsigma.so')
    for inventory in packages.values():
        paths.update(map(Path, inventory))
    paths.update(ROOT / name for name in ('tools/rust_native_cost.py', 'tools/rust_performance_plan.py',
        'benchmarks/native/protocol.md', 'benchmarks/native/python_client.py', 'benchmarks/native/rust_client.rs',
        'benchmarks/native/c_client.c', 'docs/rust/PERFORMANCE.md', 'Cargo.lock', 'rust-toolchain.toml'))
    plan = expand()
    artifacts = [identity(path) for path in sorted(paths)]
    by_path = {row['path']: row for row in artifacts}
    for snapshot in (source, candidate):
        for module in snapshot['modules'].values():
            path = str(Path(snapshot['package_root']) / module['file'])
            if by_path[path]['sha256'] != module['sha256']:
                raise ValueError('module changed between runtime authentication and artifact freezing')
    manifest = {'schema': 'sigma-native-cost-run-v1', 'created_utc': datetime.now(timezone.utc).isoformat(),
        'run_id': destination.name, 'root': str(ROOT), 'git': git, 'config': config, 'matrix': plan,
        'original': source, 'native': candidate, 'original_interpreter': original_id, 'native_interpreter': native_id,
        'packages': packages, 'artifacts': artifacts,
        'reference_program_sha256': hashlib.sha256(REFERENCE.encode()).hexdigest(),
        'host': host_information(destination), 'sampler_interval_ms': config.get('sampler_interval_ms', 20),
        'pilot_measurements': len(plan['cells']) * 4, 'confirmation_measurements': len(plan['blocks']) * 4,
        'observation_measurements': sum(block['cell_id'].startswith('P1/') for block in plan['blocks']) * 4,
        'cpu_or_wall_time_limits': None, 'executed': False, 'scientific_acquisition_performed': False}
    if type(manifest['sampler_interval_ms']) is not int or not 1 <= manifest['sampler_interval_ms'] <= 1000:
        raise ValueError('sampler interval must be 1..1000 ms, frozen before the pilot')
    destination.mkdir(parents=True)
    write_new(destination / 'manifest.json', manifest)
    return identity(destination / 'manifest.json')['sha256']


def generate_message(path, domain, case_id, size):
    """Fixed one-MiB counter blocks, independent of IO chunking or work family."""
    seed = (domain + '/' + case_id).encode()
    digest = hashlib.sha256()
    with Path(path).open('wb') as output:
        counter, remaining = 0, size
        while remaining:
            block = hashlib.shake_256(seed + counter.to_bytes(8, 'big')).digest(min(1 << 20, remaining))
            output.write(block); digest.update(block); remaining -= len(block); counter += 1
        output.flush(); os.fsync(output.fileno())
    return digest.hexdigest()


def calibrated_lot(elapsed_ns, fixed_lot=None):
    return fixed_lot or min(8192, max(1, (TARGET_NS + max(1, elapsed_ns) - 1) // max(1, elapsed_ns)))


def first_difference(expected, actual):
    offset = next((i for i, (left, right) in enumerate(zip(expected, actual)) if left != right), min(len(expected), len(actual)))
    return {'offset': offset, 'expected_length': len(expected), 'actual_length': len(actual),
            'expected_hex': expected[offset:offset + 32].hex(), 'actual_hex': actual[offset:offset + 32].hex()}


def validate_response(value, client, cell, lot, expected_wire, operation):
    wanted = {'client': client, 'operation': operation, 'backend_requested': cell['backend'],
              'backend_used': cell['backend'], 'lot': lot, 'verdict': True}
    for field, expected in wanted.items():
        if value.get(field) != expected or type(value.get(field)) is not type(expected):
            raise ValueError('response identity/verdict differs: ' + field)
    for field in ('elapsed_ns', 'own_cpu_ns', 'child_cpu_ns', 'rss_bytes', 'child_rss_bytes'):
        if type(value.get(field)) is not int or value[field] < 0:
            raise ValueError('invalid resource metric: ' + field)
    if value['elapsed_ns'] == 0:
        raise ValueError('elapsed_ns must be positive')
    if value.get('rss_method') != RSS_METHOD:
        raise ValueError('unknown lifetime RSS method')
    for field in (*MISSING_METRICS, 'aggregate_rss_bytes', 'aggregate_temporary_bytes'):
        if field not in value or value[field] is not None:
            raise ValueError('unmeasured client resource must be null: ' + field)
    for field in ('counts', 'physical_counts'):
        observed = value.get(field)
        if field not in value or (operation != 'observe_hash_bytes' and observed is not None):
            raise ValueError('ordinary operation activated observations or omitted capability field')
        if observed is not None:
            if not isinstance(observed, list):
                raise ValueError('counter rows must be a list or null')
            keys = []
            for row in observed:
                if not isinstance(row, dict) or set(row) != {'algorithm', 'domain', 'calls', 'input_bytes', 'output_bytes'} or any(
                        type(row[key]) is not int or not 0 <= row[key] <= (1 << 64) - 1 for key in row):
                    raise ValueError('invalid counter row')
                if row['algorithm'] > 65535 or row['domain'] > 65535:
                    raise ValueError('counter IDs exceed their u16 representation')
                if row['calls'] == 0:
                    raise ValueError('counter row must contain provider calls')
                keys.append((row['algorithm'], row['domain']))
            if keys != sorted(set(keys)):
                raise ValueError('counter rows are not canonical')
    if operation == 'observe_hash_bytes':
        if not value['counts'] or (client in ('B', 'D') and not value['physical_counts']):
            raise ValueError('observation client omitted its declared counter capability')
        if client in ('A', 'C') and value['physical_counts'] is not None:
            raise ValueError('client claimed an unavailable physical counter capability')
    if 'wire_hex' not in value:
        raise ValueError('response omitted wire capability field')
    wire = value.get('wire_hex')
    if operation in HASH_OPERATIONS:
        if not isinstance(wire, str):
            raise ValueError('hash operation omitted its complete wire')
        actual = bytes.fromhex(wire)
        if wire != actual.hex():
            raise ValueError('wire hex is not canonical lowercase')
        if actual != expected_wire:
            error = ValueError('canonical wire differs from the original')
            error.difference = first_difference(expected_wire, actual)
            raise error
    elif wire is not None:
        raise ValueError('wire verification must return a verdict without a wire')
    if cell['backend'].startswith('processes') and value['child_cpu_ns'] <= 0:
        raise ValueError('process backend did not report waited-child CPU')


def process_tree_rss(root_pid):
    pending, visited, rss = [root_pid], set(), 0
    while pending:
        pid = pending.pop()
        if pid in visited:
            continue
        visited.add(pid)
        try:
            status = Path(f'/proc/{pid}/status').read_text()
            rss += next((int(line.split()[1]) * 1024 for line in status.splitlines() if line.startswith('VmRSS:')), 0)
            for task in Path(f'/proc/{pid}/task').iterdir():
                pending.extend(map(int, (task / 'children').read_text().split()))
        except (OSError, ValueError):
            continue
    return rss if rss else None


def temporary_bytes(path):
    total = 0
    try:
        for root, _, names in os.walk(path, followlinks=False):
            for name in names:
                file = Path(root) / name
                if not file.is_symlink() and file.is_file():
                    total += file.stat().st_size
        return total
    except OSError:
        return None


def execute(argv, cwd, temporary, stdout, stderr, interval_ms):
    """No subprocess timeout; sample only observed process descendants/private temp."""
    stop = threading.Event()
    samples = {'count': 0, 'rss': None, 'temporary': None}
    started = monotonic_ns()
    with Path(stdout).open('xb') as outgoing, Path(stderr).open('xb') as errors:
        process = subprocess.Popen(argv, cwd=cwd,
            env={'PATH': '', 'LANG': 'C', 'TMPDIR': str(temporary), 'TMP': str(temporary), 'TEMP': str(temporary)},
            stdout=outgoing, stderr=errors)
        def sample():
            while not stop.is_set():
                rss, temporary_size = process_tree_rss(process.pid), temporary_bytes(temporary)
                samples['count'] += 1
                if rss is not None:
                    samples['rss'] = max(rss, samples['rss'] or 0)
                if temporary_size is not None:
                    samples['temporary'] = max(temporary_size, samples['temporary'] or 0)
                stop.wait(interval_ms / 1000)
        monitor = threading.Thread(target=sample, daemon=True); monitor.start()
        try:
            code = process.wait()
        finally:
            stop.set(); monitor.join()
        os.fsync(outgoing.fileno()); os.fsync(errors.fileno())
    return {'exit_code': code, 'supervisor_elapsed_ns': monotonic_ns() - started,
            'sampled_aggregate_rss_bytes': samples['rss'],
            'sampled_temporary_logical_bytes': samples['temporary'],
            'samples': samples['count'], 'sample_interval_ms': interval_ms,
            'sampling_method': 'Linux /proc descendant VmRSS sum (shared pages counted per process) and private TMPDIR logical file sizes; sampled lower bound on peaks, setup/warmups included'}


class CostRun:
    def __init__(self, directory, manifest_sha256):
        self.directory = Path(directory).absolute()
        self.manifest_sha256 = manifest_sha256
        if identity(self.directory / 'manifest.json')['sha256'] != manifest_sha256:
            raise ValueError('run manifest differs from the explicitly approved hash')
        self.manifest = load_json(self.directory / 'manifest.json', 32 << 20)
        self.plan = self.manifest['matrix']
        self.cells = {cell['cell_id']: cell for cell in self.plan['cells']}
        self.stop_requested = False
        for folder in ('empty', 'work', 'tmp', 'responses', 'cases'):
            (self.directory / folder).mkdir(exist_ok=True)

    def frozen(self):
        if identity(self.directory / 'manifest.json')['sha256'] != self.manifest_sha256:
            raise ValueError('run manifest mutated')
        if git_state(self.manifest['root']) != self.manifest['git']:
            raise ValueError('reviewed source commit or clean state changed')
        for expected in self.manifest['artifacts']:
            if identity(expected['path']) != expected:
                raise ValueError('artifact mutated: ' + expected['path'])
        for package, expected in self.manifest['packages'].items():
            if package_inventory(package) != expected:
                raise ValueError('installed package inventory mutated')

    def schedule(self, phase):
        if phase == 'pilot':
            blocks = []
            for cell in self.plan['cells']:
                original = next(row for row in self.plan['blocks'] if row['cell_id'] == cell['cell_id'])
                blocks.append({**original, 'block_id': 'pilot/' + cell['cell_id'],
                               'case_id': original['case_id']})
        elif phase == 'confirmation':
            blocks = self.plan['blocks']
        elif phase == 'observe':
            blocks = [row for row in self.plan['blocks'] if self.cells[row['cell_id']]['work'] == 'P1']
        else:
            raise ValueError('unknown phase')
        return [(block, client, position) for block in blocks for position, client in enumerate(block['clients'])]

    def journal(self, phase):
        rows = records(self.directory / (phase + '.jsonl'))
        schedule = self.schedule(phase)
        if len(rows) > len(schedule):
            raise ValueError('journal contains extra measurements')
        for index, row in enumerate(rows):
            block, client, position = schedule[index]
            if (row['index'], row['block_id'], row['client'], row['order']) != (
                    index, block['block_id'], client, position) or row['status'] != 'PASS':
                raise ValueError('journal is not the successful fixed schedule prefix')
            if row['artifact_id'] != self.manifest_sha256 or row['phase'] != phase:
                raise ValueError('journal belongs to a different phase/artifact')
            cell = self.cells[block['cell_id']]
            for field, expected in (('cell_id', block['cell_id']), ('case_id', block['case_id']),
                    ('suite', cell['suite']), ('size', cell['size']), ('backend_requested', cell['backend']),
                    ('operation', 'observe_hash_bytes' if phase == 'observe' else cell['operation'])):
                if row.get(field) != expected:
                    raise ValueError('journal differs from its fixed schedule: ' + field)
            for stream in ('stdout', 'stderr'):
                expected = row[stream]
                if identity(expected['path']) != expected:
                    raise ValueError('preserved response stream mutated')
            measurement = load_json(row['stdout']['path'])
            if row['measurement'] != measurement:
                raise ValueError('journal measurement differs from its preserved stdout')
            elapsed, lot = measurement['elapsed_ns'], measurement['lot']
            if (type(elapsed) is not int or elapsed <= 0 or type(lot) is not int
                    or not 1 <= lot <= 8192 or row['lot'] != lot
                    or row.get('ns_per_op') != elapsed / lot):
                raise ValueError('journal timing differs from its preserved measurement')
        return rows

    def original(self, request, stdout, stderr, temporary):
        argv = [self.manifest['config']['original_python'], '-I', '-B', '-c', REFERENCE, canonical(request)]
        result = execute(argv, self.directory / 'empty', temporary, stdout, stderr,
                         self.manifest['sampler_interval_ms'])
        if result['exit_code']:
            raise ValueError('original reference generation failed; streams preserved')
        value = load_json(stdout)
        if not Path(value['module']).resolve().is_relative_to(Path(self.manifest['original']['package_root']).resolve()):
            raise ValueError('reference generation imported a different original package')
        return value

    def prepare_case(self, phase, block):
        cell = self.cells[block['cell_id']]
        domain = self.plan['pilot_domain'] if phase == 'pilot' else self.plan['input_domain']
        key = hashlib.sha256((domain + '/' + block['case_id']).encode()).hexdigest()
        message = self.directory / 'work/message.bin'
        input_sha = generate_message(message, domain, block['case_id'], cell['size'])
        catalogue = {row['key']: row for row in records(self.directory / 'cases.jsonl')}
        metadata_path = self.directory / 'cases' / (key + '.json')
        if key in catalogue:
            for field in ('metadata', 'stdout', 'stderr'):
                expected = catalogue[key][field]
                if identity(expected['path']) != expected:
                    raise ValueError('original expected case custody mutated')
            metadata = load_json(metadata_path)
        else:
            if metadata_path.exists():
                raise ValueError('uncatalogued reference metadata; do not silently regenerate it')
            self.frozen()
            temporary = self.directory / 'tmp' / ('reference-' + key); temporary.mkdir()
            stdout = self.directory / 'cases' / (key + '.stdout')
            stderr = self.directory / 'cases' / (key + '.stderr')
            request = {'domain': domain, 'case_id': block['case_id'], 'suite': cell['suite'], 'message': str(message)}
            reference = self.original(request, stdout, stderr, temporary)
            self.frozen()
            metadata = {**reference, 'case_id': block['case_id'], 'domain': domain, 'input_sha256': input_sha,
                        'size': cell['size'], 'reference_artifact_id': self.manifest_sha256,
                        'input_recipe': 'SHAKE256(domain/case_id UTF8 || counter u64 big-endian), independent 1MiB output blocks, final block truncated'}
            for field in ('t', 'k', 'r', 'window_bytes', 'wire_bytes'):
                if type(metadata.get(field)) is not int or metadata[field] < 0:
                    raise ValueError('original metadata omitted derived trajectory sizes')
            bytes.fromhex(metadata['context_hex']); wire = bytes.fromhex(metadata['wire_hex'])
            if metadata['wire_bytes'] != len(wire) or metadata['suite'] != cell['suite']:
                raise ValueError('original reference metadata is inconsistent')
            write_new(metadata_path, metadata)
            append_record(self.directory / 'cases.jsonl', {'key': key, 'metadata': identity(metadata_path),
                'stdout': identity(stdout), 'stderr': identity(stderr)})
            shutil.rmtree(temporary)
        if (metadata['input_sha256'] != input_sha or metadata['domain'] != domain
                or metadata['case_id'] != block['case_id'] or metadata['size'] != cell['size']
                or metadata['suite'] != cell['suite'] or metadata['reference_artifact_id'] != self.manifest_sha256):
            raise ValueError('regenerated input differs from its paired original reference')
        (self.directory / 'work/context.bin').write_bytes(bytes.fromhex(metadata['context_hex']))
        (self.directory / 'work/evidence.bin').write_bytes(bytes.fromhex(metadata['wire_hex']))
        return metadata

    def calibration(self):
        path = self.directory / 'calibration.json'
        if not path.exists():
            raise ValueError('confirmation is blocked until every pilot calibration is frozen')
        frozen_identity = load_json(self.directory / 'calibration.identity.json')
        if identity(path) != frozen_identity:
            raise ValueError('frozen calibration mutated')
        value = load_json(path, 8 << 20)
        pilot = self.journal('pilot')
        expected = self.schedule('pilot')
        if (len(pilot) != len(expected) or value['pilot_sha256'] != identity(self.directory / 'pilot.jsonl')['sha256']
                or value['artifact_id'] != self.manifest_sha256 or len(value['lots']) != len(expected)):
            raise ValueError('calibration is partial or refers to another pilot/artifact')
        lots = {}
        for index, (block, client, _) in enumerate(expected):
            cell = self.cells[block['cell_id']]
            row = value['lots'][index]
            lot = calibrated_lot(pilot[index]['measurement']['elapsed_ns'], cell['fixed_lot'])
            if row != {'cell_id': cell['cell_id'], 'client': client, 'lot': lot}:
                raise ValueError('calibration order/value differs from the complete pilot')
            lots[(cell['cell_id'], client)] = lot
        return lots

    def freeze_calibration(self):
        if (self.directory / 'calibration.json').exists():
            return self.calibration()
        pilot = self.journal('pilot')
        if len(pilot) != len(self.schedule('pilot')):
            raise ValueError('cannot freeze a partial pilot')
        self.frozen()
        lots = [{'cell_id': row['cell_id'], 'client': row['client'],
                 'lot': calibrated_lot(row['measurement']['elapsed_ns'], self.cells[row['cell_id']]['fixed_lot'])} for row in pilot]
        predicted = sum(row['measurement']['elapsed_ns'] * entry['lot'] * self.cells[row['cell_id']]['repetitions']
                        for row, entry in zip(pilot, lots))
        path = self.directory / 'calibration.json'
        write_new(path, {'schema': 'sigma-native-cost-calibration-v1', 'artifact_id': self.manifest_sha256,
            'pilot_sha256': identity(self.directory / 'pilot.jsonl')['sha256'], 'lots': lots,
            'target_ns': TARGET_NS, 'minimum': 1, 'maximum': 8192,
            'predicted_confirmation_measured_ns': predicted,
            'prediction_scope': 'Pilot elapsed * fixed lot * repetitions; excludes imports, warmups, preparation, custody and supervisor overhead.',
            'frozen_before_confirmation': True})
        write_new(self.directory / 'calibration.identity.json', identity(path))
        return self.calibration()

    def first_diagnostic(self, value):
        path = self.directory / 'first-diagnostic.json'
        if not path.exists():
            write_new(path, value)

    def recover(self):
        state = self.directory / 'state.json'
        if not state.exists():
            return
        value = load_json(state)
        active = value.get('inflight')
        if active:
            rows = self.journal(active['phase'])
            if active['index'] >= len(rows):
                raise ValueError('interrupted measurement has unknown exit status; it cannot be retried as a successful sample')
            row = rows[active['index']]
            if (row['block_id'], row['client'], row['command']) != (active['block_id'], active['client'], active['command']):
                raise ValueError('interrupted state differs from its committed measurement')
            replace_json(state, {'inflight': None, 'recovered_completed_record': active})

    def observation_comparisons(self):
        """Compatible counters are compared with A only after all four clients finish."""
        rows = self.journal('observe')
        path = self.directory / 'observation-comparisons.jsonl'
        comparisons = records(path)
        complete = len(rows) // len(CLIENTS)
        if len(comparisons) > complete:
            raise ValueError('observation comparison exceeds its complete paired data')
        for pair in range(complete):
            batch = rows[pair * len(CLIENTS):(pair + 1) * len(CLIENTS)]
            reference = next(row for row in batch if row['client'] == 'A')
            mismatch = next((row for row in batch if row['measurement']['counts'] != reference['measurement']['counts']), None)
            value = {'block_id': reference['block_id'], 'artifact_id': self.manifest_sha256,
                'status': 'PASS' if mismatch is None else 'FAIL',
                'streams': {row['client']: {'stdout': row['stdout'], 'stderr': row['stderr']} for row in batch}}
            if mismatch is not None:
                value.update(client=mismatch['client'], expected=reference['measurement']['counts'],
                             actual=mismatch['measurement']['counts'])
            if pair < len(comparisons):
                if {key: item for key, item in comparisons[pair].items() if key != 'previous_sha256'} != value:
                    raise ValueError('preserved counter comparison differs from raw observations')
            else:
                append_record(path, value)
            if mismatch is not None:
                self.first_diagnostic({'phase': 'observe', 'reason': 'compatible counters differ from original A', **value})
                raise ValueError('compatible counters differ from original A')
        return complete

    def measure(self, phase, index, block, client, position, metadata, lot):
        self.frozen()
        cell = self.cells[block['cell_id']]
        operation = 'observe_hash_bytes' if phase == 'observe' else cell['operation']
        paths = {name: self.directory / 'work' / (name + '.bin') for name in ('context', 'message', 'evidence')}
        inputs = {name: identity(path) for name, path in paths.items()}
        arguments = [operation, str(paths['context']), str(paths['message']),
            str(paths['evidence']) if operation in ('structure_from_wire', 'verify_from_wire') else '-',
            cell['backend'], str(lot), str(cell['chunk_size'] or 0)]
        argv = [*self.manifest['config']['commands'][client], *arguments]
        prefix = phase + '-' + f'{index:05d}'
        stdout, stderr = (self.directory / 'responses' / (prefix + '.' + stream) for stream in ('stdout', 'stderr'))
        temporary = self.directory / 'tmp' / prefix; temporary.mkdir()
        active = {'phase': phase, 'index': index, 'block_id': block['block_id'], 'client': client, 'command': argv}
        replace_json(self.directory / 'state.json', {'inflight': active})
        row = {'run_id': self.manifest['run_id'], 'phase': phase, 'index': index,
            'block_id': block['block_id'], 'cell_id': cell['cell_id'], 'case_id': block['case_id'],
            'order': position, 'client': client, 'backend_requested': cell['backend'], 'backend_used': None,
            'suite': cell['suite'], 'input_sha256': metadata['input_sha256'], 'context_hex': metadata['context_hex'],
            't': metadata['t'], 'k': metadata['k'], 'r': metadata['r'], 'window_bytes': metadata['window_bytes'],
            'size': cell['size'], 'operation': operation, 'flags': ['counts'] if phase == 'observe' else [],
            'lot': lot, 'artifact_id': self.manifest_sha256, 'reference_wire_sha256': hashlib.sha256(bytes.fromhex(metadata['wire_hex'])).hexdigest(),
            'command': argv, 'started_utc': datetime.now(timezone.utc).isoformat(), 'status': 'FAIL',
            'measurement': None, 'reason': None, 'wire_sha256': None}
        try:
            row['supervisor'] = execute(argv, self.directory / 'empty', temporary, stdout, stderr,
                                        self.manifest['sampler_interval_ms'])
            row['stdout'], row['stderr'] = identity(stdout), identity(stderr)
            if row['supervisor']['exit_code']:
                raise ValueError('client exited nonzero; no retry or cheap sample')
            value = load_json(stdout); row['measurement'] = value
            validate_response(value, client, cell, lot, bytes.fromhex(metadata['wire_hex']), operation)
            for name, before in inputs.items():
                if identity(paths[name]) != before:
                    raise ValueError('client changed paired input: ' + name)
            self.frozen()
            row['backend_used'] = value['backend_used']
            row['ns_per_op'] = value['elapsed_ns'] / lot
            row['input_MiB_per_second'] = cell['size'] * lot * 1_000_000_000 / (value['elapsed_ns'] * (1 << 20)) if value['elapsed_ns'] else None
            row['wire_sha256'] = hashlib.sha256(bytes.fromhex(value['wire_hex'])).hexdigest() if value['wire_hex'] is not None else None
            row['status'] = 'PASS'
        except Exception as error:
            row['reason'] = str(error)
            if hasattr(error, 'difference'):
                row['difference'] = error.difference
            for stream, path in (('stdout', stdout), ('stderr', stderr)):
                if path.exists():
                    row[stream] = identity(path)
            append_record(self.directory / (phase + '.jsonl'), row)
            self.first_diagnostic({'phase': phase, 'index': index, 'block_id': block['block_id'], 'client': client,
                'reason': row['reason'], 'difference': row.get('difference'),
                'stdout': row.get('stdout'), 'stderr': row.get('stderr')})
            raise
        append_record(self.directory / (phase + '.jsonl'), row)
        replace_json(self.directory / 'state.json', {'inflight': None, 'phase': phase, 'completed': index + 1})
        shutil.rmtree(temporary)

    def phase(self, phase):
        lots = None
        if phase != 'pilot':
            lots = self.calibration()
        if phase == 'observe' and len(self.journal('confirmation')) != len(self.schedule('confirmation')):
            raise ValueError('observations run only after the separate ordinary confirmation is complete')
        rows = self.journal(phase); schedule = self.schedule(phase)
        metadata, current_case = None, None
        for index in range(len(rows), len(schedule)):
            block, client, position = schedule[index]
            if position == 0 and self.stop_requested:
                replace_json(self.directory / 'state.json', {'inflight': None, 'phase': phase,
                    'completed': index, 'stopped_between_pairs': True})
                return False
            if block['block_id'] != current_case:
                metadata = self.prepare_case(phase, block); current_case = block['block_id']
            lot = 1 if phase in ('pilot', 'observe') else lots[(block['cell_id'], client)]
            self.measure(phase, index, block, client, position, metadata, lot)
            if position == len(CLIENTS) - 1:
                if phase == 'observe':
                    self.observation_comparisons()
                for path in (self.directory / 'work').iterdir():
                    path.unlink()
        self.frozen(); self.journal(phase)
        if phase == 'pilot':
            self.freeze_calibration()
        if phase == 'observe':
            self.observation_comparisons()
        receipt = self.directory / (phase + '-complete.json')
        if not receipt.exists():
            write_new(receipt, {'phase': phase, 'artifact_id': self.manifest_sha256,
                'measurements': len(schedule), 'journal': identity(self.directory / (phase + '.jsonl')),
                'calibration': identity(self.directory / 'calibration.json'),
                'separate_from_ordinary_timing': phase == 'observe', 'status': 'PASS'})
        return True

    def check(self):
        self.frozen()
        result = {phase: len(self.journal(phase)) for phase in ('pilot', 'confirmation', 'observe')}
        if (self.directory / 'calibration.json').exists():
            self.calibration()
        for row in records(self.directory / 'cases.jsonl'):
            for key in ('metadata', 'stdout', 'stderr'):
                if identity(row[key]['path']) != row[key]:
                    raise ValueError('preserved reference custody differs')
        for phase in ('pilot', 'confirmation', 'observe'):
            path = self.directory / (phase + '-complete.json')
            if path.exists():
                receipt = load_json(path)
                if (receipt['artifact_id'] != self.manifest_sha256 or receipt['phase'] != phase
                        or receipt['status'] != 'PASS' or receipt['measurements'] != len(self.schedule(phase))
                        or result[phase] != receipt['measurements']
                        or receipt['journal'] != identity(self.directory / (phase + '.jsonl'))
                        or receipt['calibration'] != identity(self.directory / 'calibration.json')):
                    raise ValueError('completed phase receipt differs from preserved data')
        if (self.directory / 'observation-comparisons.jsonl').exists():
            self.observation_comparisons()
        return {'counts': result, 'artifact_id': self.manifest_sha256,
                'first_diagnostic': (self.directory / 'first-diagnostic.json').exists()}

    def run(self, phase):
        with (self.directory / '.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if (self.directory / 'first-diagnostic.json').exists():
                raise ValueError('run already failed; preserve it and create a separately reviewed run')
            try:
                self.frozen(); self.recover()
            except Exception as error:
                self.first_diagnostic({'phase': 'recovery-or-provenance', 'reason': str(error)})
                raise
            previous = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
            try:
                for sig in previous:
                    signal.signal(sig, lambda *_: setattr(self, 'stop_requested', True))
                for current in ('pilot', 'confirmation', 'observe') if phase == 'all' else (phase,):
                    try:
                        if not self.phase(current):
                            return self.check()
                    except Exception as error:
                        self.first_diagnostic({'phase': current, 'reason': str(error)})
                        raise
                return self.check()
            finally:
                for sig, handler in previous.items():
                    signal.signal(sig, handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    freeze = commands.add_parser('init'); freeze.add_argument('--config', type=Path, required=True)
    freeze.add_argument('--run', type=Path, required=True)
    for action in ('run', 'check'):
        child = commands.add_parser(action); child.add_argument('--run', type=Path, required=True)
        child.add_argument('--manifest-sha256', required=True)
        if action == 'run':
            child.add_argument('--phase', choices=('pilot', 'confirmation', 'observe', 'all'), required=True)
    args = parser.parse_args(argv)
    if args.command == 'init':
        digest = initialize(load_json(args.config), args.run)
        print(canonical({'manifest_sha256': digest, 'pilot_measurements': 296,
                         'confirmation_measurements': 4120, 'observation_measurements': 960, 'executed': False}))
    else:
        runner = CostRun(args.run, args.manifest_sha256)
        print(canonical(runner.run(args.phase) if args.command == 'run' else runner.check()))


if __name__ == '__main__':
    main()
