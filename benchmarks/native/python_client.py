"""One isolated A/D cost block; seven positional arguments match native clients."""
from __future__ import annotations

import hashlib
from contextlib import nullcontext
import importlib.metadata
import json
from pathlib import Path
import resource
import sys
from time import perf_counter_ns

import sigma
from sigma.backends.branches import ProcessDeepBranchBackend, ThreadDeepBranchBackend
from sigma.instrumentation import count_primitives


OPERATIONS = frozenset(('hash_bytes', 'observe_hash_bytes', 'hash_reader', 'incremental',
    'structure_from_wire', 'verify_from_wire', 'hash_file_snapshot'))


def operation(name, context, message, path, evidence, backend, chunk_size):
    if name in ('hash_bytes', 'observe_hash_bytes'):
        return sigma.hash_bytes(message, context, backend=backend).to_bytes(), True
    if name == 'hash_reader':
        with path.open('rb') as reader:
            wire = sigma.hash_reader(reader, context, backend=backend,
                max_memory_bytes=1 << 20, max_spool_bytes=1 << 30,
                read_size=1 << 20).to_bytes()
        return wire, True
    if name == 'incremental':
        with sigma.Hasher(context, backend=backend, max_memory_bytes=1 << 20,
                max_spool_bytes=1 << 30) as hasher:
            for offset in range(0, len(message), chunk_size):
                hasher.update(message[offset:offset + chunk_size])
            return hasher.finalize().to_bytes(), True
    if name == 'hash_file_snapshot':
        return sigma.hash_file(path, context, snapshot=True, use_mmap=False,
            backend=backend).to_bytes(), True
    if name == 'structure_from_wire':
        result = sigma.verify_structure(evidence)
        return None, result.structure_valid
    digest = sigma.Digest.from_bytes(evidence)
    return None, sigma.verify(message, digest, expected_context=context)


def cpu_ns(usage):
    return round((usage.ru_utime + usage.ru_stime) * 1_000_000_000)


def count_rows(counts):
    return [dict(algorithm=int(row.algorithm), domain=int(row.domain), calls=row.calls,
        input_bytes=row.input_bytes, output_bytes=row.output_bytes) for row in counts]


def run(arguments):
    if sys.platform != 'linux':
        raise RuntimeError('this resource collector is accredited only for Linux')
    if len(arguments) != 7:
        raise ValueError('expected: operation context.bin message.bin evidence.bin|- backend lot chunk_size')
    name, context_path, message_path, evidence_path, backend_name, lot, chunk = arguments
    lot, chunk = int(lot), int(chunk)
    if name not in OPERATIONS or not 1 <= lot <= 8192:
        raise ValueError('invalid operation or lot')
    if (name == 'incremental' and chunk not in (4096, 1 << 20)) or (name != 'incremental' and chunk != 0):
        raise ValueError('invalid chunk_size for operation')
    if name in ('hash_reader', 'incremental', 'hash_file_snapshot', 'observe_hash_bytes') and lot != 1:
        raise ValueError('streaming and observed operations require lot1')
    if backend_name == 'serial':
        backend = None
    elif backend_name in ('threads2', 'threads4'):
        backend = ThreadDeepBranchBackend(int(backend_name[-1]))
    elif backend_name in ('processes2', 'processes4'):
        backend = ProcessDeepBranchBackend(int(backend_name[-1]))
    else:
        raise ValueError('invalid backend')
    context = sigma.Context.from_bytes(Path(context_path).read_bytes())
    path = Path(message_path)
    message = path.read_bytes() if name not in ('hash_reader', 'hash_file_snapshot') else None
    needs_evidence = name in ('structure_from_wire', 'verify_from_wire')
    if needs_evidence and evidence_path == '-':
        raise ValueError('wire verification requires evidence')
    evidence = Path(evidence_path).read_bytes() if needs_evidence else None
    invoke = lambda: operation(name, context, message, path, evidence, backend, chunk)
    for _ in range(2):
        invoke()
    with count_primitives() if name == 'observe_hash_bytes' else nullcontext() as observation:
        own_before = resource.getrusage(resource.RUSAGE_SELF)
        child_before = resource.getrusage(resource.RUSAGE_CHILDREN)
        start = perf_counter_ns()
        for _ in range(lot):
            wire, verdict = invoke()
        elapsed = perf_counter_ns() - start
        own_after = resource.getrusage(resource.RUSAGE_SELF)
        child_after = resource.getrusage(resource.RUSAGE_CHILDREN)
    counts = count_rows(observation.counts) if observation is not None else None
    physical = getattr(observation, 'physical_counts', None)
    native = getattr(sigma, '_native', None)
    library = Path(native.LIBRARY_PATH) if native is not None else None
    return dict(client='D' if library else 'A', operation=name,
        backend_requested=backend_name, backend_used=backend_name, lot=lot,
        elapsed_ns=elapsed, own_cpu_ns=cpu_ns(own_after) - cpu_ns(own_before),
        child_cpu_ns=cpu_ns(child_after) - cpu_ns(child_before),
        rss_bytes=own_after.ru_maxrss * 1024, child_rss_bytes=child_after.ru_maxrss * 1024,
        rss_method='Linux getrusage ru_maxrss KiB; process-lifetime peaks, including warmups',
        aggregate_rss_bytes=None, allocations=None, copies=None, source_bytes=None,
        internal_bytes=None, source_replays=None, spool_bytes=None,
        aggregate_temporary_bytes=None, wire_hex=None if wire is None else wire.hex(),
        counts=counts, physical_counts=count_rows(physical) if physical is not None else None,
        verdict=bool(verdict), module=str(Path(sigma.__file__).resolve()),
        version=importlib.metadata.version('sigma-framework'), python=sys.version,
        library=str(library) if library else None,
        library_sha256=hashlib.sha256(library.read_bytes()).hexdigest() if library else None)


if __name__ == '__main__':
    print(json.dumps(run(sys.argv[1:]), sort_keys=True))
