from dataclasses import replace
from io import BytesIO

import pytest

from sigma import Context, Suite, hash_reader
from sigma.backends.branches import ProcessDeepBranchBackend, ThreadDeepBranchBackend
from sigma.binding import CardinalityDescriptor, TrajectoryParameters
from sigma.spec.encoding import encode_uint

INVALID_NUMBERS = (True, False, 1.0, "1", None)


@pytest.mark.parametrize("value", INVALID_NUMBERS)
@pytest.mark.parametrize(
    "field", ("branch_count", "chunk_size", "state_size", "t_min", "t_max", "k_min", "k_max")
)
def test_context_rejects_non_integer_numeric_fields(field: str, value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        replace(Context.for_suite(Suite.WIDE), **{field: value})


@pytest.mark.parametrize("value", INVALID_NUMBERS)
def test_unsigned_encoder_rejects_implicit_numeric_coercion(value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        encode_uint(value, 4)


@pytest.mark.parametrize("value", INVALID_NUMBERS)
def test_backend_and_reader_reject_non_integer_controls(value: object) -> None:
    for backend in (ProcessDeepBranchBackend, ThreadDeepBranchBackend):
        with pytest.raises((TypeError, ValueError)):
            backend(value)
    with pytest.raises((TypeError, ValueError)):
        hash_reader(BytesIO(b"abc"), Context.for_suite(Suite.WIDE), read_size=value)


@pytest.mark.parametrize("value", (*INVALID_NUMBERS, -1, 2**64))
def test_cardinality_rejects_invalid_message_length(value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        CardinalityDescriptor(value)


@pytest.mark.parametrize("value", (*INVALID_NUMBERS, -1, 2**64))
def test_trajectory_parameters_reject_invalid_round_indices(value: object) -> None:
    with pytest.raises((TypeError, ValueError)):
        TrajectoryParameters(value, 2)


def test_numeric_bounds_are_rejected_before_work() -> None:
    context = Context.for_suite(Suite.WIDE)
    for field, value in (("t_min", -1), ("t_max", 1_000_001), ("k_min", 0), ("k_max", 65)):
        with pytest.raises(ValueError):
            replace(context, **{field: value})
    with pytest.raises(ValueError):
        ProcessDeepBranchBackend(65)
    with pytest.raises(ValueError):
        encode_uint(2**32, 4)
