from __future__ import annotations

import io
from collections.abc import Iterator
from dataclasses import asdict, replace

import pytest

from sigma.binding import TrajectoryParameters
from sigma.rounds.trajectory import evaluate_wide, evaluate_wide_bytes
from sigma.sources import (
    BytesSource,
    CanonicalSource,
    SpoolingStreamSource,
    StableFileSource,
)
from sigma.spec.context import Context
from sigma.spec.ids import Suite


def _context() -> Context:
    return Context.for_suite(
        Suite.WIDE,
        salt=b"R7-salt",
        challenge=b"R7-challenge",
        application_context=b"tests/v3/wide-once",
    )


class CountingSource(CanonicalSource):
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.replays = 0

    @property
    def byte_length(self) -> int:
        return len(self.data)

    def iter_chunks(self, chunk_size: int) -> Iterator[bytes]:
        self.replays += 1
        for offset in range(0, len(self.data), chunk_size):
            yield self.data[offset : offset + chunk_size]


def test_wide_once_is_deterministic_and_window_is_exact_tail() -> None:
    first = evaluate_wide_bytes(_context(), b"trajectory")
    second = evaluate_wide_bytes(_context(), b"trajectory")

    assert first == second
    start = first.parameters.target_round
    stop = start + first.parameters.state_count
    assert first.window.states == first.states[start:stop]
    assert len(first.states) == stop
    assert first.header.parameters == first.parameters
    assert first.header.cardinality == first.prepared.binding.cardinality


def test_wide_once_is_source_independent_and_input_sensitive(tmp_path) -> None:
    message = b"same canonical source" * 50
    path = tmp_path / "message.bin"
    path.write_bytes(message)
    expected = evaluate_wide(_context(), BytesSource(message))
    from_file = evaluate_wide(_context(), StableFileSource(path))
    with SpoolingStreamSource(
        io.BytesIO(message), max_memory_bytes=32, max_spool_bytes=len(message)
    ) as stream:
        from_stream = evaluate_wide(_context(), stream)

    assert from_file == expected == from_stream
    changed = evaluate_wide_bytes(_context(), message[:-1] + b"X")
    assert changed.prepared.binding != expected.prepared.binding
    assert changed.states != expected.states
    assert changed.window != expected.window


def test_evaluation_rejects_cross_message_artifacts() -> None:
    first = evaluate_wide_bytes(_context(), b"A")
    second = evaluate_wide_bytes(_context(), b"BB")
    with pytest.raises(TypeError, match="evaluator"):
        replace(first, header=second.header)
    with pytest.raises(TypeError, match="evaluator"):
        replace(
            first,
            parameters=TrajectoryParameters(
                2 if first.parameters.target_round != 2 else 3,
                first.parameters.state_count,
            ),
        )
    with pytest.raises(TypeError, match="evaluator"):
        replace(first, init_layout=second.init_layout)


def test_factory_only_evaluation_does_not_retain_or_replay_source() -> None:
    source = CountingSource(b"three-pass-source")
    evaluation = evaluate_wide(_context(), source)
    assert source.replays == 3
    assert not hasattr(evaluation, "_source")
    assert not hasattr(evaluation, "_provenance")
    with pytest.raises(TypeError, match="evaluator"):
        replace(evaluation)
    assert source.replays == 3
    asdict(evaluation)

    with SpoolingStreamSource(
        io.BytesIO(b"closed-spool-source"),
        max_memory_bytes=1,
    ) as spool:
        spooled_evaluation = evaluate_wide(_context(), spool)

    with pytest.raises(TypeError, match="evaluator"):
        replace(spooled_evaluation)
    asdict(spooled_evaluation)


def test_context_component_mutation_matrix_changes_trajectory() -> None:
    message = b"context-sensitive"
    base = _context()
    contexts = (
        replace(base, salt=base.salt + b"x"),
        replace(base, challenge=base.challenge + b"x"),
        replace(base, application_context=base.application_context + b"x"),
    )
    original = evaluate_wide_bytes(base, message)
    for context in contexts:
        changed = evaluate_wide_bytes(context, message)
        assert changed.prepared.binding != original.prepared.binding
        assert changed.states != original.states
        assert changed.header != original.header
