"""Installed-SDK functional producer. Reads inputs, never expectations or studies."""
import hashlib
import io
import json
from pathlib import Path
import sys
import traceback

import sigma
from sigma import Context, Hasher, Suite, _native as native
from sigma.backends.branches import ThreadDeepBranchBackend, ProcessDeepBranchBackend
from sigma.binding import PersistentBinding, HistoryCommitment, RoundBinding, TrajectoryWindow
from sigma.layout.history import HistoryLayoutPlan
from sigma.outputs.digest import Digest, ExplicitAuditEvidence, digest_from_evaluation, verify_explicit_full
from sigma.rounds.evaluate import evaluate
from sigma.rounds.framing import InitFrame, RoundFrame, VectorRoundFrame, DeepBranchFrame, DeepFoldFrame
from sigma.sources import BytesSource

LIBRARY_SHA = '83a1b69c1156bc89bd4b9a9f0598ba06639b84ed2313cbf8da996b66ec79be82'
PREFIX = Path(sys.prefix).resolve()
PACKAGE = Path(sigma.__file__).resolve().parent
assert sys.flags.isolated and PACKAGE.is_relative_to(PREFIX)
assert native.LIBRARY_PATH.is_relative_to(PREFIX)

def identity(path):
    data = path.read_bytes()
    return {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}

def inventory():
    assert identity(native.LIBRARY_PATH)['sha256'] == LIBRARY_SHA
    return {'python': sys.version, 'package': str(PACKAGE), 'prefix': str(PREFIX),
        'modules': {str(p.relative_to(PACKAGE.parent)): identity(p) for p in PACKAGE.rglob('*.py')},
        'library': identity(native.LIBRARY_PATH), 'worker': identity(PACKAGE / '_lib/sigma-worker'),
        'imported_study_modules': sorted(n for n in sys.modules if n.startswith(('experiments', 'reference')))}

def encoded(value):
    if isinstance(value, bytes): return {'hex': value.hex()}
    if isinstance(value, (tuple, list)): return [encoded(x) for x in value]
    if isinstance(value, dict): return {k: encoded(v) for k, v in value.items()}
    return value

def trace_outputs(context, message):
    source = BytesSource(message)
    trace = evaluate(context, source)
    trace._validate()
    binding = trace.prepared.binding
    initial = io.BytesIO()
    class Sink:
        def update(self, chunk): initial.write(chunk)
    InitFrame(context, trace.prepared, trace.init_layout, source).write_to(Sink())
    round_bindings, round_frames, branch_frames, fold_frames = [], [], [], []
    branches = getattr(trace, 'branch_outputs', tuple(() for _ in trace.round_layouts))
    for index, layout in enumerate(trace.round_layouts):
        effective = RoundBinding(binding, trace.histories[index])
        frame_cls = VectorRoundFrame if context.suite_id is Suite.DEEP_VECTOR else RoundFrame
        frame = frame_cls(context, effective, layout, index, trace.states[index])
        round_bindings.append(effective.to_bytes()); round_frames.append(frame.to_bytes())
        branch_frames.append([] if context.suite_id is Suite.WIDE else [
            DeepBranchFrame(context, index, position, algorithm, frame).to_bytes()
            for position, algorithm in enumerate(context.joint_algorithms)])
        if context.suite_id is Suite.DEEP:
            fold_frames.append(DeepFoldFrame(context, index, branches[index]).to_bytes())
    digest = digest_from_evaluation(trace)
    assert sigma.hash_bytes(message, context).to_bytes() == digest.to_bytes()
    assert sigma.verify(message, digest, expected_context=context)
    return encoded(dict(suite_id=int(context.suite_id), history_enabled=True,
        context=context.to_bytes(), cardinality=binding.cardinality.to_bytes(),
        anchor=binding.anchor.to_bytes(), anchor_components=binding.anchor.components,
        length_signature=binding.length_signature.to_bytes(), joint=binding.joint_signature.to_bytes(),
        joint_components=binding.joint_signature.components, binding=binding.to_bytes(),
        target_round=trace.parameters.target_round, state_count=trace.parameters.state_count,
        parameters=trace.parameters.to_bytes(), init_layout=trace.init_layout.to_bytes(),
        init_placements=[[int(p.field), p.slot] for p in trace.init_layout.placements],
        round_layouts=[p.to_bytes() for p in trace.round_layouts],
        round_placements=[[[int(p.field), p.slot] for p in plan.placements] for plan in trace.round_layouts],
        histories=[h.to_bytes() for h in trace.histories], round_bindings=round_bindings,
        init_frame=initial.getvalue(), round_frames=round_frames, branch_frames=branch_frames,
        branch_outputs=branches, fold_frames=fold_frames, states=trace.states,
        header=trace.header.to_bytes(), window=trace.window.to_bytes(), digest=digest.to_bytes()))

