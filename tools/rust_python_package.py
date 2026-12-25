"""Stage and audit the new native Python distribution without compiling Cargo."""
from __future__ import annotations

import argparse
import base64
import csv
from email.parser import BytesParser
import importlib.util
import io
import json
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import tempfile
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BLUEPRINT = ('pyproject.toml', 'setup.py', '_sigma_build.py', 'MANIFEST.in', 'README.md', 'BUILDING.md')
NATIVE_TOP = ('Cargo.toml', 'Cargo.lock', 'rust-toolchain.toml', '.cargo/config.toml')
CRATES = ('sigma-core', 'sigma-mmap', 'sigma-cli', 'sigma-ffi')


def backend(root):
    spec = importlib.util.spec_from_file_location('_sigma_packaging_checks', Path(root) / '_sigma_build.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def python_files(root):
    directory = Path(root) / 'bindings/python/sigma'
    if any(path.is_symlink() for path in directory.rglob('*')):
        raise RuntimeError('Python package source must not contain symlinks')
    paths = {path for path in directory.rglob('*.py')}
    paths.update(path for path in directory.rglob('py.typed'))
    required = {'__init__.py', '_native.py', '_invocation.py', 'api.py', 'cli.py', 'instrumentation.py'}
    if not required <= {path.name for path in paths if path.parent == directory}:
        raise RuntimeError('new native Python binding is incomplete')
    return sorted(paths)


def native_files(root):
    root = Path(root)
    paths = {root / name for name in NATIVE_TOP}
    paths.add(root / 'crates/sigma-core/examples/conformance.rs')
    for crate in CRATES:
        directory = root / 'crates' / crate
        paths.add(directory / 'Cargo.toml')
        paths.update((directory / 'src').rglob('*.rs'))
        if (directory / 'build.rs').exists(): paths.add(directory / 'build.rs')
    paths.add(root / 'crates/sigma-ffi/include/sigma.h')
    return sorted(paths)


def stage(output, artifacts=None, root=ROOT):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.is_relative_to(root):
        raise RuntimeError('package stage must be outside the checkout')
    if output.exists():
        raise FileExistsError('refusing to overwrite an existing package stage')
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=output.name + '.partial-', dir=output.parent))
    checks = backend(root / 'bindings/python')
    originals = {}
    try:
        sources = python_files(root)
        mapping = {path: Path('sigma') / path.relative_to(root / 'bindings/python/sigma') for path in sources}
        mapping.update({root / 'bindings/python' / name: Path(name) for name in BLUEPRINT})
        mapping[root / 'LICENSE'] = Path('LICENSE')
        licenses = root / 'packaging/native/licenses'
        checks.validate_license_directory(licenses, cargo_lock=(root / 'Cargo.lock').read_bytes())
        mapping.update({path: Path(checks.LICENSE_DIRECTORY) / path.relative_to(licenses)
            for path in licenses.rglob('*') if path.is_file()})
        inventory = {}
        for source, relative in mapping.items():
            expected = checks.identity(checks.regular(source)); originals[source] = expected
            destination = temporary / relative; destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
            inventory[relative.as_posix()] = expected
        checks.write_json(temporary / '_python_sources.json', inventory)
        native = {}
        for source in native_files(root):
            relative = source.relative_to(root)
            expected = checks.identity(checks.regular(source)); originals[source] = expected
            destination = temporary / 'native_sources' / relative
            destination.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(source, destination)
            native[relative.as_posix()] = expected
        checks.write_json(temporary / '_native_sources.json', native)
        checks.validate_sources(temporary); checks.validate_sources(temporary, native=True)
        payload = checks.prepare_native(artifacts, temporary) if artifacts is not None else None
        if sources != python_files(root) or native_files(root) != sorted(
                path for path in originals if path not in mapping):
            raise RuntimeError('source inventory changed during staging')
        for source, expected in originals.items():
            if checks.identity(source) != expected: raise RuntimeError('source changed during staging')
        receipt = {'schema': 'sigma-python-package-stage-v1', 'status': 'ok',
            'python_sources': inventory, 'native_sources': native, 'native_payload': payload,
            'staging_tool': checks.identity(__file__), 'stage': str(output),
            'scope': 'Isolated snapshot of new bindings and explicit native build inputs; no original Python engine or research corpus.'}
        checks.write_json(temporary / 'stage.json', receipt)
        temporary.rename(output)
        return receipt
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True)
        raise


