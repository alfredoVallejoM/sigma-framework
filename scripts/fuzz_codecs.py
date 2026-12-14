"""Deterministic mutation regression harness for the active Sigma codecs."""

import argparse
import random
from collections.abc import Callable
from typing import Any

from sigma.binding import HistoryCommitment, PersistentBinding, TrajectoryWindow
from sigma.layout import HistoryLayoutPlan
from sigma.outputs.digest import Digest, digest_from_evaluation
from sigma.rounds.evaluate import evaluate
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError
from sigma.spec.ids import Suite


def _mutate(rng: random.Random, data: bytes) -> bytes:
    changed = bytearray(data)
    operation = rng.randrange(4)
    if operation == 0 and changed:
        del changed[rng.randrange(len(changed)) :]
    elif operation == 1 and changed:
        changed[rng.randrange(len(changed))] ^= 1 << rng.randrange(8)
    elif operation == 2:
        changed.extend(rng.randbytes(rng.randrange(1, 9)))
    else:
        changed = bytearray(rng.randbytes(rng.randrange(0, len(changed) + 9)))
    return bytes(changed)


def _exercise(
    rng: random.Random,
    encoded: bytes,
    parser: Callable[[bytes], Any],
    serializer: Callable[[Any], bytes],
    iterations: int,
) -> int:
    accepted = 0
    for _ in range(iterations):
        candidate = _mutate(rng, encoded)
        try:
            parsed = parser(candidate)
        except DecodeError:
            continue
        assert serializer(parsed) == candidate, "parser accepted a non-canonical representation"
        accepted += 1
    return accepted


def canonical_codec_cases() -> tuple[tuple[str, bytes, Callable[[bytes], Any]], ...]:
    """Build one valid seed and its parser for every public binary codec."""

    context = Context.for_suite(
        Suite.WIDE,
        salt=b"fuzz-salt",
        challenge=b"fuzz-challenge",
        application_context=b"scripts/fuzz_codecs",
    )
    evaluation = evaluate(context, BytesSource(b"fuzz-seed"))
    digest = digest_from_evaluation(evaluation)
    return (
        ("context", context.to_bytes(), Context.from_bytes),
        ("binding", evaluation.prepared.binding.to_bytes(), PersistentBinding.from_bytes),
        ("history", evaluation.histories[0].to_bytes(), HistoryCommitment.from_bytes),
        ("layout-plan", evaluation.round_layouts[0].to_bytes(), HistoryLayoutPlan.from_bytes),
        ("window", evaluation.window.to_bytes(), TrajectoryWindow.from_bytes),
        ("digest", digest.to_bytes(), Digest.from_bytes),
    )


def fuzz(seed: int = 0x51A6A, iterations: int = 10_000) -> dict[str, int]:
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    rng = random.Random(seed)
    return {
        name: _exercise(rng, encoded, parser, lambda value: value.to_bytes(), iterations)
        for name, encoded, parser in canonical_codec_cases()
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=0x51A6A)
    parser.add_argument("--iterations", type=int, default=10_000)
    args = parser.parse_args()
    results = fuzz(args.seed, args.iterations)
    print(f"completed {args.iterations} mutations per codec; accepted canonical cases: {results}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