def route(request, context):
    path, kind = Path(request['message_file']), request['route']
    if kind == 'bytes':
        if request['mode'] == 'core': return trace_outputs(context, path.read_bytes())
        digest = sigma.hash_bytes(path.read_bytes(), context)
    elif kind in ('file', 'file-snapshot'):
        digest = sigma.hash_file(path, context, snapshot=True, use_mmap=False)
    elif kind.startswith('reader-'):
        size = 1 << 20 if kind == 'reader-spool' else int(kind.split('-')[1])
        with path.open('rb') as stream: digest = sigma.hash_reader(stream, context, read_size=size)
    elif kind.startswith('incremental-'):
        size = int(kind.split('-')[1])
        with Hasher(context) as hasher, path.open('rb') as stream:
            for chunk in iter(lambda: stream.read(size), b''): hasher.update(chunk)
            digest = hasher.finalize()
    elif kind.startswith(('thread-', 'process-')):
        name, workers = kind.split('-')
        backend = (ThreadDeepBranchBackend if name == 'thread' else ProcessDeepBranchBackend)(int(workers))
        digest = sigma.hash_bytes(path.read_bytes(), context, backend=backend)
    else: raise ValueError('unknown functional route')
    outputs = {'context': context.to_bytes(), 'digest': digest.to_bytes()}
    if request['mode'] == 'large':
        outputs.update(header=digest.header.to_bytes(), parameters=digest.header.parameters.to_bytes(),
            window=digest.window.to_bytes())
    return encoded(outputs)

PARSERS = {'context': Context, 'binding': PersistentBinding, 'history': HistoryCommitment,
    'layout-plan': HistoryLayoutPlan, 'window': TrajectoryWindow, 'digest': Digest,
    'explicit': ExplicitAuditEvidence}

def execute(request):
    mode = request['mode']
    if mode == 'identity': return inventory()
    if mode == 'codec':
        try: wire = PARSERS[request['parser']].from_bytes(bytes.fromhex(request['input_hex'])).to_bytes()
        except (ValueError, TypeError): return {'accepted': False, 'canonical_hex': None}
        return {'accepted': True, 'canonical_hex': wire.hex()}
    context = Context.from_bytes(bytes.fromhex(request['context_hex']))
    if mode in ('core', 'route', 'large'): return route(request, context)
    if mode == 'verify':
        message, wire = bytes.fromhex(request['message_hex']), bytes.fromhex(request['wire_hex'])
        if request['kind'] == 'explicit':
            result = verify_explicit_full(BytesSource(message), ExplicitAuditEvidence.from_bytes(wire), expected_context=context)
        else: result = sigma.verify(message, Digest.from_bytes(wire), expected_context=context)
        return {'matched': result}
    raise ValueError('unknown functional mode')

for line in sys.stdin:
    request = json.loads(line)
    try:
        outputs = execute(request)
        response = {'case_id': request['case_id'], 'status': 'ok', 'outputs': outputs}
    except BaseException as error:
        traceback.print_exc(file=sys.stderr)
        response = {'case_id': request['case_id'], 'status': 'error', 'error': type(error).__name__, 'message': str(error)}
    print(json.dumps(response, sort_keys=True, separators=(',', ':')), flush=True)
