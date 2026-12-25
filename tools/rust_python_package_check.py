"""Install the audited wheel in private uv environments and test rollback."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess

from tools.rust_python_package import audit_wheel, backend, ROOT

PROBE = r'''
import errno, importlib.metadata, json, os, pathlib, sys, tempfile
import sigma
from sigma import _native
from sigma.api import Context, hash_bytes
from sigma.backends.branches import ProcessDeepBranchBackend
from sigma.crypto.primitives import HashAccumulator, ShakeReader
from sigma.instrumentation import count_primitives, capture_oracle_inputs, active_counters, active_capture
from sigma.spec.ids import AlgorithmId, DomainId
from sigma.sources import StableFileSource

assert importlib.metadata.version('sigma-framework') == '3.0.0a1'
prefix = pathlib.Path(sys.prefix).resolve()
assert pathlib.Path(sigma.__file__).resolve().is_relative_to(prefix)
assert _native.LIBRARY_PATH.is_relative_to(prefix)
assert os.access(_native.LIBRARY_PATH.with_name('sigma-worker'), os.X_OK)
directory = pathlib.Path(sys.argv[1])
cases = []
for suite in ('0321', '0323', '0324'):
    base = directory / suite
    context = Context.from_bytes((base / 'context.bin').read_bytes())
    message = (base / 'message.bin').read_bytes()
    expected = (base / 'digest.bin').read_bytes()
    assert hash_bytes(message, context).to_bytes() == expected
    if suite == '0323':
        assert hash_bytes(message, context, backend=ProcessDeepBranchBackend(2)).to_bytes() == expected
    cases.append(suite)
algorithm, domain = AlgorithmId.SHA512, next(iter(DomainId))
with count_primitives() as counters, capture_oracle_inputs() as records:
    accumulator = HashAccumulator(algorithm, domain)
    accumulator.update(b'\0installed\xff')
    accumulator.digest()
    assert len(records) == 1
    assert records[0].data == b'SIGMA3DS' + int(domain).to_bytes(2, 'big') + b'\0installed\xff'
assert sum(row.calls for row in counters.counts) == 1
assert sum(row.calls for row in counters.physical_counts) == 1
assert active_counters() is None and active_capture() is None
with capture_oracle_inputs() as initial, count_primitives() as first:
    crossing = HashAccumulator(algorithm, domain)
    crossing.update(b'crossing')
with capture_oracle_inputs() as final, count_primitives() as second:
    crossing.digest()
assert len(initial) == 0 and len(final) == 1
assert first.counts == () and sum(row.calls for row in second.counts) == 1
with count_primitives() as counts, capture_oracle_inputs() as capture:
    reader = ShakeReader(domain, b'seed')
    assert reader.read(0) == b''
    assert len(reader.read(1) + reader.read(63) + reader.read(1) + reader.read(65)) == 130
    assert reader.buffered_bytes == 256
assert sum(row.calls for row in counts.counts) == 3 and len(capture) == 3
with tempfile.TemporaryDirectory() as temporary:
    missing = pathlib.Path(temporary) / 'absent-input'
    try:
        StableFileSource(missing)
    except FileNotFoundError as error:
        assert error.errno == errno.ENOENT
    else:
        raise AssertionError('missing native file was accepted')
print(json.dumps({'version':sys.version.split()[0], 'module':sigma.__file__, 'library':str(_native.LIBRARY_PATH), 'kat_cases':cases, 'worker':True, 'observation':True, 'errno':True}, sort_keys=True))
'''


def run(wheel, interpreters, uv, destination, kat_dir):
    wheel, uv, destination, kat_dir = (Path(value).resolve() for value in (wheel, uv, destination, kat_dir))
    audit_wheel(wheel)
    destination.mkdir(parents=True, exist_ok=False)
    clean = destination / 'empty'; clean.mkdir()
    checks = backend(ROOT / 'bindings/python')
    wheel_identity = checks.identity(wheel)
    env = dict(os.environ, UV_CACHE_DIR=str(destination / 'uv-cache'),
        UV_PYTHON_DOWNLOADS='never', PYTHONDONTWRITEBYTECODE='1')
    commands, results = [], []

    def command(arguments, *, runtime=False):
        index = len(commands)
        process = subprocess.run(list(map(str, arguments)), cwd=clean,
            env={'PATH': '', 'LANG': 'C', 'PYTHONDONTWRITEBYTECODE': '1'} if runtime else env,
            capture_output=True)
        stdout, stderr = destination / f'{index:03d}.stdout', destination / f'{index:03d}.stderr'
        stdout.write_bytes(process.stdout); stderr.write_bytes(process.stderr)
        row = {'command': list(map(str, arguments)), 'status': process.returncode,
               'stdout': checks.identity(stdout), 'stderr': checks.identity(stderr)}
        commands.append(row)
        if process.returncode:
            checks.write_json(destination / 'first-diagnostic.json', row)
            raise RuntimeError(f'private package check failed at command {index}; complete output preserved')
        return process.stdout

    for index, executable in enumerate(interpreters):
        environment = destination / f'python-{index}'
        command([uv, '--offline', '--no-config', 'venv', '--no-python-downloads',
                 '--python', Path(executable).resolve(), environment])
        python = environment / 'bin/python'
        absent = "import importlib.util; assert importlib.util.find_spec('sigma') is None"
        command([python, '-I', '-c', absent], runtime=True)
        command([uv, '--offline', '--no-config', 'pip', 'install', '--no-index', '--no-deps',
                 '--python', python, wheel])
        observed = json.loads(command([python, '-I', '-c', PROBE, kat_dir], runtime=True))
        command([environment / 'bin/sigmahash', '--help'], runtime=True)
        library = Path(observed['library']); saved = library.with_name('libsigma.saved')
        original = checks.identity(library)
        library.rename(saved)
        try:
            expected_failure = "try:\n import sigma\nexcept ImportError as error:\n assert 'native library is missing' in str(error), str(error)\nelse:\n raise AssertionError('missing library imported')"
            command([python, '-I', '-c', expected_failure], runtime=True)
            library.write_bytes(b'not a shared library')
            bad = "try:\n import sigma\nexcept ImportError as error:\n assert 'cannot be loaded' in str(error), str(error)\nelse:\n raise AssertionError('incompatible library imported')"
            command([python, '-I', '-c', bad], runtime=True)
        finally:
            library.unlink(missing_ok=True); saved.rename(library)
        if checks.identity(library) != original: raise RuntimeError('library restoration differs')
        command([uv, '--offline', '--no-config', 'pip', 'uninstall', '--python', python, 'sigma-framework'])
        command([python, '-I', '-c', absent], runtime=True)
        observed['rollback'] = 'fresh private environment restored to absent package'
        results.append(observed)
    if checks.identity(wheel) != wheel_identity: raise RuntimeError('wheel changed during installation tests')
    receipt = {'schema': 'sigma-python-private-install-v1', 'status': 'ok', 'wheel': wheel_identity,
        'interpreters': results, 'commands': commands,
        'scope': 'Private uv environments, frozen original KATs, worker, observations, errno, missing/corrupt library and rollback to absence. No system package changed.'}
    checks.write_json(destination / 'receipt.json', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel', type=Path, required=True)
    parser.add_argument('--python', type=Path, action='append', required=True)
    parser.add_argument('--uv', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--kat-dir', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.wheel, args.python, args.uv, args.run, args.kat_dir), sort_keys=True))
