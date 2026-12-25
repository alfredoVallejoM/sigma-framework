"""Separate functional cost diagnostics; never imported by the ordinary matrix."""
from __future__ import annotations

import cProfile
import io
import json
from pathlib import Path
import runpy
import sys
from time import perf_counter_ns


def load_api():
    # Reuse the seven-argument client's public operation adapter, without its main.
    return runpy.run_path(str(Path(__file__).with_name('python_client.py')))


def engine(api):
    sigma = api['sigma']
    native = getattr(sigma, '_native', None)
    return {'kind': 'engine', 'client': 'D' if native is not None else 'A',
            'module': str(Path(sigma.__file__).resolve()),
            'library': str(native.LIBRARY_PATH) if native is not None else None}


def emit(value):
    print(json.dumps(value, sort_keys=True, allow_nan=False), flush=True)


def route(api, name, context, message, path):
    sigma = api['sigma']
    if name == 'bytes':
        # Match the consumer's inspection-capable public evaluation path.
        from sigma.outputs.digest import digest_from_evaluation
        return digest_from_evaluation(sigma.evaluate(message, context)).to_bytes()
    if name == 'file':
        return api['operation']('hash_file_snapshot', context, message, path, None, None, 0)[0]
    if name.startswith('reader-'):
        return sigma.hash_reader(io.BytesIO(message), context, read_size=int(name.split('-')[1])).to_bytes()
    if name.startswith('incremental-'):
        return api['operation']('incremental', context, message, path, None, None, int(name.split('-')[1]))[0]
    if name.startswith(('thread-', 'process-')):
        kind, workers = name.split('-')
        factory = api['ThreadDeepBranchBackend' if kind == 'thread' else 'ProcessDeepBranchBackend']
        return api['operation']('hash_bytes', context, message, path, None, factory(int(workers)), 0)[0]
    raise ValueError('unknown frozen diagnostic route')


def consumer(api, request):
    started, count = perf_counter_ns(), 0
    for vector in request['vectors']:
        context = api['sigma'].Context.from_bytes(Path(vector['context']).read_bytes())
        path = Path(vector['message']); message = path.read_bytes()
        for name in vector['routes']:
            start = perf_counter_ns()
            wire = route(api, name, context, message, path)
            elapsed = perf_counter_ns() - start
            emit({'kind': 'route', 'case_id': vector['case_id'], 'route': name,
                  'elapsed_ns': elapsed, 'wire_hex': wire.hex()})
            count += 1
    emit({'kind': 'consumer-total', 'routes': count, 'vectors': len(request['vectors']),
          'elapsed_ns': perf_counter_ns() - started,
          'scope': 'Public consumer API, per-vector input/context loading, all routes, serialization and JSON transport; reference preparation/checking excluded.'})


class PrefixReader:
    def __init__(self, source, remaining):
        self.source, self.remaining = source, remaining

    def read(self, size=-1):
        size = self.remaining if size < 0 else min(size, self.remaining)
        value = self.source.read(size); self.remaining -= len(value)
        return value


