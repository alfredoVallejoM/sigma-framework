"""Exercise the C++ RAII and Go cgo wrappers against authenticated originals."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess

from conformance.driver import canonical, expected_outputs, verified_file
from conformance.generate import source_manifest
from conformance.native import materialize_input, selected_cases, sha256
from tools.rust_c_conformance import field_difference, parse_response, public_fields, run as common_run

ROOT = Path(__file__).resolve().parents[1]
PASSED_CONTRACTS = (
    'abi-version', 'context-roundtrip', 'inspect-roundtrip', 'observations', 'prepared',
    'verify', 'verify-wrong-message', 'explicit-roundtrip', 'source-copies', 'checkpoint',
    'owner-independent', 'concurrent-immutable',
)
ERROR_CONTRACTS = {
    'context-suite': 1, 'context-oversize': 1, 'context-decode': 2, 'bad-limits': 1,
    'bad-backend': 1, 'bad-observation': 1, 'nil-reader': 1, 'nil-replay': 1, 'nil-custom': 1,
    'inspect-unprepared': 6, 'inspect-no-trace': 6, 'bad-field': 1, 'bad-index': 13,
    'count-range': 13, 'capture-range': 13, 'reader-used': 6, 'callback-failure': 11,
    'callback-capacity': 11, 'replay-length': 5, 'replay-changed': 5, 'spool-limit': 3,
    'capture-limit': 3, 'cancel-before': 7, 'cancel-reader': 7, 'cancel-checkpoint': 7,
    'cancel-finalize': 7, 'hasher-consumed': 6, 'closed-owner': 6,
}


def negative_fixtures():
    folder = ROOT / 'conformance/negative-fixtures'
    manifest = json.loads((folder / 'manifest.json').read_text())
    raw = (folder / 'cases.bin').read_bytes()
    if (manifest.get('schema') != 'sigma-original-negative-inputs-v1'
            or manifest.get('candidate_executed') is not False
            or manifest.get('installed_reference') is not True
            or sha256(folder / 'cases.bin') != {'bytes': manifest['bytes'], 'sha256': manifest['sha256']}
            or sha256(ROOT / 'conformance/fixtures/manifest.json')['sha256'] != manifest['parent_manifest_sha256']
            or sha256(ROOT / 'experiments/conformity.py')['sha256'] != manifest['original_source_sha256']
            or sha256(ROOT / 'conformance/generate_outputs.py')['sha256'] != manifest['generator_sha256']):
        raise ValueError('original negative corpus authentication failed')
    offset = 0
    def take(n):
        nonlocal offset
        if n > len(raw) - offset: raise ValueError('truncated original negative corpus')
        value = raw[offset:offset + n]; offset += n; return value
    def number(n): return int.from_bytes(take(n), 'big')
    def frame(): return take(number(4))
    if take(8) != b'SIGOUT2\0' or number(2) != 3:
        raise ValueError('original negative corpus header differs')
    suites, ids = [], []
    for _ in range(3):
        suite = number(2)
        context, message, digest, binding, explicit = (frame() for _ in range(5))
        if number(2) != 12: raise ValueError('structural case set differs')
        structural = []
        for _ in range(12):
            case_id, wire = frame().decode('ascii'), frame()
            structural.append((case_id, wire)); ids.append(case_id)
        if number(2) != 4: raise ValueError('full-verification case set differs')
        full = []
        for _ in range(4):
            case_id, altered, wire, expected_context = frame().decode('ascii'), frame(), frame(), frame()
            full.append((case_id, altered, wire, expected_context)); ids.append(case_id)
        suites.append(dict(suite=suite, context=context, message=message, digest=digest,
            binding=binding, explicit=explicit, structural=structural, full=full))
    if offset != len(raw) or ids != manifest['cases'] or len(set(ids)) != 48:
        raise ValueError('original negative case identities differ')
    return manifest, suites


def expected_contracts(suite):
    values = {name: (0, 1) for name in PASSED_CONTRACTS}
    values.update({name: (status, 0) for name, status in ERROR_CONTRACTS.items()})
    if suite != 0x0321:
        values.update({'custom-incomplete': (8, 0), 'custom-failure': (11, 0), 'custom-duplicate': (8, 0)})
    return values


def contract_results(raw):
    values = {}
    for line in raw.decode('ascii').splitlines():
        parts = line.split(' ')
        if len(parts) != 4 or parts[0] != 'contract' or parts[1] in values:
            raise ValueError('malformed or duplicate wrapper contract response')
        values[parts[1]] = tuple(map(int, parts[2:]))
    return values


def run(clients, native, destination):
    destination = Path(destination).resolve(); destination.mkdir(parents=True, exist_ok=False)
    native = Path(native).resolve()
    native_manifest = json.loads((native / 'manifest.json').read_text())
    for name in ('libsigma.so', 'sigma-worker'):
        if sha256(native / name) != native_manifest['files'][name]:
            raise ValueError('native library/worker identity differs')
    manifest, cases = selected_cases(ROOT / 'conformance/fixtures/cases.jsonl', 'core', set())
    negative_manifest, negatives = negative_fixtures()
    original = source_manifest()
    custody = [Path(__file__), ROOT / 'tools/rust_c_conformance.py',
        ROOT / 'conformance/negative-fixtures/manifest.json', ROOT / 'conformance/negative-fixtures/cases.bin',
        native / 'manifest.json', native / 'libsigma.so', native / 'sigma-worker',
        ROOT / 'bindings/cpp/include/sigma.hpp', ROOT / 'conformance/cpp/producer.cpp',
        ROOT / 'bindings/go/go.mod', ROOT / 'bindings/go/sigma.go',
        *(ROOT / 'bindings/go/cmd/conformance' / name for name in ('main.go', 'helpers.c', 'helpers.h'))]
    identities = {str(path): sha256(path) for path in custody}
    clients = {name: Path(binary).resolve() for name, binary in clients.items()}
    identities.update({str(path): sha256(path) for path in clients.values()})
    if set(clients) != {'C++', 'Go'}: raise ValueError('both authentic wrapper clients are required')
    common = {}
    for client, binary in clients.items():
        common[client] = common_run(binary, destination / ('cpp-core' if client == 'C++' else 'go-core'),
                                    'core', client=client, custody=custody)
    inputs = destination / 'inputs'; inputs.mkdir()
    clean = destination / 'empty'; clean.mkdir()
    raw = destination / 'responses'; raw.mkdir()
    rows, completed, exported = [], [], {}
    current, difference = 'setup', None
    with (destination / 'supplemental-results.jsonl').open('x') as output:
        def command(client, case_id, arguments, borrowed=()):
            nonlocal current, difference
            current, difference = client + '/' + case_id, None
            before = {str(path): sha256(path) for path in borrowed}
            index = len(rows); stdout, stderr = raw / f'{index:04d}.stdout', raw / f'{index:04d}.stderr'
            argv = [str(clients[client]), *map(str, arguments)]
            with stdout.open('xb') as outgoing, stderr.open('xb') as errors:
                process = subprocess.run(argv, cwd=clean, env={'PATH':'', 'LANG':'C'}, stdout=outgoing, stderr=errors)
            row = dict(case_id=current, command=argv, status=process.returncode,
                       stdout=sha256(stdout), stderr=sha256(stderr), inputs=before)
            rows.append(row)
            # Preserve transport before any parser, status or byte comparison can fail.
            output.write(canonical(row) + '\n'); output.flush()
            if before != {str(path): sha256(path) for path in borrowed}:
                raise ValueError('wrapper changed a borrowed input')
            if process.returncode: raise ValueError('wrapper command failed; full streams preserved')
            if stdout.stat().st_size > 16 << 20: raise ValueError('wrapper exceeded bounded transport')
            return stdout.read_bytes()
        def compare(expected, actual):
            nonlocal difference
            difference = field_difference({(0,0,0):expected}, {(0,0,0):actual})
            if difference: raise ValueError('wrapper bytes differ; first offset preserved')
            completed.append(current)
        def write(name, data):
            path = inputs / name
            with path.open('xb') as stream: stream.write(data)
            return path
        try:
            for fixture in negatives:
                suite = fixture['suite']; label = f'{suite:04x}'
                context = write(label + '-context', fixture['context'])
                message = write(label + '-message', fixture['message'])
                digest = write(label + '-digest', fixture['digest'])
                explicit = write(label + '-explicit', fixture['explicit'])
                for client in clients:
                    for kind, path in ((1,digest),(2,explicit)):
                        compare(b'status 0\nwire ' + path.read_bytes().hex().encode() + b'\n',
                            command(client, f'positive/{label}/inspect/{kind}', ['--inspect',kind,path], (path,)))
                        compare(b'status 0\nmatch 1\n', command(client, f'positive/{label}/verify/{kind}',
                            ['--verify',context,message,kind,path], (context,message,path)))
                    # The engine receives only context and message, never expected evidence.
                    actual = command(client, f'producer/{label}/explicit', ['--evidence',context,message], (context,message))
                    compare(b'status 0\nwire ' + fixture['explicit'].hex().encode() + b'\n', actual)
                    exported[client,label] = write(('cpp' if client == 'C++' else 'go') + '-' + label + '-explicit', bytes.fromhex(actual.decode().splitlines()[1].split(' ')[1]))
                    actual = command(client, f'contracts/{label}', ['--contracts',context,message], (context,message))
                    wanted, observed = expected_contracts(suite), contract_results(actual)
                    if wanted != observed:
                        difference = {'reason':'wrapper-contracts', 'missing':sorted(wanted.keys()-observed.keys()),
                            'unexpected':sorted(observed.keys()-wanted.keys()), 'differing':{
                                name:{'expected':wanted[name],'actual':observed[name]}
                                for name in wanted.keys() & observed.keys() if wanted[name] != observed[name]}}
                        raise ValueError('wrapper contract differs')
                    completed.extend(current + '/' + name for name in wanted)
                for case_id, wire in fixture['structural']:
                    path = write(case_id.replace('/','-'), wire)
                    for client in clients:
                        compare(b'status 2\n',command(client,case_id,['--inspect',1,path],(path,)))
                for case_id, altered, wire, expected_context in fixture['full']:
                    prefix = case_id.replace('/','-')
                    changed = write(prefix + '-message',altered); evidence = write(prefix + '-wire',wire)
                    expected = write(prefix + '-context',expected_context)
                    for client in clients:
                        compare(b'status 0\nmatch 0\n',command(client,case_id,
                            ['--verify',expected,changed,1,evidence],(expected,changed,evidence)))
                        if case_id.endswith('/expected-context'):
                            compare(b'status 0\nmatch 0\n',command(client,case_id+'/no-source-io',
                                ['--verify-file',expected,clean/'absent-source',1,evidence],(expected,evidence)))
                for producer in clients:
                    path = exported[producer,label]
                    for consumer in clients:
                        compare(b'status 0\nwire '+fixture['explicit'].hex().encode()+b'\n',command(consumer,
                            f'interop/{label}/{producer}/inspect', ['--inspect',2,path],(path,)))
                        compare(b'status 0\nmatch 1\n',command(consumer,f'interop/{label}/{producer}/verify',
                            ['--verify',context,message,2,path],(context,message,path)))
            # Reuse an authenticated baseline input per suite for every applicable source/backend.
            for suite in (0x0321,0x0323,0x0324):
                current = f'route-setup/{suite:04x}'
                case = next(row for row in cases if row['case_class']=='engineering-independent-reference'
                    and row['input']['suite_id']==suite and row['input']['message']['size']==4097)
                expected = expected_outputs(ROOT/'conformance/fixtures',case,manifest)
                context = write(f'route-{suite:04x}-context',bytes.fromhex(case['input']['context_hex']))
                components = [write(f'route-{suite:04x}-{name}',bytes.fromhex(case['input'][name]))
                    for name in ('salt_hex','challenge_hex','application_context_hex')]
                message = materialize_input(case,ROOT/'conformance/fixtures',manifest,destination)
                routes = ['file','mmap','reader-4096','reader-65536','incremental-1','incremental-4096','incremental-1048576','replay']
                if suite!=0x0321: routes += ['serial','thread-2','thread-4','process-2','process-4']
                for client in clients:
                    compare(b'status 0\nwire '+context.read_bytes().hex().encode()+b'\n',command(client,
                        f'context-constructor/{suite:04x}', ['--context',suite,*components],components))
                    for route in routes:
                        actual=command(client,f'route/{suite:04x}/{route}',[context,message,route],(context,message))
                        info,direct,fields=parse_response(actual)
                        wanted=public_fields(expected,case,False); difference=field_difference(wanted,fields)
                        if difference: raise ValueError('wrapper operational fields differ')
                        if direct is not None or info!=(suite,expected['target_round'],expected['state_count'],case['input']['message']['size'],0):
                            raise ValueError('wrapper operational metadata differs')
                        completed.append(current)
            verified_file(ROOT/'conformance/fixtures','cases.jsonl',manifest)
            if source_manifest()!=original or any(sha256(Path(path))!=identity for path,identity in identities.items()):
                raise ValueError('wrapper run custody changed')
            negative_ids = {name: [case_id for case_id in completed if case_id.startswith(name+'/negative/') and not case_id.endswith('/no-source-io')] for name in clients}
            if any(len(ids)!=48 for ids in negative_ids.values()): raise ValueError('incomplete original wrapper rejection matrix')
            receipt={'schema':'sigma-wrapper-functional-run-v1','status':'ok','clients':list(clients),
                'identity':identities,'core':{name:{'cases':value['cases'],'results':value['results']} for name,value in common.items()},
                'original_negative_ids':negative_ids,'negative_manifest':sha256(ROOT/'conformance/negative-fixtures/manifest.json'),
                'supplemental_commands':len(rows),'supplemental_case_ids':completed,
                'supplemental_results':sha256(destination/'supplemental-results.jsonl'),
                'scope':'Actual RAII/cgo wrappers; 384 core cases each and all exposed public fields, exact original 48 negatives each, admitted digest/explicit codecs, cross-wrapper evidence, source/backend combinations, ownership, errors, callbacks, quotas, cancellation and permitted concurrent immutable handles. No own algorithm/fallback or new scientific campaign.'}
            (destination/'receipt.json').write_text(canonical(receipt)+'\n');return receipt
        except Exception as error:
            (destination/'first-diagnostic.json').write_text(canonical(dict(case_id=current,completed=completed,
                error=str(error),error_type=type(error).__name__,difference=difference,response_index=len(rows)-1))+'\n')
            raise


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cpp',type=Path,required=True);parser.add_argument('--go',type=Path,required=True)
    parser.add_argument('--native',type=Path,required=True);parser.add_argument('--run',type=Path,required=True)
    arguments=parser.parse_args()
    result=run({'C++':arguments.cpp,'Go':arguments.go},arguments.native,arguments.run)
    print(canonical({'status':result['status'],'core':{name:value['cases'] for name,value in result['core'].items()},
        'negative_cases':{name:len(ids) for name,ids in result['original_negative_ids'].items()},'supplemental_commands':result['supplemental_commands']}))