def audit_wheel(path, stage_root=None):
    path = Path(path)
    checks = backend(ROOT / 'bindings/python')
    stage_payload = checks.validate_native(stage_root) if stage_root is not None else None
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(set(names)) != len(names): raise RuntimeError('duplicate wheel path')
        files, canonical_names = {}, set()
        for info in archive.infolist():
            name = info.filename
            relative = PurePosixPath(name)
            canonical = relative.as_posix()
            if (relative.is_absolute() or '..' in relative.parts or '\\' in name
                    or not relative.parts or canonical != name.rstrip('/')
                    or canonical in canonical_names):
                raise RuntimeError('unsafe wheel path')
            canonical_names.add(canonical)
            kind = stat.S_IFMT(info.external_attr >> 16)
            if info.is_dir():
                if kind not in (0, stat.S_IFDIR):
                    raise RuntimeError('wheel directory has a non-directory type')
                continue
            if kind not in (0, stat.S_IFREG):
                raise RuntimeError('wheel must contain regular files, never symlinks')
            if not (name.startswith('sigma/') or relative.parts[0] == 'sigma_framework-3.0.0a1.dist-info'):
                raise RuntimeError('unexpected top-level wheel content')
            if name.startswith('sigma/') and not (name.endswith('.py') or name.endswith('/py.typed')
                    or name.startswith(('sigma/_lib/', 'sigma/_licenses/'))):
                raise RuntimeError('unexpected Python package payload')
            files[name] = archive.read(name)
        metadata_root = 'sigma_framework-3.0.0a1.dist-info/'
        wheel = BytesParser().parsebytes(files[metadata_root + 'WHEEL'])
        if wheel['Root-Is-Purelib'] != 'false' or wheel.get_all('Tag') != ['py3-none-linux_x86_64']:
            raise RuntimeError('incorrect native wheel platform tag')
        if not path.name.endswith('-py3-none-linux_x86_64.whl'):
            raise RuntimeError('wheel filename does not match platform tag')
        metadata = BytesParser().parsebytes(files[metadata_root + 'METADATA'])
        if (metadata['Name'], metadata['Version'], metadata['Requires-Python']) != ('sigma-framework', '3.0.0a1', '>=3.10'):
            raise RuntimeError('incorrect package metadata')
        if 'sigmahash = sigma.cli:main' not in files[metadata_root + 'entry_points.txt'].decode():
            raise RuntimeError('Python CLI entry point is missing')
        record_name = metadata_root + 'RECORD'
        rows = list(csv.reader(io.StringIO(files[record_name].decode())))
        if len({row[0] for row in rows}) != len(rows) or {row[0] for row in rows} != set(files):
            raise RuntimeError('RECORD inventory differs')
        import hashlib
        for name, digest, size in rows:
            if name == record_name:
                if digest or size: raise RuntimeError('RECORD must not hash itself')
                continue
            expected = base64.urlsafe_b64encode(hashlib.sha256(files[name]).digest()).rstrip(b'=').decode()
            if digest != 'sha256=' + expected or size != str(len(files[name])):
                raise RuntimeError('RECORD hash or size differs')
        payload = json.loads(files['sigma/_lib/artifacts.json'])
        license_prefix = 'sigma/_licenses/'
        license_data = {name[len(license_prefix):]: data for name, data in files.items() if name.startswith(license_prefix)}
        license_manifest = checks.validate_license_data(license_data)
        if payload.get('licenses') != {'bytes': len(license_data['manifest.json']),
                'sha256': hashlib.sha256(license_data['manifest.json']).hexdigest()}:
            raise RuntimeError('wheel license provenance differs from native payload')
        if (payload.get('schema') != 'sigma-python-native-payload-v1'
                or payload.get('platform_tag') != 'linux_x86_64'
                or payload.get('package_version') != '3.0.0a1' or payload.get('abi') != 1 << 16
                or set(payload.get('files', {})) != {'libsigma.so', 'sigma-worker'}
                or type(payload.get('source_clean')) is not bool
                or payload.get('formal_acceptance') is not False):
            raise RuntimeError('invalid native wheel provenance or platform')
        expected_native = {'sigma/_lib/' + name for name in (*payload['files'], 'artifacts.json')}
        if {name for name in files if name.startswith('sigma/_lib/')} != expected_native:
            raise RuntimeError('native wheel inventory differs')
        for name, expected in payload['files'].items():
            data = files['sigma/_lib/' + name]
            checks.verify_elf_header(data[:64])
            if len(data) != expected['bytes'] or hashlib.sha256(data).hexdigest() != expected['sha256']:
                raise RuntimeError('native wheel artifact differs from manifest')
            if name in ('sigma-worker', 'sigma') and not (archive.getinfo('sigma/_lib/' + name).external_attr >> 16) & 0o111:
                raise RuntimeError('native executable lost its executable mode')
        if stage_root is not None:
            staged_manifest = checks.regular(Path(stage_root) / 'sigma/_lib/artifacts.json').read_bytes()
            if files['sigma/_lib/artifacts.json'] != staged_manifest or payload != stage_payload:
                raise RuntimeError('wheel native payload differs from the prepared stage')
            expected = json.loads((Path(stage_root) / '_python_sources.json').read_text())
            if {license_prefix + name for name in license_data} != {name for name in expected if name.startswith(license_prefix)}:
                raise RuntimeError('wheel license inventory differs from staged snapshot')
            for name, data in license_data.items():
                if {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()} != expected[license_prefix + name]:
                    raise RuntimeError('wheel license text differs from staged snapshot')
            actual_python = {name for name in files if name.startswith('sigma/') and name.endswith('.py')}
            if actual_python != {name for name in expected if name.startswith('sigma/') and name.endswith('.py')}:
                raise RuntimeError('wheel modules differ from staged snapshot')
            for name in actual_python:
                if hashlib.sha256(files[name]).hexdigest() != expected[name]['sha256']:
                    raise RuntimeError('wheel Python source differs from staged snapshot')
            expected_typed = {name for name in expected if name.startswith('sigma/') and name.endswith('/py.typed')}
            actual_typed = {name for name in files if name.startswith('sigma/') and name.endswith('/py.typed')}
            if actual_typed != expected_typed:
                raise RuntimeError('wheel typing marker inventory differs from staged snapshot')
            for name in expected_typed:
                if (len(files[name]) != expected[name]['bytes']
                        or hashlib.sha256(files[name]).hexdigest() != expected[name]['sha256']):
                    raise RuntimeError('wheel typing marker differs from staged snapshot')
    return {'schema': 'sigma-python-wheel-audit-v1', 'status': 'ok', 'files': len(files),
        'python_modules': len([name for name in files if name.startswith('sigma/') and name.endswith('.py')]),
        'native_payload': payload, 'third_party_licenses': {
            'files': len(license_data), 'linux_registry_packages': license_manifest['dependency_selection']['linux_registry_packages'],
            'pending_outside_linux': license_manifest['pending_outside_linux']}}