def checkpoints(api, request, *, reference=False):
    sigma = api['sigma']
    context = sigma.Context.from_bytes(Path(request['context']).read_bytes())
    path = Path(request['message']); offsets = request['offsets']
    if (not offsets or any(type(value) is not int or value <= 0 for value in offsets)
            or offsets != sorted(set(offsets)) or offsets[-1] != path.stat().st_size):
        raise ValueError('checkpoint offsets must end at the full message size')
    if reference:
        # Independent public hash of every prefix, not the candidate checkpoint result.
        last = None
        for offset in offsets:
            with path.open('rb') as source:
                last = sigma.hash_reader(PrefixReader(source, offset), context,
                    max_memory_bytes=1 << 20, max_spool_bytes=1 << 30, read_size=1 << 20).to_bytes()
            emit({'kind': 'checkpoint', 'offset': offset, 'provisional': True, 'wire_hex': last.hex()})
        emit({'kind': 'finalize', 'offset': offsets[-1], 'wire_hex': last.hex()})
        return
    started = perf_counter_ns()
    with path.open('rb') as source, sigma.Hasher(context, max_memory_bytes=1 << 20,
                                                max_spool_bytes=1 << 30) as hasher:
        offset = 0
        for target in offsets:
            start = perf_counter_ns()
            while offset < target:
                chunk = source.read(min(1 << 20, target - offset))
                if not chunk:
                    raise ValueError('checkpoint input shortened')
                hasher.update(chunk); offset += len(chunk)
            checkpoint = hasher.checkpoint()
            wire = checkpoint.digest.to_bytes()
            elapsed = perf_counter_ns() - start
            emit({'kind': 'checkpoint', 'offset': checkpoint.offset, 'provisional': checkpoint.provisional,
                  'elapsed_ns': elapsed, 'wire_hex': wire.hex()})
        rolled = hasher.rolled_to_disk
        start = perf_counter_ns(); wire = hasher.finalize().to_bytes(); elapsed = perf_counter_ns() - start
        emit({'kind': 'finalize', 'offset': offset, 'elapsed_ns': elapsed, 'wire_hex': wire.hex()})
    emit({'kind': 'checkpoint-total', 'elapsed_ns': perf_counter_ns() - started,
          'size': offset, 'checkpoints': len(offsets), 'rolled_to_disk': rolled,
          'scope': 'One continuing public Hasher, chunk reads/update/checkpoint/finalize/serialization/close and JSON transport; preparation excluded.'})


def functional(api, request, profile_path=None):
    sigma = api['sigma']
    context = sigma.Context.from_bytes(Path(request['context']).read_bytes())
    path = Path(request['message']); message = path.read_bytes()
    invoke = lambda: api['operation']('hash_bytes', context, message, path, None, None, 0)[0]
    if profile_path is None:
        wire = invoke()
    else:
        profiler = cProfile.Profile()
        profiler.enable()
        try:
            wire = invoke()
        finally:
            profiler.disable(); profiler.dump_stats(profile_path)
    emit({'kind': 'functional', 'wire_hex': wire.hex(), 'method': None if profile_path is None else 'cProfile',
          'profile_scope': None if profile_path is None else 'Python call boundary only; no Rust engine instruction/function profile claimed.'})


def prebuilt_verify(api, request):
    sigma = api['sigma']
    context = sigma.Context.from_bytes(Path(request['context']).read_bytes())
    message = Path(request['message']).read_bytes()
    digest = sigma.Digest.from_bytes(Path(request['evidence']).read_bytes())
    wire = digest.to_bytes()
    start = perf_counter_ns()
    verdict = sigma.verify(message, digest, expected_context=context)
    elapsed = perf_counter_ns() - start
    emit({'kind': 'p7-prebuilt', 'case_id': request['case_id'], 'elapsed_ns': elapsed,
          'wire_hex': wire.hex(), 'verdict': verdict,
          'scope': 'Only public verify on a prebuilt Digest; Context/Digest parsing and wire serialization excluded.'})


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    if len(arguments) not in (2, 3):
        raise ValueError('expected: consumer|checkpoints|reference-checkpoints|p7-prebuilt|functional|python-profile request.json [profile.pstats]')
    mode, request_path, *extra = arguments
    request = json.loads(Path(request_path).read_bytes()); api = load_api()
    emit(engine(api))
    if mode == 'consumer':
        consumer(api, request)
    elif mode in ('checkpoints', 'reference-checkpoints'):
        checkpoints(api, request, reference=mode == 'reference-checkpoints')
    elif mode == 'p7-prebuilt':
        prebuilt_verify(api, request)
    elif mode in ('functional', 'python-profile'):
        if (mode == 'python-profile') != bool(extra):
            raise ValueError('Python profile mode requires exactly one output file')
        functional(api, request, extra[0] if extra else None)
    else:
        raise ValueError('unknown diagnostic mode')


if __name__ == '__main__':
    main()
