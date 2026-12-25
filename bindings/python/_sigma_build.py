"""PEP 517 packaging of explicitly prepared native artifacts; never compiles."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import re
import shutil
import struct

ROOT = Path(__file__).resolve().parent
PLATFORM_TAG = 'linux_x86_64'
PAYLOAD = ('libsigma.so', 'sigma-worker')
PACKAGE_VERSION = '3.0.0a1'
LICENSE_DIRECTORY = 'sigma/_licenses'


def identity(path):
    hasher, length = hashlib.sha256(), 0
    with Path(path).open('rb') as source:
        for chunk in iter(lambda: source.read(1 << 20), b''):
            length += len(chunk); hasher.update(chunk)
    return {'bytes': length, 'sha256': hasher.hexdigest()}


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def no_symlink_components(path):
    path = Path(path).absolute()
    for component in (path, *path.parents):
        if component.is_symlink():
            raise RuntimeError(f'required regular path contains a symlink: {component.name}')
    return path


def regular(path):
    path = no_symlink_components(path)
    if not path.is_file():
        raise RuntimeError(f'required regular file is missing: {path.name}')
    return path


def verify_files(root, files):
    root = Path(root)
    for name, expected in files.items():
        relative = Path(name)
        if (relative.is_absolute() or '..' in relative.parts or '\\' in name
                or not relative.parts or relative.as_posix() != name):
            raise RuntimeError('invalid native/source inventory path')
        path = regular(root / relative)
        if identity(path) != expected:
            raise RuntimeError(f'file differs from authenticated inventory: {name}')


def verify_elf_header(header):
    if (len(header) != 64 or header[:6] != b'\x7fELF\x02\x01'
            or struct.unpack_from('<H', header, 18)[0] != 62):
        raise RuntimeError('native payload is not Linux ELF64 x86_64')


def verify_elf(path):
    with regular(path).open('rb') as source:
        verify_elf_header(source.read(64))


def validate_license_data(files, *, cargo_lock=None):
    """Validate complete notices, usable for both filesystems and archives."""
    if 'manifest.json' not in files:
        raise RuntimeError('missing native third-party license manifest')
    manifest = json.loads(files['manifest.json'])
    if (manifest.get('schema') != 'sigma-native-licenses-v1'
            or manifest.get('target') != 'x86_64-unknown-linux-gnu'
            or not isinstance(manifest.get('files'), dict)
            or set(files) != {*manifest['files'], 'manifest.json'}):
        raise RuntimeError('native license inventory differs')
    required = {'NOTICE', 'THIRD_PARTY_LICENSES.md', 'cargo-tree-linux.txt', 'rust-std/COPYRIGHT-library.html'}
    if not required <= set(manifest['files']):
        raise RuntimeError('required native copyright/license notices are missing')
    for name, expected in manifest['files'].items():
        relative = Path(name)
        if (relative.is_absolute() or '..' in relative.parts or '\\' in name
                or not relative.parts or relative.as_posix() != name):
            raise RuntimeError('invalid native license inventory path')
        data = files[name]
        if {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()} != expected:
            raise RuntimeError('native license text differs from inventory')
    packages = manifest.get('packages', [])
    selected = {(item['name'], item['version']) for item in packages if item['linux_active']}
    tree = set(re.findall(r'^([\w-]+) v([^\s]+)', files['cargo-tree-linux.txt'].decode(), re.MULTILINE))
    registry = {(item['name'], item['version']) for item in packages}
    if (not selected or selected != registry & tree
            or len(selected) != manifest['dependency_selection']['linux_registry_packages']):
        raise RuntimeError('native license dependency selection differs')
    for item in packages:
        texts = item['texts']
        if item['linux_active'] and (item['status'] != 'COPIADO' or not texts):
            raise RuntimeError('Linux dependency has pending license notices')
        if any(name not in files or not name.startswith(f"cargo/{item['name']}-{item['version']}/") for name in texts):
            raise RuntimeError('native dependency license text is missing')
    rust = manifest['rust_std']
    if rust['status'] != 'COPIADO' or not rust['texts'] or any(name not in files for name in rust['texts']):
        raise RuntimeError('Rust std license notices are missing')
    if cargo_lock is not None and manifest['cargo_lock'] != {
            'bytes': len(cargo_lock), 'sha256': hashlib.sha256(cargo_lock).hexdigest()}:
        raise RuntimeError('native license bundle belongs to another Cargo.lock')
    return manifest


def validate_license_directory(directory, *, cargo_lock=None):
    directory = no_symlink_components(directory)
    files = {path.relative_to(directory).as_posix(): regular(path).read_bytes()
        for path in directory.rglob('*') if not path.is_dir() or path.is_symlink()}
    return validate_license_data(files, cargo_lock=cargo_lock)


def validate_licenses(root=ROOT):
    root = Path(root)
    lock = root / 'native_sources/Cargo.lock'
    return validate_license_directory(root / LICENSE_DIRECTORY,
        cargo_lock=regular(lock).read_bytes() if lock.exists() else None)


def prepare_native(artifacts, root=ROOT):
    artifacts, root = no_symlink_components(artifacts), no_symlink_components(root)
    manifest_path = regular(artifacts / 'manifest.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('schema') != 'sigma-native-development-artifacts-v1':
        raise RuntimeError('unsupported native build manifest')
    if type(manifest.get('source_clean')) is not bool or type(manifest.get('formal_acceptance')) is not bool:
        raise RuntimeError('native build manifest must disclose source and acceptance state')
    if manifest['formal_acceptance']:
        raise RuntimeError('development artifact manifest cannot declare formal acceptance')
    files = {name: manifest['files'][name] for name in PAYLOAD}
    verify_files(artifacts, files)
    for name in files: verify_elf(artifacts / name)
    validate_licenses(root)
    destination = no_symlink_components(root / 'sigma/_lib')
    if destination.exists():
        raise RuntimeError('native payload already exists; use a fresh package stage')
    destination.mkdir(parents=True)
    try:
        for name in files:
            shutil.copyfile(artifacts / name, destination / name)
            (destination / name).chmod(0o644 if name.endswith('.so') else 0o755)
        payload = {'schema': 'sigma-python-native-payload-v1', 'platform_tag': PLATFORM_TAG,
            'package_version': PACKAGE_VERSION, 'abi': 1 << 16,
            'source_commit': manifest['source_commit'], 'source_clean': manifest['source_clean'],
            'formal_acceptance': manifest['formal_acceptance'], 'files': files,
            'build_manifest': identity(manifest_path),
            'licenses': identity(root / LICENSE_DIRECTORY / 'manifest.json')}
        write_json(destination / 'artifacts.json', payload)
        validate_native(root)
        verify_files(artifacts, files)
    except BaseException:
        shutil.rmtree(destination)
        raise
    return payload


def validate_native(root=ROOT):
    root = Path(root)
    path = root / 'sigma/_lib/artifacts.json'
    if not path.is_file():
        raise RuntimeError('Sigma native library is missing: prepare tested native artifacts explicitly; the build backend never runs Cargo')
    manifest = json.loads(regular(path).read_text(encoding='utf-8'))
    if (manifest.get('schema') != 'sigma-python-native-payload-v1'
            or manifest.get('platform_tag') != PLATFORM_TAG
            or manifest.get('package_version') != PACKAGE_VERSION or manifest.get('abi') != 1 << 16
            or set(manifest.get('files', {})) != set(PAYLOAD)
            or type(manifest.get('source_clean')) is not bool
            or manifest.get('formal_acceptance') is not False):
        raise RuntimeError('invalid native payload manifest or unsupported platform')
    directory = path.parent
    if {value.name for value in directory.iterdir()} != {*PAYLOAD, 'artifacts.json'}:
        raise RuntimeError('unlisted native payload file')
    verify_files(directory, manifest['files'])
    for name in PAYLOAD: verify_elf(directory / name)
    validate_licenses(root)
    if manifest.get('licenses') != identity(root / LICENSE_DIRECTORY / 'manifest.json'):
        raise RuntimeError('native license provenance differs from prepared payload')
    return manifest


def record_native(artifacts, root=ROOT):
    """Explicitly record a completed native build; never invoked by PEP 517."""
    artifacts, root = Path(artifacts).resolve(), Path(root).resolve()
    output = artifacts / 'manifest.json'
    if output.exists():
        raise FileExistsError('refusing to overwrite an existing native build manifest')
    validate_sources(root, native=True)
    for name in PAYLOAD: verify_elf(artifacts / name)
    library = ctypes.CDLL(str(artifacts / 'libsigma.so'))
    for name in ('sigma_v1_abi', 'sigma_py_v1_abi'):
        function = getattr(library, name); function.argtypes = []; function.restype = ctypes.c_uint32
        if function() != 1 << 16: raise RuntimeError('native ABI is incompatible')
    version = library.sigma_v1_version
    version.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    version.restype = ctypes.c_int32
    needed = ctypes.c_size_t()
    if version(None, 0, ctypes.byref(needed)) != 0 or not 1 <= needed.value <= 1024:
        raise RuntimeError('native package version is invalid')
    capacity = needed.value; buffer = (ctypes.c_uint8 * capacity)()
    if version(buffer, capacity, ctypes.byref(needed)) != 0 or needed.value != capacity:
        raise RuntimeError('native package version cannot be copied')
    if bytes(buffer) != b'3.0.0-alpha.1': raise RuntimeError('native package version is incompatible')
    sources = json.loads((root / '_native_sources.json').read_text(encoding='utf-8'))
    manifest = {'schema': 'sigma-native-development-artifacts-v1', 'source_commit': None,
        'source_clean': False, 'formal_acceptance': False,
        'sources': {name: item['sha256'] for name, item in sources.items()},
        'files': {name: identity(artifacts / name) for name in PAYLOAD},
        'provenance': 'Explicit source-distribution build; no Git commit or formal acceptance inferred.'}
    with output.open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, indent=2, sort_keys=True); stream.write('\n')
    return manifest


def validate_sources(root=ROOT, *, native=False):
    root = Path(root)
    path = root / ('_native_sources.json' if native else '_python_sources.json')
    if not path.is_file():
        raise RuntimeError('missing frozen source inventory; create an isolated package stage first')
    inventory = json.loads(regular(path).read_text(encoding='utf-8'))
    verify_files(root / 'native_sources' if native else root, inventory)
    validate_licenses(root)
    if not native:
        actual = {value.relative_to(root).as_posix() for value in (root / 'sigma').rglob('*.py')}
        expected = {name for name in inventory if name.startswith('sigma/') and name.endswith('.py')}
        if actual != expected:
            raise RuntimeError('Python module inventory changed')


def _backend():
    from setuptools import build_meta
    return build_meta


def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    validate_sources(); validate_native()
    result = _backend().build_wheel(wheel_directory, config_settings, metadata_directory)
    validate_sources(); validate_native()
    return result


def build_sdist(sdist_directory, config_settings=None):
    validate_sources(); validate_sources(native=True)
    result = _backend().build_sdist(sdist_directory, config_settings)
    validate_sources(); validate_sources(native=True)
    return result


def get_requires_for_build_wheel(config_settings=None):
    return _backend().get_requires_for_build_wheel(config_settings)


def get_requires_for_build_sdist(config_settings=None):
    return _backend().get_requires_for_build_sdist(config_settings)


def prepare_metadata_for_build_wheel(metadata_directory, config_settings=None):
    return _backend().prepare_metadata_for_build_wheel(metadata_directory, config_settings)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare-native', 'record-native'])
    parser.add_argument('--artifacts', type=Path, required=True)
    arguments = parser.parse_args()
    action = prepare_native if arguments.command == 'prepare-native' else record_native
    print(json.dumps(action(arguments.artifacts), sort_keys=True))
