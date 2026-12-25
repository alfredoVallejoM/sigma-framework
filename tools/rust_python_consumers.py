"""Check frozen consumer imports and existing canonical fixtures, without running studies."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.rust_python_package import audit_wheel
from tools.rust_python_signatures import authenticate_reference, capture, interpreter_identity


def direct_imports(tree):
    rows = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            rows.extend({'module': alias.name, 'names': []} for alias in node.names
                        if alias.name == 'sigma' or alias.name.startswith('sigma.'))
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module and (
                node.module == 'sigma' or node.module.startswith('sigma.')):
            rows.append({'module': node.module, 'names': [alias.name for alias in node.names]})
    return rows


def scan_source(source):
    tree = ast.parse(source)
    dynamic, unresolved, embedded = [], [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else (
                node.func.attr if isinstance(node.func, ast.Attribute) else None)
            if name in ('import_module', '__import__'):
                value = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
                if isinstance(value, str):
                    if value == 'sigma' or value.startswith('sigma.'):
                        dynamic.append(value)
                else:
                    unresolved.append({'line': node.lineno, 'function': name})
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and 'sigma' in node.value:
            try:
                embedded.extend(direct_imports(ast.parse(node.value)))
            except (SyntaxError, ValueError):
                pass
    return {'static_imports': direct_imports(tree), 'literal_dynamic_modules': dynamic,
            'parseable_embedded_string_imports': embedded, 'unresolved_dynamic_calls': unresolved}


def normalized(rows):
    return sorted((row['module'], tuple(sorted(row['names']))) for row in rows)


def consumers():
    inventory = {row['path']: row['sha256'] for row in map(json.loads,
        (ROOT / 'docs/rust/evidence/inventory.jsonl').read_text().splitlines())}
    frozen = json.loads((ROOT / 'docs/rust-implementation/python-bridge-gap-map.json').read_text())
    result, requests = [], []
    for row in frozen['observed_consumers']:
        path = ROOT / row['file']; raw = path.read_bytes(); digest = hashlib.sha256(raw).hexdigest()
        if digest != row['sha256'] or digest != inventory[row['file']]:
            raise ValueError(f"consumer differs from the frozen source: {row['file']}")
        scan = scan_source(raw.decode())
        for field in ('static_imports', 'parseable_embedded_string_imports'):
            if normalized(scan[field]) != normalized(row[field]):
                raise ValueError(f"consumer import inventory differs: {row['file']} {field}")
            requests.extend({'consumer': row['file'], 'scope': field, **item} for item in scan[field])
        if scan['literal_dynamic_modules'] != row['literal_dynamic_modules']:
            raise ValueError(f"consumer literal import inventory differs: {row['file']}")
        requests.extend({'consumer': row['file'], 'scope': 'literal_dynamic_modules',
                         'module': name, 'names': []} for name in scan['literal_dynamic_modules'])
        result.append({'file': row['file'], 'sha256': digest, **scan,
            'classification': 'functional Sigma dependency resolution only; study entry points are not invoked'})
    return result, requests


PROBE = r'''
import hashlib,importlib,importlib.util,inspect,json,pathlib,sys,unittest
request=json.loads(sys.argv[1])
import sigma
prefix=pathlib.Path(sys.prefix).resolve()
package=pathlib.Path(sigma.__file__).resolve().parent
assert package.is_relative_to(prefix), 'sigma did not import from the private installation'
assert not any(pathlib.Path(value).resolve()==pathlib.Path(request['checkout']).resolve() for value in sys.path)
observed=[]
for row in request['imports']:
    module=importlib.import_module(row['module'])
    assert pathlib.Path(module.__file__).resolve().is_relative_to(package)
    values=[]
    for name in row['names']:
        value=getattr(module,name)
        kind='class' if inspect.isclass(value) else ('function' if callable(value) else ('module' if inspect.ismodule(value) else 'value'))
        values.append({'name':name,'kind':kind,'type':type(value).__module__+'.'+type(value).__qualname__,
            'defined_module':getattr(value,'__module__',None),'qualname':getattr(value,'__qualname__',None)})
    observed.append({**row,'values':values})
report={'module':str(package),'prefix':str(prefix),'imports':observed,'version':sigma.__version__}
if request['native']:
    from sigma import _native
    from sigma.instrumentation import count_primitives
    library=_native.LIBRARY_PATH.resolve()
    assert library.is_relative_to(prefix)
    for name,expected in request['wheel_files'].items():
        path=package/name.removeprefix('sigma/')
        assert path.is_file() and not path.is_symlink()
        data=path.read_bytes()
        assert len(data)==expected['bytes'] and hashlib.sha256(data).hexdigest()==expected['sha256'],name
    assert _native.fn('sigma_v1_abi')()==1<<16
    assert _native.fn('sigma_py_v1_abi')()==1<<16
    suite=unittest.TestSuite()
    for row in request['tests']:
        path=pathlib.Path(row['file']); data=path.read_bytes()
        assert hashlib.sha256(data).hexdigest()==row['sha256']
        spec=importlib.util.spec_from_file_location('_sigma_engineering_'+path.stem,path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        suite.addTest(getattr(module,row['class'])(row['method']))
    with count_primitives() as counters:
        result=unittest.TextTestRunner(verbosity=2).run(suite)
    assert result.wasSuccessful()
    physical=sum(row.calls for row in counters.physical_counts)
    assert physical>0,'canonical fixtures did not record native Sigma provider work'
    report.update(library=str(library),library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
        tests=result.testsRun,physical_provider_calls=physical,backend_requested='serial',backend_actual='native serial',
        study_entry_points_invoked=False,scientific_acquisition_performed=False)
print(json.dumps(report,sort_keys=True))
'''


def run(python, reference_python, wheel, output, stage=None):
    output = Path(output)
    if output.exists():
        raise FileExistsError('preserve the first consumer result; choose a fresh output directory')
    output.mkdir(parents=True)
    audit_wheel(wheel, stage)
    rows, requests = consumers()
    frozen = json.loads((ROOT / 'docs/rust-implementation/evidence/freeze.json').read_text())['installed']
    reference, errors = capture(reference_python, sorted(frozen['modules']))
    issues = authenticate_reference(frozen, reference)
    candidate_id, reference_id = interpreter_identity(python), interpreter_identity(reference_python)
    if issues or errors or any(candidate_id[key] != reference_id[key] for key in ('implementation','version','cache_tag')):
        raise ValueError('original reference is unauthenticated or uses another interpreter version')
    tests = []
    for file, cls, method in (
        ('test_low_level_native.py','NativeLowLevel','test_functional_trajectory_entry_points_match_complete_original_kats'),
        ('test_values.py','ValueContracts','test_native_loader_and_frozen_value_records')):
        path = ROOT / 'bindings/python/tests' / file
        tests.append({'file':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'class':cls,'method':method})
    with zipfile.ZipFile(wheel) as archive:
        wheel_files = {name:{'bytes':len(archive.read(name)),'sha256':hashlib.sha256(archive.read(name)).hexdigest()}
                       for name in archive.namelist() if name.startswith('sigma/') and not name.endswith('/')}
    base = {'imports':requests,'checkout':str(ROOT),'tests':tests,'wheel_files':wheel_files}
    results = []
    with tempfile.TemporaryDirectory(prefix='sigma-consumer-empty-') as empty:
        for name, executable, native in (('reference',reference_python,False),('native',python,True)):
            process = subprocess.run([str(executable),'-I','-c',PROBE,json.dumps({**base,'native':native})],
                                     cwd=empty,env={'PATH':'','LANG':'C','PYTHONDONTWRITEBYTECODE':'1'},capture_output=True)
            (output/(name+'.stdout')).write_bytes(process.stdout); (output/(name+'.stderr')).write_bytes(process.stderr)
            if process.returncode:
                (output/'first-diagnostic.json').write_text(json.dumps({'process':name,'returncode':process.returncode})+'\n')
                raise RuntimeError(f'{name} consumer integration failed; stdout/stderr preserved')
            results.append(json.loads(process.stdout))
    if results[0]['imports'] != results[1]['imports']:
        (output/'first-diagnostic.json').write_text(json.dumps({'reference':results[0]['imports'],'native':results[1]['imports']},indent=2)+'\n')
        raise ValueError('consumer imported symbol kinds or types differ from the original')
    after,_ = consumers()
    if after != rows:
        raise ValueError('frozen consumer sources changed during integration')
    report = {'schema':'sigma-python-functional-consumers-v1','status':'PASS','formal_acceptance':False,
        'consumer_files':rows,'import_rows':len(requests),'reference_interpreter':reference_id,
        'candidate_interpreter':candidate_id,'reference':results[0],'native':results[1],
        'wheel':{'path':str(Path(wheel).resolve()),'sha256':hashlib.sha256(Path(wheel).read_bytes()).hexdigest()},
        'scope':'Observed Sigma imports/types and existing original KAT/value fixtures only; study modules and their entry points were not executed.',
        'limitations':['Computed imports and monkeypatch targets remain explicitly unproven unless separately exercised.','No scientific campaigns, fuzz acquisition, hardness work, attack controls or performance study is run.','Full RUST-5.2 acceptance requires independent review of the declared functional scope.']}
    (output/'receipt.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    return report


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('python','reference-python','wheel','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--stage',type=Path)
    args=parser.parse_args()
    report=run(args.python,args.reference_python,args.wheel,args.output,args.stage)
    print(json.dumps({'status':report['status'],'consumer_files':len(report['consumer_files']),
                      'import_rows':report['import_rows'],'tests':report['native']['tests']},sort_keys=True))
