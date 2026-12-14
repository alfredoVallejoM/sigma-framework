from collections.abc import Callable
from contextlib import suppress
from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sigma import Context, Digest, Suite, hash_bytes, verify
from sigma.binding import HistoryCommitment, PersistentBinding, TrajectoryWindow
from sigma.layout.history import HistoryLayoutPlan
from sigma.spec.encoding import DecodeError

PROPERTY_SETTINGS = settings(max_examples=100, derandomize=True, deadline=None)


@st.composite
def contexts(draw) -> Context:
    return Context.for_suite(
        draw(st.sampled_from(tuple(Suite))),
        salt=draw(st.binary(max_size=64)),
        challenge=draw(st.binary(max_size=64)),
        application_context=draw(st.binary(max_size=64)),
    )


@PROPERTY_SETTINGS
@given(context=contexts())
def test_registered_context_round_trip_property(context: Context) -> None:
    assert Context.from_bytes(context.to_bytes()) == context


@PROPERTY_SETTINGS
@given(context=contexts(), message=st.binary(max_size=256))
def test_digest_round_trip_and_full_verification_property(context: Context, message: bytes) -> None:
    digest = hash_bytes(message, context)
    assert Digest.from_bytes(digest.to_bytes()) == digest
    assert verify(message, digest, expected_context=context)


@PROPERTY_SETTINGS
@given(data=st.binary(max_size=2048))
def test_six_parsers_do_not_raise_unclassified_exceptions(data: bytes) -> None:
    parsers: tuple[Callable[[bytes], object], ...] = (
        Context.from_bytes,
        PersistentBinding.from_bytes,
        HistoryCommitment.from_bytes,
        HistoryLayoutPlan.from_bytes,
        TrajectoryWindow.from_bytes,
        Digest.from_bytes,
    )
    for parser in parsers:
        with suppress(DecodeError, TypeError, ValueError):
            parser(data)


@PROPERTY_SETTINGS
@given(value=st.one_of(st.booleans(), st.floats(), st.text(), st.none()))
def test_numeric_context_fields_never_coerce_other_types(value: object) -> None:
    with pytest.raises((ValueError, TypeError)):
        replace(Context.for_suite(Suite.WIDE), t_min=value)
