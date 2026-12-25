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
from sigma.api import Context, Digest, hash_bytes, verify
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
issued = pathlib.Path(sys.argv[2])
issued.mkdir(exist_ok=False)
cases = []
for suite in ('0321', '0323', '0324'):
    base = directory / suite
    context = Context.from_bytes((base / 'context.bin').read_bytes())
    message = (base / 'message.bin').read_bytes()
    expected = (base / 'digest.bin').read_bytes()
    result = hash_bytes(message, context).to_bytes()
    assert result == expected
    original = Digest.from_bytes(expected)
    assert original.to_bytes() == expected and verify(message, original, expected_context=context)
    assert not verify(message + b'\0', original, expected_context=context)
    other = directory / ('0323' if suite == '0321' else '0321')
    wrong_context = Context.from_bytes((other / 'context.bin').read_bytes())
    assert not verify(message, original, expected_context=wrong_context)
    output = issued / suite
    output.mkdir()
    (output / 'context.bin').write_bytes(context.to_bytes())
    (output / 'message.bin').write_bytes(message)
    (output / 'digest.bin').write_bytes(result)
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
print(json.dumps({'version':sys.version.split()[0], 'module':sigma.__file__, 'library':str(_native.LIBRARY_PATH), 'kat_cases':cases, 'original_evidence_readback_cases':len(cases), 'worker':True, 'observation':True, 'errno':True}, sort_keys=True))
'''


ORIGINAL_PROBE = r'''
import hashlib,importlib,json,pathlib,sys
import sigma
package=pathlib.Path(sigma.__file__).resolve().parent
assert package.is_relative_to(pathlib.Path(sys.prefix).resolve())
assert not hasattr(sigma,'_native') and not (package/'_lib').exists()
modules=json.loads(sys.argv[2])
assert {path.relative_to(package).as_posix() for path in package.rglob('*.py')} == {row['file'] for row in modules.values()}
for name,row in modules.items():
    module=importlib.import_module(name)
    path=pathlib.Path(module.__file__).resolve()
    assert path==package/row['file'] and hashlib.sha256(path.read_bytes()).hexdigest()==row['sha256'],name
for suite in ('0321','0323','0324'):
    folder=pathlib.Path(sys.argv[1])/suite
    context=sigma.Context.from_bytes((folder/'context.bin').read_bytes())
    assert sigma.hash_bytes((folder/'message.bin').read_bytes(),context).to_bytes()==(folder/'digest.bin').read_bytes()
readback=0
if len(sys.argv)>3:
    issued=pathlib.Path(sys.argv[3])
    for suite in ('0321','0323','0324'):
        folder=issued/suite
        encoded=(folder/'context.bin').read_bytes()
        context=sigma.Context.from_bytes(encoded)
        assert context.to_bytes()==encoded
        encoded=(folder/'digest.bin').read_bytes()
        evidence=sigma.Digest.from_bytes(encoded)
        assert evidence.to_bytes()==encoded and evidence.context==context
        message=(folder/'message.bin').read_bytes()
        assert sigma.verify(message,evidence,expected_context=context)
        assert not sigma.verify(message+b'\0',evidence,expected_context=context)
        other=issued/('0323' if suite=='0321' else '0321')
        wrong_context=sigma.Context.from_bytes((other/'context.bin').read_bytes())
        assert not sigma.verify(message,evidence,expected_context=wrong_context)
        readback+=1
