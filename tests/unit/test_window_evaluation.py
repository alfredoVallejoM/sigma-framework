from dataclasses import replace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sigma import Context, Suite
from sigma.backends import ThreadDeepBranchBackend
from sigma.outputs.digest import digest_from_evaluation, verify_full
from sigma.rounds.evaluate import evaluate
from sigma.rounds.trajectory import (
    DeepEvaluation,
    DeepVectorEvaluation,
    WideEvaluation,
    WindowEvaluation,
)
from sigma.sources import BytesSource, CanonicalSource


@settings(max_examples=12, deadline=None)
@given(suite=st.sampled_from(tuple(Suite)), message=st.binary(max_size=200))
def test_window_only_uses_the_same_trajectory_and_retains_only_public_states(
    suite, message
) -> None:
    context = Context.for_suite(suite, salt=b"window-regression")
    full = evaluate(context, BytesSource(message))
    compact = evaluate(context, BytesSource(message), retain_trace=False)
    assert isinstance(compact, WindowEvaluation)
    assert digest_from_evaluation(full) == digest_from_evaluation(compact)
    assert compact.window.states == full.states[full.parameters.target_round :]
    assert len(compact.window.states) == compact.parameters.state_count
    assert not hasattr(compact, "states")
    assert not hasattr(compact, "histories")
    assert not hasattr(compact, "round_layouts")
    assert not hasattr(compact, "branch_outputs")
    with pytest.raises(TypeError):
        replace(compact)


@pytest.mark.parametrize("suite", tuple(Suite))
def test_factory_does_not_repeat_explicit_trace_validation(suite, monkeypatch) -> None:
    def fail(_):
        raise AssertionError("normal evaluation rehashed the completed trajectory")

    for evaluation_type in (WideEvaluation, DeepEvaluation, DeepVectorEvaluation):
        monkeypatch.setattr(evaluation_type, "_validate", fail)
    context = Context.for_suite(suite)
    full = evaluate(context, BytesSource(b"single-evaluation"))
    compact = evaluate(context, BytesSource(b"single-evaluation"), retain_trace=False)
    assert digest_from_evaluation(full) == digest_from_evaluation(compact)


def test_window_path_rejects_nonboolean_selection_and_preserves_thread_semantics() -> None:
    context = Context.for_suite(Suite.DEEP)
    with pytest.raises(TypeError, match="retain_trace"):
        evaluate(context, BytesSource(b"x"), retain_trace=1)
    serial = evaluate(context, BytesSource(b"x"), retain_trace=False)
    parallel = evaluate(
        context, BytesSource(b"x"), backend=ThreadDeepBranchBackend(2), retain_trace=False
    )
    assert serial == parallel


def test_verification_rejects_unexpected_context_before_replaying_source() -> None:
    class UnreadableSource(CanonicalSource):
        @property
        def byte_length(self):
            raise AssertionError("unexpected context read the source")

        def iter_chunks(self, chunk_size):
            raise AssertionError("unexpected context replayed the source")

    context = Context.for_suite(Suite.WIDE)
    evidence = digest_from_evaluation(evaluate(context, BytesSource(b"x")))
    assert not verify_full(
        UnreadableSource(), evidence, expected_context=replace(context, salt=b"other")
    )
    with pytest.raises(TypeError):
        verify_full(UnreadableSource(), evidence)