def audit_sdist(path, stage_root=None):
    import hashlib
    prefix = 'sigma-framework-3.0.0a1/'
    files = {}
    with tarfile.open(path, 'r:gz') as archive:
        names = set()
        for member in archive:
            relative = PurePosixPath(member.name)
            if (member.name in names or relative.is_absolute() or '..' in relative.parts
                    or '\\' in member.name):
                raise RuntimeError('unsafe or duplicate source distribution path')
            names.add(member.name)
            if member.name == prefix[:-1] and member.isdir(): continue
            if not member.name.startswith(prefix):
                raise RuntimeError('unexpected source distribution root')
            if member.isdir(): continue
            if not member.isfile(): raise RuntimeError('source distribution must contain regular files')
            files[member.name[len(prefix):]] = archive.extractfile(member).read()
    python = json.loads(files['_python_sources.json'])
    native = json.loads(files['_native_sources.json'])
    native_names = {Path(name).as_posix() for name in NATIVE_TOP}
    native_names.update(('crates/sigma-core/examples/conformance.rs', 'crates/sigma-ffi/include/sigma.h'))
    for crate in CRATES:
        native_names.update((f'crates/{crate}/Cargo.toml', f'crates/{crate}/build.rs'))
    for name in native:
        if name not in native_names and not any(name.startswith(f'crates/{crate}/src/')
                and name.endswith('.rs') for crate in CRATES):
            raise RuntimeError('unexpected native source distribution input')
    if not set(NATIVE_TOP) <= set(native):
        raise RuntimeError('native source distribution build inputs are missing')
    expected = dict(python)
    expected.update({'native_sources/' + name: identity for name, identity in native.items()})
    for name in python:
        if name not in (*BLUEPRINT, 'LICENSE') and not name.startswith('sigma/_licenses/') and not (name.startswith('sigma/')
                and (name.endswith('.py') or name.endswith('/py.typed'))):
            raise RuntimeError('unexpected Python source distribution input')
    generated = {'_python_sources.json', '_native_sources.json', 'PKG-INFO', 'setup.cfg',
        'sigma_framework.egg-info/PKG-INFO', 'sigma_framework.egg-info/SOURCES.txt',
        'sigma_framework.egg-info/dependency_links.txt', 'sigma_framework.egg-info/entry_points.txt',
        'sigma_framework.egg-info/top_level.txt'}
    if set(files) != set(expected) | generated:
        raise RuntimeError('source distribution inventory differs')
    for name, identity in expected.items():
        data = files[name]
        if len(data) != identity['bytes'] or hashlib.sha256(data).hexdigest() != identity['sha256']:
            raise RuntimeError('source distribution content differs from snapshot')
    license_prefix = 'sigma/_licenses/'
    license_data = {name[len(license_prefix):]: data for name, data in files.items() if name.startswith(license_prefix)}
    license_manifest = backend(ROOT / 'bindings/python').validate_license_data(license_data,
        cargo_lock=files['native_sources/Cargo.lock'])
    metadata = BytesParser().parsebytes(files['PKG-INFO'])
    if (metadata['Name'], metadata['Version'], metadata['Requires-Python']) != ('sigma-framework', '3.0.0a1', '>=3.10'):
        raise RuntimeError('incorrect source distribution metadata')
    if stage_root is not None:
        for name in ('_python_sources.json', '_native_sources.json'):
            if files[name] != (Path(stage_root) / name).read_bytes():
                raise RuntimeError('source distribution snapshot inventory differs')
    return {'schema': 'sigma-python-sdist-audit-v1', 'status': 'ok', 'files': len(files),
        'python_modules': len([name for name in python if name.startswith('sigma/') and name.endswith('.py')]),
        'native_sources': len(native), 'native_binaries': 0,
        'third_party_licenses': {'files': len(license_data),
            'linux_registry_packages': license_manifest['dependency_selection']['linux_registry_packages'],
            'pending_outside_linux': license_manifest['pending_outside_linux']}}


