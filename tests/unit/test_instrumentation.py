import dataclasses

import pytest

from sigma import Context, Suite, hash_bytes
from sigma.backends import ProcessDeepBranchBackend, ThreadDeepBranchBackend
from sigma.crypto.primitives import HashAccumulator, ShakeReader, domain_tag
from sigma.instrumentation import (
    active_capture,
    active_counters,
    capture_oracle_inputs,
    count_primitives,
)
from sigma.spec.ids import AlgorithmId, DomainId


def test_capture_is_opt_in_and_preserves_digest() -> None:
    context = Context.for_suite(Suite.WIDE)
    expected = hash_bytes(b"message", context)
    assert active_capture() is None
    with capture_oracle_inputs() as captured:
        actual = hash_bytes(b"message", context)
    assert actual == expected
    assert captured
    assert all(item.data.startswith(b"SIGMA3DS") for item in captured)
    assert active_capture() is None


def test_nested_capture_and_counters_are_isolated() -> None:
    context = Context.for_suite(Suite.WIDE)
    with capture_oracle_inputs() as outer, count_primitives() as outer_counts:
        hash_bytes(b"outer-1", context)
        before = (len(outer), outer_counts.counts)
        with capture_oracle_inputs() as inner, count_primitives() as inner_counts:
            hash_bytes(b"inner", context)
        assert (len(outer), outer_counts.counts) == before
        hash_bytes(b"outer-2", context)
    assert inner and inner_counts.counts
    assert len(outer) > before[0]
    assert active_counters() is None


def test_counters_measure_streamed_domain_bytes_and_actual_xof_expansions() -> None:
    with count_primitives() as counters:
        accumulator = HashAccumulator(AlgorithmId.SHA512, DomainId.JOINT_SIGNATURE)
        accumulator.update(b"ab")
        accumulator.update(b"c")
        accumulator.digest()
        reader = ShakeReader(DomainId.PARAMETER_DERIVATION, b"xy")
        reader.read(1)
        reader.read(100)
    fixed, xof = counters.counts
    assert (fixed.calls, fixed.input_bytes, fixed.output_bytes) == (1, 13, 64)
    assert (xof.calls, xof.input_bytes, xof.output_bytes) == (2, 24, 192)
    for item in counters.counts:
        assert all(not isinstance(getattr(item, f.name), bytes) for f in dataclasses.fields(item))


@pytest.mark.parametrize("backend", [ThreadDeepBranchBackend(2), ProcessDeepBranchBackend(2)])
def test_worker_measurements_and_capture_match_serial_order(backend) -> None:
    context = Context.for_suite(Suite.DEEP_VECTOR, salt=b"worker-instrumentation")
    with capture_oracle_inputs() as serial_inputs, count_primitives() as serial_counts:
        serial = hash_bytes(b"backend-equality", context)
    with capture_oracle_inputs() as parallel_inputs, count_primitives() as parallel_counts:
        parallel = hash_bytes(b"backend-equality", context, backend=backend)
    assert serial == parallel
    assert serial_inputs == parallel_inputs
    assert serial_counts.counts == parallel_counts.counts
    assert sum(item.calls for item in parallel_counts.counts) == len(parallel_inputs)
    assert sum(item.input_bytes for item in parallel_counts.counts) == sum(
        len(item.data) for item in parallel_inputs
    )
    assert all(
        item.data[:10] == domain_tag(DomainId(int.from_bytes(item.data[8:10], "big")))
        for item in parallel_inputs
    )