print(json.dumps(dict(module=str(package),authenticated_modules=len(modules),kat_cases=3,native_payload_absent=True,issued_readback_cases=readback),sort_keys=True))
'''


def _run(wheel, interpreters, uv, destination, kat_dir, original_wheel):
    wheel, uv, destination, kat_dir, original_wheel = (Path(value).resolve()
        for value in (wheel, uv, destination, kat_dir, original_wheel))
    destination.mkdir(parents=True, exist_ok=False)
    audit_wheel(wheel)
    clean = destination / 'empty'; clean.mkdir()
    checks = backend(ROOT / 'bindings/python')
    wheel_identity = checks.identity(wheel)
    original_identity = checks.identity(original_wheel)
    kat_inputs = {str(path): checks.identity(path) for path in sorted(kat_dir.glob('*/*.bin'))}
    if len(kat_inputs) != 9: raise ValueError('expected three complete original KATs')
    original_modules = json.loads((ROOT / 'docs/rust-implementation/evidence/freeze.json').read_bytes())['installed']['modules']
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
                 '--python', python, original_wheel])
        before = json.loads(command([python, '-I', '-c', ORIGINAL_PROBE, kat_dir,
            json.dumps(original_modules, sort_keys=True)], runtime=True))
        command([uv, '--offline', '--no-config', 'pip', 'install', '--no-index', '--no-deps',
                 '--reinstall', '--python', python, wheel])
        issued = destination / f'candidate-issued-{index}'
        observed = json.loads(command([python, '-I', '-c', PROBE, kat_dir, issued], runtime=True))
        issued_inputs = {str(path): checks.identity(path) for path in sorted(issued.glob('*/*.bin'))}
        if len(issued_inputs) != 9: raise RuntimeError('candidate evidence inventory differs')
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
        command([uv, '--offline', '--no-config', 'pip', 'install', '--no-index', '--no-deps',
                 '--python', python, original_wheel])
        restored = json.loads(command([python, '-I', '-c', ORIGINAL_PROBE, kat_dir,
            json.dumps(original_modules, sort_keys=True), issued], runtime=True))
        if restored['issued_readback_cases'] != 3: raise RuntimeError('candidate readback was incomplete')
        if {key: value for key, value in restored.items() if key != 'issued_readback_cases'} != {
                key: value for key, value in before.items() if key != 'issued_readback_cases'}:
            raise RuntimeError('restored original package differs from the pre-upgrade state')
        if any(checks.identity(Path(path)) != identity for path, identity in issued_inputs.items()):
            raise RuntimeError('candidate evidence changed during rollback')
        observed['rollback'] = {'status': 'PASS', 'restored_original': restored,
            'before_original': before, 'candidate_issued_inputs': issued_inputs}
        results.append(observed)
    if checks.identity(wheel) != wheel_identity: raise RuntimeError('wheel changed during installation tests')
    if checks.identity(original_wheel) != original_identity: raise RuntimeError('original wheel changed during rollback tests')
    if any(checks.identity(Path(path)) != identity for path, identity in kat_inputs.items()):
        raise RuntimeError('original KAT changed during rollback tests')
    receipt = {'schema': 'sigma-python-private-install-v1', 'status': 'ok', 'wheel': wheel_identity,
        'original_wheel': original_identity, 'original_kat_inputs': kat_inputs,
        'interpreters': results, 'commands': commands,
        'scope': 'Private uv environments upgraded from the authenticated frozen original, native KATs/worker/observations/errors, bidirectional evidence reading and verification with correct/incorrect messages and contexts, uninstall and rollback to the exact original modules. No system package changed.'}
    checks.write_json(destination / 'receipt.json', receipt)
    return receipt


def run(wheel, interpreters, uv, destination, kat_dir, original_wheel):
    output = Path(destination).resolve()
    existed = output.exists()
    try:
        return _run(wheel, interpreters, uv, output, kat_dir, original_wheel)
    except Exception as error:
        diagnostic = output / 'first-diagnostic.json'
        if not existed and output.is_dir() and not diagnostic.exists():
            backend(ROOT / 'bindings/python').write_json(diagnostic, {
                'stage': 'supervisor', 'exception': type(error).__name__, 'message': str(error)})
        raise


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel', type=Path, required=True)
    parser.add_argument('--python', type=Path, action='append', required=True)
    parser.add_argument('--uv', type=Path, required=True)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--kat-dir', type=Path, required=True)
    parser.add_argument('--original-wheel', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.wheel, args.python, args.uv, args.run, args.kat_dir, args.original_wheel), sort_keys=True))
