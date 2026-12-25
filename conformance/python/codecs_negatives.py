"""Read sealed functional fixtures and validate the installed Python package."""
import ast
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback

ROOT = Path(sys.argv[1]).resolve()
DEST = Path(sys.argv[2]).resolve()
STAGE = Path(sys.argv[3]).resolve()
EXPECTED_LIBRARY = '83a1b69c1156bc89bd4b9a9f0598ba06639b84ed2313cbf8da996b66ec79be82'
DEST.mkdir(exist_ok=False)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'))


def identity(path):
    raw = path.read_bytes()
    return {'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}


def load_manifest(folder):
    manifest = json.loads((folder / 'manifest.json').read_text())
    assert manifest['candidate_executed'] is False
    assert manifest['installed_reference'] is True
    return manifest


class Frames:
    def __init__(self, path):
        self.raw, self.offset = path.read_bytes(), 0

    def take(self, n):
        assert 0 <= n <= len(self.raw) - self.offset, 'truncated sealed input'
        result = self.raw[self.offset:self.offset+n]
        self.offset += n
        return result

    def number(self, n):
        return int.from_bytes(self.take(n), 'big')

    def frame(self):
        return self.take(self.number(4))

    def done(self):
        assert self.offset == len(self.raw), 'trailing sealed input'


def negatives(folder, manifest):
    data = Frames(folder / 'cases.bin')
    assert data.take(8) == b'SIGOUT2\0' and data.number(2) == 3
    results, ids = [], []
    for _ in range(3):
        suite = data.number(2)
        context, message, digest, binding, explicit = (data.frame() for _ in range(5))
        assert data.number(2) == 12
        structural = []
        for _ in range(12):
            case_id, wire = data.frame().decode('ascii'), data.frame()
            structural.append((case_id, wire)); ids.append(case_id)
        assert data.number(2) == 4
        full = []
        for _ in range(4):
            case_id = data.frame().decode('ascii')
            full.append((case_id, data.frame(), data.frame(), data.frame()))
            ids.append(case_id)
        results.append(dict(suite=suite, context=context, message=message, digest=digest,
                            binding=binding, explicit=explicit, structural=structural, full=full))
    data.done()
    assert ids == manifest['cases'] and len(ids) == len(set(ids)) == 48
    return results


def explicits(folder, manifest):
    data = Frames(folder / 'cases.bin')
    assert data.take(8) == b'SIGEXP2\0' and data.number(2) == 3
    results, ids = [], []
    for _ in range(3):
        suite = data.number(2)
        context, message, audit = (data.frame() for _ in range(3))
        assert data.number(2) == 14
        cases = []
        for _ in range(14):
            case_id, wire = data.frame().decode('ascii'), data.frame()
            cases.append((case_id, wire)); ids.append(case_id)
        results.append(dict(suite=suite, context=context, message=message, audit=audit, cases=cases))
    data.done()
    assert ids == manifest['cases'] and len(ids) == len(set(ids)) == 42
    return results


def first_difference(expected, actual):
    for offset, (left, right) in enumerate(zip(expected, actual)):
        if left != right:
            return {'offset': offset, 'expected': left, 'actual': right,
                    'expected_length': len(expected), 'actual_length': len(actual)}
    if len(expected) != len(actual):
        return {'offset': min(len(expected), len(actual)), 'expected_length': len(expected),
                'actual_length': len(actual)}
    return None


import sigma
from sigma import _native
from sigma.api import hash_bytes, verify, verify_structure
from sigma.binding.types import PersistentBinding, TrajectoryWindow
from sigma.binding.history import HistoryCommitment
from sigma.layout.history import HistoryLayoutPlan
from sigma.outputs.digest import Digest, ExplicitAuditEvidence, verify_explicit_full
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError

package = Path(sigma.__file__).resolve().parent
python_files = sorted(package.rglob('*.py'))
assert len(python_files) == 43
assert package.is_relative_to(Path(sys.prefix).resolve()), 'package did not come from selected environment'
stage_files = sorted((STAGE / 'sigma').rglob('*.py'))
assert len(stage_files) == 43
for path in python_files:
    assert identity(path) == identity(STAGE / 'sigma' / path.relative_to(package)), 'installed Python source differs from staged wheel'
library = Path(_native.LIBRARY_PATH)
worker = package / '_lib' / 'sigma-worker'
assert identity(library)['sha256'] == EXPECTED_LIBRARY
assert _native.lib.sigma_v1_abi() == _native.lib.sigma_py_v1_abi() == 1 << 16
assert os.environ.get('PATH') == '' and Path.cwd() == DEST.parent / 'empty'

folders = {name: ROOT / 'conformance' / (name + '-fixtures') for name in ('codec', 'negative', 'explicit')}
manifests = {name: load_manifest(folder) for name, folder in folders.items()}
assert manifests['codec']['schema'] == 'sigma-conformance-codec-manifest-v1'
assert manifests['negative']['schema'] == 'sigma-original-negative-inputs-v1'
assert manifests['explicit']['schema'] == 'sigma-explicit-negative-inputs-v1'
assert identity(folders['codec'] / 'cases.jsonl') == manifests['codec']['files']['cases.jsonl']
for name in ('negative', 'explicit'):
    assert identity(folders[name] / 'cases.bin') == {key: manifests[name][key] for key in ('bytes', 'sha256')}
for path, digest in manifests['codec']['source_sha256'].items():
    assert identity(ROOT / path)['sha256'] == digest, 'sealed source anchor changed: ' + path
for path, digest in manifests['codec']['anchors_sha256'].items():
    assert identity(ROOT / path)['sha256'] == digest
assert identity(ROOT / 'conformance/generate_codec_cases.py')['sha256'] == manifests['codec']['generator_sha256']
assert identity(ROOT / 'conformance/generate_outputs.py')['sha256'] == manifests['negative']['generator_sha256']
assert identity(ROOT / 'conformance/generate_explicit.py')['sha256'] == manifests['explicit']['generator_sha256']
assert identity(ROOT / 'experiments/conformity.py')['sha256'] == manifests['negative']['original_source_sha256']
assert identity(ROOT / 'conformance/fixtures/manifest.json')['sha256'] == manifests['negative']['parent_manifest_sha256']
assert identity(folders['negative'] / 'cases.bin')['sha256'] == manifests['explicit']['parent_sha256']

custody_paths = [Path(__file__).resolve(), *python_files, library, worker,
                 STAGE / '_python_sources.json', STAGE / '_native_sources.json',
                 *(ROOT / path for path in manifests['codec']['source_sha256']),
                 ROOT / 'conformance/generate_codec_cases.py', ROOT / 'conformance/generate_outputs.py',
                 ROOT / 'conformance/generate_explicit.py',
                 *(folder / filename for name, folder in folders.items()
                   for filename in ('manifest.json', 'cases.jsonl' if name == 'codec' else 'cases.bin'))]
before = {str(path): identity(path) for path in custody_paths}
(DEST / 'custody-before.json').write_text(json.dumps(before, indent=2, sort_keys=True) + '\n')
parsers = {'context': Context.from_bytes, 'binding': PersistentBinding.from_bytes,
           'history': HistoryCommitment.from_bytes, 'layout-plan': HistoryLayoutPlan.from_bytes,
           'window': TrajectoryWindow.from_bytes, 'digest': Digest.from_bytes}
counts = {'codec': 0, 'codec_accepted': 0, 'codec_rejected': 0, 'negative_syntax': 0,
          'negative_verification': 0, 'explicit_rejected': 0, 'positive': 0}
current = 'start'
failed = None
rows = (DEST / 'rows.jsonl').open('x')


def record(row):
    rows.write(canonical(row) + '\n'); rows.flush()


def same_bytes(case_id, expected, actual):
    difference = first_difference(expected, actual)
    row = {'case_id': case_id, 'expected_sha256': hashlib.sha256(expected).hexdigest(),
           'actual_sha256': hashlib.sha256(actual).hexdigest(), 'difference': difference}
    record(row)
    assert difference is None, canonical(row)
    counts['positive'] += 1


try:
    ids, by_cell = [], {}
    with (folders['codec'] / 'cases.jsonl').open() as source:
        for index, line in enumerate(source):
            case = json.loads(line); current = case['case_id']
            assert case['schema'] == 'sigma-conformance-codec-fixture-v1' and case['index'] == index % 256
            ids.append(current)
            wire = bytes.fromhex(case['input_hex'])
            assert hashlib.sha256(wire).hexdigest() == case['input_sha256']
            exception, encoded = None, None
            try:
                value = parsers[case['parser']](wire)
                encoded = value.to_bytes()
            except DecodeError as error:
                exception = {'type': type(error).__name__, 'message': str(error)}
            accepted = exception is None
            difference = None
            if accepted and case['expected']['accepted']:
                difference = first_difference(bytes.fromhex(case['expected']['canonical_hex']), encoded)
            row = {'case_id': current, 'index': index, 'parser': case['parser'],
                   'mutation_class': case['mutation_class'], 'expected_accepted': case['expected']['accepted'],
                   'accepted': accepted, 'input_sha256': case['input_sha256'],
                   'canonical_hex': encoded.hex() if accepted else None,
                   'exception': exception, 'difference': difference}
            record(row)
            assert accepted is case['expected']['accepted'] and difference is None, canonical(row)
            counts['codec'] += 1
            counts['codec_accepted' if accepted else 'codec_rejected'] += 1
            cell = by_cell.setdefault((case['parser'], case['mutation_class']), {'accepted': 0, 'trials': 0})
            cell['trials'] += 1; cell['accepted'] += int(accepted)
    assert len(set(ids)) == len(ids) == manifests['codec']['cases'] == 12288
    assert counts['codec_accepted'] == manifests['codec']['accepted'] == 820
    assert counts['codec_rejected'] == manifests['codec']['rejected'] == 11468
    assert hashlib.sha256(('\n'.join(ids) + '\n').encode()).hexdigest() == manifests['codec']['case_ids_sha256']
    for cell in manifests['codec']['cells']:
        assert by_cell[cell['parser'], cell['class']] == {key: cell[key] for key in ('accepted', 'trials')}

    suites = negatives(folders['negative'], manifests['negative'])
    audits = explicits(folders['explicit'], manifests['explicit'])
    assert [row['suite'] for row in suites] == [0x0321, 0x0323, 0x0324]
    assert [row['suite'] for row in audits] == [0x0321, 0x0323, 0x0324]
    for fixture, audit in zip(suites, audits):
        label = f"{fixture['suite']:04x}"
        context = Context.from_bytes(fixture['context'])
        digest = Digest.from_bytes(fixture['digest'])
        binding = PersistentBinding.from_bytes(fixture['binding'])
        explicit = ExplicitAuditEvidence.from_bytes(fixture['explicit'])
        assert int(context.suite_id) == fixture['suite'] and digest.context == context
        assert explicit.digest == digest and explicit.binding == binding
        assert (audit['context'], audit['message'], audit['audit']) == (fixture['context'], fixture['message'], fixture['explicit'])
        for name, original, value in (('context', fixture['context'], context), ('digest', fixture['digest'], digest),
                                      ('binding', fixture['binding'], binding), ('explicit', fixture['explicit'], explicit)):
            current = f'positive/{label}/{name}'
            same_bytes(current, original, value.to_bytes())
        current = f'positive/{label}/hash_bytes'
        same_bytes(current, fixture['digest'], hash_bytes(fixture['message'], context).to_bytes())
        structure = verify_structure(fixture['digest'])
        assert structure.structure_valid is True and structure.message_binding_verified is False
        assert structure.evidence == digest
        for name, verdict in (('verify', verify(fixture['message'], digest, expected_context=context)),
                              ('verify_explicit_full', verify_explicit_full(BytesSource(fixture['message']), explicit, expected_context=context))):
            current = f'positive/{label}/{name}'
            record({'case_id': current, 'expected_verdict': True, 'verdict': verdict})
            assert verdict is True
            counts['positive'] += 1
        for current, wire in fixture['structural']:
            exception = None
            try:
                Digest.from_bytes(wire)
            except DecodeError as error:
                exception = {'type': type(error).__name__, 'message': str(error)}
            record({'case_id': current, 'accepted': exception is None, 'expected_accepted': False, 'exception': exception})
            assert exception is not None, current
            counts['negative_syntax'] += 1
        for current, message, wire, expected_context in fixture['full']:
            parsed = Digest.from_bytes(wire)
            verdict = verify(message, parsed, expected_context=Context.from_bytes(expected_context))
            record({'case_id': current, 'decode_accepted': True, 'verdict': verdict, 'expected_verdict': False})
            assert verdict is False, current
            counts['negative_verification'] += 1
        for current, wire in audit['cases']:
            exception = None
            try:
                ExplicitAuditEvidence.from_bytes(wire)
            except DecodeError as error:
                exception = {'type': type(error).__name__, 'message': str(error)}
            record({'case_id': current, 'accepted': exception is None, 'expected_accepted': False, 'exception': exception})
            assert exception is not None, current
            counts['explicit_rejected'] += 1
    assert counts == {'codec': 12288, 'codec_accepted': 820, 'codec_rejected': 11468,
                      'negative_syntax': 36, 'negative_verification': 12, 'explicit_rejected': 42, 'positive': 21}
except BaseException as error:
    failed = {'case_id': current, 'type': type(error).__name__, 'message': str(error), 'traceback': traceback.format_exc()}
    (DEST / 'first-failure.json').write_text(json.dumps(failed, indent=2, sort_keys=True) + '\n')
    traceback.print_exc()
finally:
    rows.close()
    after = {str(path): identity(path) for path in custody_paths}
    (DEST / 'custody-after.json').write_text(json.dumps(after, indent=2, sort_keys=True) + '\n')
    changed = [path for path in before if before[path] != after[path]]
    result = {'schema': 'sigma-installed-python-codec-negative-validation-v1',
              'success': failed is None and not changed, 'python': sys.version, 'executable': sys.executable,
              'package': str(package), 'library': str(library), 'worker': str(worker),
              'library_identity': identity(library), 'python_source_count': len(python_files),
              'installed_python_sources_match_wheel_stage': True,
              'working_tree_source_differences': [
                  {'path': str(path.relative_to(package)), 'installed': identity(path),
                   'working_tree': identity(ROOT / 'bindings/python/sigma' / path.relative_to(package)),
                   'python_ast_equivalent': ast.dump(ast.parse(path.read_text())) == ast.dump(ast.parse(
                       (ROOT / 'bindings/python/sigma' / path.relative_to(package)).read_text()))}
                  for path in python_files if identity(path) != identity(ROOT / 'bindings/python/sigma' / path.relative_to(package))],
              'counts': counts, 'changed_custody_paths': changed, 'first_failure': failed,
              'rows': identity(DEST / 'rows.jsonl'), 'scientific_acquisition': False,
              'expected_values': 'Only sealed fixture bytes and verdicts; no generator or study execution',
              'isolation': {'isolated_flag': sys.flags.isolated, 'cwd': str(Path.cwd()), 'PATH': os.environ['PATH']},
              'loaded_sigma_modules': {name: str(Path(module.__file__).resolve()) for name, module in sys.modules.items()
                                       if (name == 'sigma' or name.startswith('sigma.')) and getattr(module, '__file__', None)}}
    (DEST / 'receipt.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    print(canonical(result))
sys.exit(0 if result['success'] else 1)
