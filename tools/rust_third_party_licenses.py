"""Conserve installed Cargo and Rust std notices; never downloads or compiles."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import tarfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]


def identity(data):
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def collect(registry, toolchain, tree_path, destination, root=ROOT):
    registry, toolchain, destination = map(Path, (registry, toolchain, destination))
    if destination.exists():
        raise FileExistsError('refusing to overwrite an existing notices bundle')
    lock_bytes = (root / 'Cargo.lock').read_bytes()
    lock = tomllib.loads(lock_bytes.decode())
    tree = Path(tree_path).read_text().replace(str(root), '<workspace>')
    active = set(re.findall(r'^([\w-]+) v([^\s]+)', tree, re.MULTILINE))
    packages, contents = [], {'cargo-tree-linux.txt': tree.encode()}
    for package in lock['package']:
        if not package.get('source', '').startswith('registry+'):
            continue
        name, version = package['name'], package['version']
        prefix = f'{name}-{version}'
        archive = registry / 'cache' / 'index.crates.io-1949cf8c6b5b557f' / (prefix + '.crate')
        source = registry / 'src' / 'index.crates.io-1949cf8c6b5b557f' / prefix
        entry = {'name': name, 'version': version, 'source': package['source'],
            'url': f'https://crates.io/crates/{name}/{version}',
            'cargo_checksum': package['checksum'], 'linux_active': (name, version) in active,
            'texts': [], 'license_expression': None, 'status': 'PENDIENTE'}
        if archive.is_file():
            if identity(archive.read_bytes())['sha256'] != package['checksum']:
                raise RuntimeError(f'cached archive differs from Cargo.lock: {prefix}')
            with tarfile.open(archive, 'r:gz') as stream:
                metadata = tomllib.loads(stream.extractfile(prefix + '/Cargo.toml').read().decode())
                entry['license_expression'] = metadata['package'].get('license')
                for member in stream:
                    relative = Path(member.name).relative_to(prefix)
                    if not member.isfile() or not re.match(r'(?i)^(?:unlicense|licen[cs]e|copying|copyright|notice)(?:[.\-_]|$)', relative.name):
                        continue
                    if relative.is_absolute() or '..' in relative.parts:
                        raise RuntimeError('invalid cached license path')
                    data = stream.extractfile(member).read()
                    if source.exists() and (source / relative).read_bytes() != data:
                        raise RuntimeError(f'installed license differs from verified archive: {prefix}/{relative}')
                    output = f'cargo/{prefix}/{relative.as_posix()}'
                    contents[output] = data; entry['texts'].append(output)
            if entry['texts']:
                entry['status'] = 'COPIADO'
                entry['local_origin'] = f'Cargo registry cache/{archive.parent.name}/{archive.name}'
        if entry['linux_active'] and entry['status'] != 'COPIADO':
            raise RuntimeError(f'Linux dependency lacks installed notices: {prefix}')
        packages.append(entry)
    known = {(p['name'], p['version']) for p in packages}
    selected_count = len(known & active)
    if not selected_count or not {('sigma-core', '3.0.0-alpha.1'), ('sigma-ffi', '3.0.0-alpha.1')} <= active:
        raise RuntimeError('unexpected Linux dependency inventory; review before regenerating')
    rust_doc = toolchain / 'share/doc/rust'
    rust_files = [rust_doc / 'COPYRIGHT-library.html', *sorted((rust_doc / 'licenses').glob('*.txt'))]
    if not rust_files[0].is_file() or len(rust_files) == 1:
        raise RuntimeError('Rust std installed copyright/license material is missing')
    rust_texts = []
    for path in rust_files:
        name = 'rust-std/' + path.relative_to(rust_doc).as_posix()
        contents[name] = path.read_bytes(); rust_texts.append(name)
    pending = [f"{p['name']} {p['version']}" for p in packages if p['status'] == 'PENDIENTE']
    contents['NOTICE'] = ("Sigma native distribution 3.0.0-alpha.1\n\n"
        "Scope: Linux x86_64 libsigma.so, libsigma.a, sigma and sigma-worker.\n"
        "The project's AGPL-3.0-or-later license is retained separately as LICENSE.\n"
        "Third-party copyright and license texts remain those of their authors.\n"
        "This bundle conserves existing texts; it does not relicense any component.\n\n"
        "THIRD_PARTY_LICENSES.md indexes the Cargo.lock packages, exact versions,\n"
        "upstream origins, and copied texts. manifest.json records their SHA256\n"
        "hashes and the exact Cargo.lock. cargo-tree-linux.txt records normal/build\n"
        "dependencies selected by Cargo for x86_64-unknown-linux-gnu, offline and\n"
        f"locked. All {selected_count} selected registry dependencies have copied notices.\n\n"
        "rust-std/COPYRIGHT-library.html is the complete, unchanged notice supplied\n"
        "with Rust 1.99.0's standard library. The installed license texts accompany\n"
        "it. This deliberately retains notices beyond the subset linked by Sigma.\n\n"
        "PENDIENTE: local texts are unavailable for the following locked packages,\n"
        "which Cargo excludes from this Linux normal/build dependency tree:\n"
        + ''.join('  - ' + item + '\n' for item in pending)
        + "These are not claimed covered for distributions targeting other platforms.\n"
        "System shared libraries are supplied by the operating system and are not\n"
        "copied into this payload.\n").encode()
    lines = ['# Third-party notices', '',
        'The exact copied texts and their SHA256 hashes are listed in `manifest.json`.',
        'Selection: Linux x86_64 normal/build Cargo dependencies; inactive locked',
        'packages are separately identified. No source or license was downloaded.', '',
        '| Package | Cargo license expression | Linux selection | Text status | Origin |',
        '| --- | --- | --- | --- | --- |']
    for entry in packages:
        lines.append(f"| {entry['name']} {entry['version']} | {entry['license_expression'] or 'PENDIENTE (not installed)'} | "
            f"{'selected' if entry['linux_active'] else 'excluded'} | {entry['status']} | {entry['url']} |")
        for name in entry['texts']:
            lines.append(f"\nText: [{name}]({name}) — SHA256 `{identity(contents[name])['sha256']}`.\n")
    lines.extend(['', '## Rust standard library', '',
        f'Installed toolchain: `{toolchain.name}`. Origin: the installed',
        '`share/doc/rust/COPYRIGHT-library.html` and `share/doc/rust/licenses/*.txt`.',
        'The notice includes its own complete component and copyright index.', ''])
    for name in rust_texts:
        lines.append(f"- [{name}]({name}) — SHA256 `{identity(contents[name])['sha256']}`.")
    contents['THIRD_PARTY_LICENSES.md'] = ('\n'.join(lines) + '\n').encode()
    manifest = {'schema': 'sigma-native-licenses-v1', 'target': 'x86_64-unknown-linux-gnu',
        'scope': ['libsigma.so', 'libsigma.a', 'sigma', 'sigma-worker'],
        'cargo_lock': identity(lock_bytes),
        'dependency_selection': {'command': 'cargo tree --locked --offline --workspace --target x86_64-unknown-linux-gnu -e normal,build --prefix none --format "{p} {l}"',
            'proof': 'cargo-tree-linux.txt', 'linux_registry_packages': selected_count},
        'rust_std': {'toolchain': toolchain.name, 'texts': rust_texts, 'status': 'COPIADO'},
        'packages': packages, 'pending_outside_linux': pending,
        'files': {name: identity(data) for name, data in sorted(contents.items())}}
    destination.mkdir(parents=True)
    try:
        for name, data in contents.items():
            path = destination / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
        (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2, sort_keys=True) + '\n')
    except BaseException:
        shutil.rmtree(destination)
        raise
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--registry', type=Path, required=True)
    parser.add_argument('--toolchain', type=Path, required=True)
    parser.add_argument('--tree', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    value = collect(args.registry, args.toolchain, args.tree, args.output)
    print(json.dumps({'status': 'ok', 'packages': len(value['packages']),
        'linux_registry_packages': value['dependency_selection']['linux_registry_packages'],
        'pending_outside_linux': value['pending_outside_linux'], 'files': len(value['files'])}))
