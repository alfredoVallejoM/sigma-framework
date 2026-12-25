"""Expand the sealed engineering cost matrix without executing a benchmark."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import random

CLIENTS = ('A', 'B', 'C', 'D')
SUITES = ('0321', '0323', '0324')
SEED = 0x5349474D41525553
PROTOCOL = Path(__file__).resolve().parents[1] / 'docs/rust/PERFORMANCE.md'


def expand(seed=SEED):
    cells = []

    def add(work, suites, sizes, operations, repetitions, *, chunks=(None,), backends=('serial',)):
        for suite in suites:
            for size in sizes:
                for operation in operations:
                    for chunk in chunks:
                        for backend in backends:
                            key = f'{work}/{suite}/{size}/{operation}/{chunk}/{backend}'
                            cells.append(dict(cell_id=key, work=work, suite=suite, size=size,
                                operation=operation, chunk_size=chunk, backend=backend,
                                repetitions=repetitions, fixed_lot=1 if work in ('P5', 'P6', 'file') else None))

    add('P1', SUITES, (128, 8192, 1 << 20, 64 << 20), ('hash_bytes',), 20)
    add('P5', SUITES, (256 << 10, 16 << 20, 256 << 20), ('hash_reader',), 5)
    add('P6', SUITES, (256 << 10, 16 << 20), ('incremental',), 5, chunks=(4096, 1 << 20))
    add('P7', SUITES, (8192, 1 << 20), ('structure_from_wire', 'verify_from_wire'), 20)
    add('P8', SUITES[1:], (128, 1 << 20), ('hash_bytes',), 20,
        backends=('serial', 'threads2', 'threads4', 'processes2', 'processes4'))
    add('file', SUITES, (256 << 10, 16 << 20, 256 << 20), ('hash_file_snapshot',), 5)
    rng, blocks = random.Random(seed), []
    for cell in cells:
        order = list(CLIENTS)
        rng.shuffle(order)
        for repetition in range(cell['repetitions']):
            # P7/P8 share P1 bytes and contexts. Reader/file share stream cases.
            family = 'p1' if cell['work'] in ('P1', 'P7', 'P8') else 'stream'
            case = f"{family}/{cell['suite']}/{cell['size']}/{repetition:02d}"
            rotation = repetition % len(order)
            blocks.append(dict(block_id=f"{cell['cell_id']}/{repetition:02d}",
                cell_id=cell['cell_id'], case_id=case, repetition=repetition,
                clients=order[rotation:] + order[:rotation]))
    assert len(cells) == 74 and len(blocks) == 1030
    assert sum(len(block['clients']) for block in blocks) == 4120
    return dict(schema='sigma-native-cost-matrix-v1', seed=seed,
        input_domain='sigma-rust-engineering-cost-v1',
        pilot_domain='sigma-rust-engineering-cost-pilot-v1',
        protocol_sha256=hashlib.sha256(PROTOCOL.read_bytes()).hexdigest(),
        clients=list(CLIENTS), cells=cells, blocks=blocks,
        scientific_acquisition_performed=False, executed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = expand()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x') as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write('\n')
    print('74 cells, 1030 paired blocks, 4120 client measurements; nothing executed.')


if __name__ == '__main__':
    main()
