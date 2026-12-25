"""Conformity of the exact scoped delivery metadata, without rerunning tests."""
import datetime
import hashlib
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = Path('/home/alfred/Documentos/python/sigma-framework/.sigma-worktrees/rust-core')
DOCS = ROOT / 'docs/rust-implementation'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def load(path):
    return json.loads(Path(path).read_text())


pairs = {
    'review-native10-final-linux.json': 'integral-review-receipt.json',
    'review-native10-final-linux.md': 'review.md',
    'evidence/go-close-final-independent.json': 'go-fix-independent-receipt.json',
    'evidence/go-close-independent-regressions.json': 'go-regressions-receipt.json',
    'evidence/native10-integral-frozen-custody.json': 'frozen-custody-receipt.json',
    'evidence/native10-integral-rollback-custody.json': 'rollback-independent-receipt.json',
    'evidence/native10-final-cost-raw-bundle-independent.json': 'bundle-independent-receipt.json',
    'evidence/native10-go-close-raw-bundle-independent.json': 'go-bundle-independent-receipt.json',
}
for destination, original in pairs.items():
    assert (DOCS / destination).read_bytes() == (HERE / original).read_bytes(), destination
ledger_raw = (DOCS / 'review-events.jsonl').read_bytes()
events = [json.loads(line) for line in ledger_raw.splitlines()]
prefix117 = b''.join(ledger_raw.splitlines(keepends=True)[:117])
assert sha(prefix117) == load(HERE / 'integral-review-receipt.json')['ledger']['sha256']
previous, ids, defects = '0' * 64, set(), {}
for index, event in enumerate(events, 1):
    assert event['seq'] == index and event['previous_sha256'] == previous
    assert event['event_id'] not in ids
    ids.add(event['event_id'])
    previous = sha(json.dumps(event, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
    if event['defect_id'] is not None and event['action'] in ('OPEN', 'REOPENED', 'FIXED', 'VERIFIED'):
        defects[event['defect_id']] = event['action']
assert len(events) == 121 and previous == '7bd8527b4a51818c45697be14357b98980571e9600a70c4f068b0dc2abc55482'
assert all(state == 'VERIFIED' for state in defects.values())
assert [event['ticket'] for event in events[-4:]] == ['6.1', '6.2', '6.3', '6.4']
assert all(event['author'] == '/root/rust_integral_closure_review' and event['action'] == 'REVIEWED' for event in events[-4:])
status = load(DOCS / 'STATUS.json')
assert status['complete'] is False and status['literal_whole_plan_complete'] is False
assert status['permitted_linux_delivery_complete'] is True
assert status['default_engine_change_authorized'] is False and status['general_speedup_claim'] is None
assert status['current_mandatory_defects'] == []
assert status['review_ledger_events'] == 121 and status['review_ledger_anchor_sha256'] == previous
assert status['go_binding_source_commit'] == '57e6a339880e39532ef80da104f32566ac1cbcbe'
assert status['implementation_commit'] == 'ee60220b400e177aed5380f9ed68a40d7ac712a5'
assert status['tasks']['5.2']['independent_acceptance'] is False and status['tasks']['5.2']['pending']
assert status['platform_scope']['pending_unadvertised'] == ['Linux aarch64', 'macOS arm64', 'Windows x86_64']
for name in ['6.1', '6.2', '6.3', '6.4']:
    row = status['tasks'][name]
    assert row['independent_acceptance'] is True and 'permitted_linux_gnu_engineering_scope_global_plan_pending' in row['status']
    for evidence in row['evidence']:
        assert (DOCS / evidence).is_file(), evidence
assert status['tasks']['6.2']['profiling_after_primary_acquisition'] is True
assert status['tasks']['6.2']['candidate_optimization_performed'] is False
assert status['tasks']['6.3']['actual_counts'] == dict(confirmation=4120, observe=960)
note = (DOCS / 'native10-final-linux-review.md').read_text()
assert 'In that diagnostic step only' in note
assert '**reviewable delivery in the permitted Linux GNU engineering scope**' in note
assert 'literal whole-plan acceptance remain false' in note
assert 'four of the six primary cells show material regressions and two are uncertain' in note
for target in re.findall(r'\]\(([^)]+)\)', note):
    if not target.startswith(('https://', 'http://', '#')):
        assert (DOCS / target.split('#', 1)[0]).is_file(), target
tracked = subprocess.check_output(['git', 'diff', '--name-only', '57e6a339880e39532ef80da104f32566ac1cbcbe'], cwd=ROOT, text=True).splitlines()
untracked = subprocess.check_output(['git', 'ls-files', '--others', '--exclude-standard'], cwd=ROOT, text=True).splitlines()
assert all(name.startswith('docs/rust-implementation/') for name in tracked + untracked)
subprocess.run(['git', 'diff', '--check'], cwd=ROOT, check=True)
files = sorted(set(['STATUS.json', 'review-events.jsonl', 'native10-final-linux-review.md', *pairs]))
result = dict(schema='sigma-final-scoped-delivery-metadata-conformity-v1',
    reviewer='/root/rust_integral_closure_review', status='CONFORME',
    reviewed_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    ledger_events=121, ledger_tip=previous, first117_byte_prefix_preserved=True,
    mandatory_open=0, attestation_copies_exact=True, metadata_only_since_go_fix=True,
    complete_literal_plan=False, permitted_linux_delivery_complete=True,
    default_engine_change_authorized=False,
    checked_metadata={name: dict(bytes=(DOCS / name).stat().st_size, sha256=sha((DOCS / name).read_bytes())) for name in files},
    commands_or_campaigns_repeated=False,
    limitation='Conformity applies to these exact metadata bytes and unchanged reviewed product; later material changes require review.')
with (HERE / 'final-metadata-conformity.json').open('x') as stream:
    json.dump(result, stream, sort_keys=True, indent=2)
    stream.write('\n')
print(json.dumps(dict(status='CONFORME', ledger_events=121, mandatory_open=0, metadata_files=len(files))))
