"""Packaging invariants use fabricated file payloads, never load a fake library."""
import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import struct
import stat
import shutil
import tempfile
import tarfile
import unittest
import zipfile

from tools import rust_python_package as package

ROOT = Path(__file__).resolve().parents[1]
CHECKS = package.backend(ROOT / 'bindings/python')


def license_files():
    root = ROOT / 'packaging/native/licenses'
    return {'sigma/_licenses/' + path.relative_to(root).as_posix(): path.read_bytes()
        for path in root.rglob('*') if path.is_file()}


def install_licenses(stage):
    shutil.copytree(ROOT / 'packaging/native/licenses', stage / 'sigma/_licenses')


def native_artifacts(root):
    root.mkdir()
    header = bytearray(64); header[:6] = b'\x7fELF\x02\x01'
    struct.pack_into('<H', header, 18, 62)
    for name in CHECKS.PAYLOAD: (root / name).write_bytes(header + name.encode())
    manifest = {'schema': 'sigma-native-development-artifacts-v1',
        'source_clean': False, 'formal_acceptance': False, 'source_commit': 'development',
        'files': {name: CHECKS.identity(root / name) for name in CHECKS.PAYLOAD}}
    CHECKS.write_json(root / 'manifest.json', manifest)
    return manifest


def wheel(path, *, extra=None, pure=False, bad_record=False, native_extra=b'', native_elf=True, symlink=False, missing_license=False):
    metadata = 'sigma_framework-3.0.0a1.dist-info/'
    files = {'sigma/__init__.py': b'', 'sigma/cli.py': b'def main(): pass\n',
        metadata + 'WHEEL': ('Wheel-Version: 1.0\nRoot-Is-Purelib: '
            + ('true' if pure else 'false') + '\nTag: py3-none-linux_x86_64\n').encode(),
        metadata + 'METADATA': b'Metadata-Version: 2.1\nName: sigma-framework\nVersion: 3.0.0a1\nRequires-Python: >=3.10\n',
        metadata + 'entry_points.txt': b'[console_scripts]\nsigmahash = sigma.cli:main\n'}
    files.update(license_files())
    if missing_license: del files['sigma/_licenses/NOTICE']
    license_manifest = files['sigma/_licenses/manifest.json']
    payload = {'schema': 'sigma-python-native-payload-v1', 'files': {},
        'platform_tag': 'linux_x86_64', 'package_version': '3.0.0a1', 'abi': 1 << 16,
        'source_clean': False, 'formal_acceptance': False,
        'licenses': {'bytes': len(license_manifest), 'sha256': hashlib.sha256(license_manifest).hexdigest()}}
    for name in CHECKS.PAYLOAD:
        header = bytearray(64); header[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<H', header, 18, 62)
        data = (bytes(header) if native_elf else b'') + name.encode() + native_extra
        files['sigma/_lib/' + name] = data
        payload['files'][name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    files['sigma/_lib/artifacts.json'] = json.dumps(payload).encode()
    files.update(extra or {})
    rows = []
    for name, data in files.items():
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()
        rows.append((name, 'sha256=' + digest, str(len(data))))
    if bad_record: rows[0] = (rows[0][0], '', '')
    rows.append((metadata + 'RECORD', '', ''))
    buffer = io.StringIO(); csv.writer(buffer).writerows(rows)
    files[metadata + 'RECORD'] = buffer.getvalue().encode()
    with zipfile.ZipFile(path, 'w') as archive:
        for name, data in files.items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o100755 if name.endswith(('/sigma-worker', '/sigma')) else 0o100644) << 16
            if symlink and name == 'sigma/__init__.py':
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(info, data)
    return files


def sdist(path, stage, *, extra=None, changed=None, link=False):
    inventory = json.loads((stage / '_python_sources.json').read_text())
    native = json.loads((stage / '_native_sources.json').read_text())
    files = {name: (stage / name).read_bytes() for name in inventory}
    files.update({'native_sources/' + name: (stage / 'native_sources' / name).read_bytes() for name in native})
    for name in ('_python_sources.json', '_native_sources.json'):
        files[name] = (stage / name).read_bytes()
    files['PKG-INFO'] = b'Metadata-Version: 2.1\nName: sigma-framework\nVersion: 3.0.0a1\nRequires-Python: >=3.10\n'
    files['setup.cfg'] = b''
    for name in ('PKG-INFO', 'SOURCES.txt', 'dependency_links.txt', 'entry_points.txt', 'top_level.txt'):
        files['sigma_framework.egg-info/' + name] = b''
    files.update(extra or {}); files.update(changed or {})
    with tarfile.open(path, 'w:gz') as archive:
        for name, data in files.items():
            member = tarfile.TarInfo('sigma-framework-3.0.0a1/' + name); member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
        if link:
            member = tarfile.TarInfo('sigma-framework-3.0.0a1/linked')
            member.type = tarfile.SYMTYPE; member.linkname = 'sigma/__init__.py'
            archive.addfile(member)


class PackageTests(unittest.TestCase):
    def test_native_payload_requires_manifest_hashes_and_exact_inventory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); artifacts = root / 'artifacts'; native_artifacts(artifacts)
            stage = root / 'stage'
            install_licenses(stage)
            payload = CHECKS.prepare_native(artifacts, stage)
            self.assertFalse(payload['source_clean']); self.assertFalse(payload['formal_acceptance'])
            self.assertTrue((stage / 'sigma/_lib/sigma-worker').stat().st_mode & 0o111)
            CHECKS.validate_native(stage)
            manifest_path = stage / 'sigma/_lib/artifacts.json'
            CHECKS.write_json(manifest_path, dict(payload, formal_acceptance=True))
            with self.assertRaises(RuntimeError): CHECKS.validate_native(stage)
            CHECKS.write_json(manifest_path, payload)
            with self.assertRaises(RuntimeError): CHECKS.prepare_native(artifacts, stage)
            library = stage / 'sigma/_lib/libsigma.so'
            library.write_bytes(library.read_bytes() + b'mutation')
            with self.assertRaisesRegex(RuntimeError, 'inventory'): CHECKS.validate_native(stage)

    def test_missing_library_fails_without_building_or_loading(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(RuntimeError, 'never runs Cargo'):
                CHECKS.validate_native(Path(temporary))

    def test_staging_is_positive_and_failed_stage_rolls_back(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); artifacts = root / 'artifacts'; native_artifacts(artifacts)
            stage = root / 'stage'
            receipt = package.stage(stage, artifacts)
            self.assertFalse(receipt['native_payload']['source_clean'])
            names = {path.relative_to(stage).as_posix() for path in stage.rglob('*') if path.is_file()}
            self.assertNotIn('sigma/crypto/primitives.py', receipt['native_sources'])
            self.assertFalse(any(name.startswith(('conformance/', 'experiments/', 'reference/')) for name in names))
            self.assertFalse((stage / 'sigma/_lib/libsigma.a').exists())
            self.assertTrue((stage / 'native_sources/crates/sigma-core/examples/conformance.rs').exists())
            self.assertTrue((stage / 'sigma/_licenses/rust-std/COPYRIGHT-library.html').exists())
            self.assertEqual(CHECKS.validate_licenses(stage)['dependency_selection']['linux_registry_packages'], 27)
            CHECKS.validate_sources(stage); CHECKS.validate_sources(stage, native=True)
            sentinel = stage / 'sentinel'; sentinel.write_text('keep')
            with self.assertRaises(FileExistsError): package.stage(stage, artifacts)
            self.assertEqual(sentinel.read_text(), 'keep')
            (artifacts / 'sigma-worker').write_bytes(b'changed')
            with self.assertRaises(RuntimeError): package.stage(root / 'broken', artifacts)
            self.assertFalse((root / 'broken').exists())
            self.assertEqual(list(root.glob('broken.partial-*')), [])

    def test_wheel_inventory_metadata_record_and_executable_modes(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sigma_framework-3.0.0a1-py3-none-linux_x86_64.whl'
            wheel(path)
            self.assertEqual(package.audit_wheel(path)['status'], 'ok')
            for arguments in ({'pure': True}, {'bad_record': True},
                    {'extra': {'experiments/private.py': b''}}, {'extra': {'../outside': b''}},
                    {'extra': {'sigma/_lib/libunexpected.so': b''}}, {'missing_license': True},
                    {'extra': {'sigma/_licenses/NOTICE': b'changed copyright text'}}):
                with self.subTest(arguments=arguments):
                    wheel(path, **arguments)
                    with self.assertRaises(RuntimeError): package.audit_wheel(path)

    def test_sdist_contains_frozen_build_inputs_without_binary_or_research_payloads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); stage = root / 'stage'
            package.stage(stage)
            path = root / 'sigma-framework-3.0.0a1.tar.gz'
            sdist(path, stage)
            result = package.audit_sdist(path, stage)
            self.assertEqual(result['native_binaries'], 0)
            self.assertGreater(result['native_sources'], 50)
            for arguments in ({'extra': {'experiments/corpus.json': b'{}'}},
                    {'extra': {'sigma/_lib/libsigma.so': b'ELF'}},
                    {'changed': {'native_sources/Cargo.toml': b'changed'}},
                    {'changed': {'sigma/_licenses/NOTICE': b'changed notice'}}, {'link': True}):
                with self.subTest(arguments=arguments):
                    sdist(path, stage, **arguments)
                    with self.assertRaises(RuntimeError): package.audit_sdist(path, stage)

    def test_payload_symlinks_and_wrong_architecture_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); artifacts = root / 'artifacts'; manifest = native_artifacts(artifacts)
            worker = artifacts / 'sigma-worker'; copy = artifacts / 'worker-real'
            worker.rename(copy); worker.symlink_to(copy)
            with self.assertRaises(RuntimeError): CHECKS.prepare_native(artifacts, root / 'symlink')
            worker.unlink(); copy.rename(worker)
            worker.write_bytes(b'not an ELF payload')
            manifest['files']['sigma-worker'] = CHECKS.identity(worker)
            CHECKS.write_json(artifacts / 'manifest.json', manifest)
            with self.assertRaisesRegex(RuntimeError, 'ELF64'): CHECKS.prepare_native(artifacts, root / 'wrong')

    def test_inventory_rejects_symlink_ancestors_and_noncanonical_names(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); outside = root / 'outside'; outside.mkdir()
            (outside / 'value').write_bytes(b'original')
            inventory_root = root / 'inventory'; inventory_root.mkdir()
            (inventory_root / 'parent').symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(RuntimeError, 'symlink'):
                CHECKS.verify_files(inventory_root, {'parent/value': CHECKS.identity(outside / 'value')})
            (inventory_root / 'parent').unlink(); (inventory_root / 'parent').mkdir()
            (inventory_root / 'parent/value').write_bytes(b'original')
            for name in ('parent//value', 'parent/./value', './parent/value'):
                with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, 'inventory path'):
                    CHECKS.verify_files(inventory_root, {name: CHECKS.identity(outside / 'value')})
            artifacts = root / 'artifacts'; native_artifacts(artifacts)
            destination = root / 'stage'; destination.mkdir()
            (destination / 'sigma').symlink_to(outside, target_is_directory=True)
            with self.assertRaisesRegex(RuntimeError, 'symlink'):
                CHECKS.prepare_native(artifacts, destination)
            self.assertFalse((outside / '_lib').exists())

    def test_wheel_rejects_symlink_types_noncanonical_paths_and_non_elf_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'sigma_framework-3.0.0a1-py3-none-linux_x86_64.whl'
            for arguments in ({'symlink': True}, {'native_elf': False},
                    {'extra': {'sigma//shadow.py': b''}}, {'extra': {'sigma/./shadow.py': b''}}):
                with self.subTest(arguments=arguments):
                    wheel(path, **arguments)
                    with self.assertRaises(RuntimeError):
                        package.audit_wheel(path)

    def test_wheel_native_payload_is_anchored_to_the_prepared_stage(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); path = root / 'sigma_framework-3.0.0a1-py3-none-linux_x86_64.whl'
            files = wheel(path); stage = root / 'stage'; stage.mkdir()
            for name, data in files.items():
                if name.startswith('sigma/'):
                    destination = stage / name; destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(data)
            CHECKS.write_json(stage / '_python_sources.json', {name: CHECKS.identity(stage / name)
                for name in files if name.startswith('sigma/') and (name.endswith('.py') or name.startswith('sigma/_licenses/'))})
            self.assertEqual(package.audit_wheel(path, stage)['status'], 'ok')
            # The replacement is still ELF and all its internal hashes/RECORD
            # entries are self-consistent. The independent stage is unchanged.
            wheel(path, native_extra=b'different-build')
            self.assertEqual(package.audit_wheel(path)['status'], 'ok')
            with self.assertRaisesRegex(RuntimeError, 'prepared stage'):
                package.audit_wheel(path, stage)
            changed = json.loads(files['sigma/_lib/artifacts.json'])
            changed['source_commit'] = 'another-commit'
            wheel(path, extra={'sigma/_lib/artifacts.json': json.dumps(changed).encode()})
            with self.assertRaisesRegex(RuntimeError, 'prepared stage'):
                package.audit_wheel(path, stage)

    def test_license_bundle_covers_linux_and_rejects_pending_or_wrong_lock(self):
        files = {name.removeprefix('sigma/_licenses/'): data for name, data in license_files().items()}
        manifest = CHECKS.validate_license_data(files, cargo_lock=(ROOT / 'Cargo.lock').read_bytes())
        self.assertEqual(sum(item['linux_active'] for item in manifest['packages']), 27)
        self.assertEqual(len(manifest['pending_outside_linux']), 9)
        self.assertTrue(all(not item['linux_active'] for item in manifest['packages'] if item['status'] == 'PENDIENTE'))
        with self.assertRaisesRegex(RuntimeError, 'Cargo.lock'):
            CHECKS.validate_license_data(files, cargo_lock=b'another dependency lock')
        active = next(item for item in manifest['packages'] if item['linux_active'])
        active['status'] = 'PENDIENTE'
        with self.assertRaisesRegex(RuntimeError, 'pending'):
            CHECKS.validate_license_data(dict(files, **{'manifest.json': json.dumps(manifest).encode()}))


if __name__ == '__main__':
    unittest.main()
