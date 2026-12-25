"""One frozen engineering-cost run, in one service, without the coding agent."""
import json
from pathlib import Path
import sys

ROOT = Path('/home/alfred/Documentos/python/sigma-framework/.sigma-worktrees/rust-core')
sys.path.insert(0, str(ROOT))
from tools.rust_native_cost import CostRun, initialize, load_json, write_new
from tools.rust_native_cost_diagnostics import prepare, run as run_diagnostics
from tools.rust_native_cost_analysis import analyze

runtime = Path('/home/alfred/Documentos/python/sigma-framework/.sigma-runtime/rust')
output = runtime / 'cost-runs/final-linux-x86_64-20261225-1'
output.mkdir(parents=True, exist_ok=False)
config = load_json(runtime / 'config/native-cost-final-20261225-2.json')
config['artifacts'] = [*config['artifacts'], str(Path(__file__).resolve())]
manifest_sha256 = initialize(config, output / 'ordinary')
write_new(output / 'ordinary-anchor.json', {'manifest_sha256': manifest_sha256})
parent = CostRun(output / 'ordinary', manifest_sha256)
print(json.dumps({'stage':'pilot','manifest_sha256':manifest_sha256}), flush=True)
parent.run('pilot')
if parent.check()['counts']['pilot'] != 296 or not (parent.directory / 'pilot-complete.json').is_file():
    raise RuntimeError('pilot did not complete; later stages remain blocked')
parent.calibration()
print(json.dumps({'stage':'separate-diagnostics'}), flush=True)
diag_sha256 = prepare(parent, output / 'diagnostics', Path('/usr/bin/perf'))
write_new(output / 'diagnostic-anchor.json', {'manifest_sha256': diag_sha256})
diagnostic = run_diagnostics(output / 'diagnostics', diag_sha256)
if (not isinstance(diagnostic, dict) or diagnostic.get('status') != 'PASS'
        or diagnostic.get('manifest_sha256') != diag_sha256
        or diagnostic.get('parent_manifest_sha256') != manifest_sha256
        or not (output / 'diagnostics/receipt.json').is_file()):
    raise RuntimeError('separate diagnostics did not complete; confirmation remains blocked')
print(json.dumps({'stage':'confirmation'}), flush=True)
parent.run('confirmation')
if parent.check()['counts']['confirmation'] != 4120 or not (parent.directory / 'confirmation-complete.json').is_file():
    raise RuntimeError('confirmation did not complete; later stages remain blocked')
print(json.dumps({'stage':'separate-observations'}), flush=True)
parent.run('observe')
if parent.check()['counts']['observe'] != 960 or not (parent.directory / 'observe-complete.json').is_file():
    raise RuntimeError('observe did not complete; later stages remain blocked')
print(json.dumps({'stage':'read-only-analysis'}), flush=True)
result = analyze(parent.directory, manifest_sha256)
write_new(output / 'analysis.json', result)
if result['status'] != 'COMPLETE':
    raise RuntimeError('analysis did not complete: ' + result['status'])
write_new(output / 'campaign-complete.json', {'status':'COMPLETE', 'manifest_sha256':manifest_sha256,
    'diagnostic_manifest_sha256':diag_sha256,'counts':parent.check()['counts'],
    'scientific_acquisition_performed':False,'cpu_or_wall_time_limits':None})
print(json.dumps({'status':'COMPLETE','output':str(output)}), flush=True)