def build(stage_root, destination, kind):
    stage_root, destination = Path(stage_root).resolve(), Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=True)
    if any(destination.glob('*.whl' if kind == 'wheel' else '*.tar.gz')):
        raise FileExistsError('refusing to overwrite an existing distribution')
    function = 'build_wheel' if kind == 'wheel' else 'build_sdist'
    code = 'import _sigma_build; print(_sigma_build.' + function + '(' + repr(str(destination)) + '))'
    subprocess.run([sys.executable, '-B', '-c', code], cwd=stage_root, check=True)
    paths = list(destination.glob('*.whl' if kind == 'wheel' else '*.tar.gz'))
    if len(paths) != 1: raise RuntimeError('build did not produce exactly one distribution')
    return audit_wheel(paths[0], stage_root) if kind == 'wheel' else audit_sdist(paths[0], stage_root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    make = commands.add_parser('stage'); make.add_argument('--output', type=Path, required=True)
    inputs = make.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--artifacts', type=Path); inputs.add_argument('--sources-only', action='store_true')
    for name in ('wheel', 'sdist'):
        make = commands.add_parser(name); make.add_argument('--stage', type=Path, required=True)
        make.add_argument('--output', type=Path, required=True)
    make = commands.add_parser('audit'); make.add_argument('wheel', type=Path)
    make.add_argument('--stage', type=Path)
    args = parser.parse_args()
    if args.command == 'stage': result = stage(args.output, args.artifacts)
    elif args.command == 'audit': result = audit_wheel(args.wheel, args.stage)
    else: result = build(args.stage, args.output, args.command)
    print(json.dumps(result, sort_keys=True))
