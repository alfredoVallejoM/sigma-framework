from __future__ import annotations

import dataclasses

import pytest

from sigma.backends.branches import ThreadDeepBranchBackend
from sigma.binding import (
    HistoryCommitment,
    RoundBinding,
    history_seed,
    history_step,
)
from sigma.layout import HistoryLayoutPlan, derive_history_layout
from sigma.outputs.digest import digest_from_evaluation, verify_full
from sigma.rounds.evaluate import evaluate
from sigma.rounds.framing import RoundFrame, VectorRoundFrame
from sigma.rounds.trajectory import (
    DeepEvaluation,
    DeepVectorEvaluation,
    WideEvaluation,
)
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError
from sigma.spec.ids import (
    LayoutProfileId,
    RoundBindingFieldId,
    Suite,
    TrajectoryProfileId,
)

HISTORY_SUITES = (
    Suite.WIDE,
    Suite.DEEP,
    Suite.DEEP_VECTOR,
)


def _context(suite_id: Suite) -> Context:
    return Context.for_suite(
        suite_id,
        salt=b"r12.5-history",
        challenge=b"history-challenge",
        application_context=b"tests/unit/history-feedback",
    )


@pytest.mark.parametrize("suite_id", HISTORY_SUITES)
def test_history_suites_use_distinct_registered_profiles(suite_id: Suite) -> None:
    context = _context(suite_id)
    assert context.layout_profile is LayoutProfileId.SHAKE256_HISTORY_REJECTION
    assert context.trajectory_profile is TrajectoryProfileId.HISTORY_FEEDBACK


def test_history_commitment_and_round_binding_round_trip() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"round-trip"))
    assert isinstance(evaluation, WideEvaluation)
    seed = evaluation.histories[0]
    assert HistoryCommitment.from_bytes(seed.to_bytes()) == seed
    binding = RoundBinding(evaluation.prepared.binding, seed)
    assert RoundBinding.from_bytes(binding.to_bytes()) == binding


def test_history_is_causal_and_tracks_strict_past() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"causal-history"))
    assert isinstance(evaluation, WideEvaluation)
    persistent = evaluation.prepared.binding
    assert evaluation.histories[0] == history_seed(context, persistent)
    for index, state in enumerate(evaluation.states[:-1]):
        assert evaluation.histories[index + 1] == history_step(
            context,
            persistent,
            evaluation.histories[index],
            index,
            state,
        )
        assert evaluation.histories[index].round_index == index


def test_same_visible_state_with_different_history_never_has_same_round_frame() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"state-crossing"))
    assert isinstance(evaluation, WideEvaluation)
    state = evaluation.states[0]
    original = evaluation.histories[0]
    changed = bytes((original.digest[0] ^ 1,)) + original.digest[1:]
    alternative = HistoryCommitment(original.round_index, changed)
    first_binding = RoundBinding(evaluation.prepared.binding, original)
    second_binding = RoundBinding(evaluation.prepared.binding, alternative)
    first_layout = derive_history_layout(
        context, first_binding, round_index=0, base_length=len(state)
    )
    second_layout = derive_history_layout(
        context, second_binding, round_index=0, base_length=len(state)
    )
    first = RoundFrame(context, first_binding, first_layout, 0, state).to_bytes()
    second = RoundFrame(context, second_binding, second_layout, 0, state).to_bytes()
    assert first != second


def test_history_layout_contains_all_five_effective_binding_fields() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"five-fields"))
    assert isinstance(evaluation, WideEvaluation)
    plan = evaluation.round_layouts[0]
    assert isinstance(plan, HistoryLayoutPlan)
    assert {item.field for item in plan.placements} == set(RoundBindingFieldId)
    assert len(plan.placements) == 5


def test_same_full_dynamic_state_reproduces_identical_frame() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"deterministic-full-state"))
    assert isinstance(evaluation, WideEvaluation)
    state = evaluation.states[0]
    history = evaluation.histories[0]
    round_binding = RoundBinding(evaluation.prepared.binding, history)
    layout = derive_history_layout(context, round_binding, round_index=0, base_length=len(state))
    first = RoundFrame(context, round_binding, layout, 0, state).to_bytes()
    second = RoundFrame(context, round_binding, layout, 0, state).to_bytes()
    assert first == second


def test_same_history_with_different_visible_state_changes_round_frame() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"state-separation"))
    assert isinstance(evaluation, WideEvaluation)
    state = evaluation.states[0]
    changed_state = bytes((state[0] ^ 1,)) + state[1:]
    history = evaluation.histories[0]
    round_binding = RoundBinding(evaluation.prepared.binding, history)
    layout = derive_history_layout(context, round_binding, round_index=0, base_length=len(state))
    original = RoundFrame(context, round_binding, layout, 0, state).to_bytes()
    changed = RoundFrame(context, round_binding, layout, 0, changed_state).to_bytes()
    assert original != changed


def test_mutating_any_prior_state_changes_future_history() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"history-prefix-sensitivity"))
    assert isinstance(evaluation, WideEvaluation)
    binding = evaluation.prepared.binding
    h0 = evaluation.histories[0]
    s0 = evaluation.states[0]
    altered_s0 = bytes((s0[0] ^ 1,)) + s0[1:]
    h1 = history_step(context, binding, h0, 0, s0)
    altered_h1 = history_step(context, binding, h0, 0, altered_s0)
    assert h1 != altered_h1

    s1 = evaluation.states[1]
    h2 = history_step(context, binding, h1, 1, s1)
    altered_h2 = history_step(context, binding, altered_h1, 1, s1)
    assert h2 != altered_h2


def test_persistent_binding_substitution_cannot_preserve_round_frame() -> None:
    context = _context(Suite.WIDE)
    left = evaluate(context, BytesSource(b"binding-left"))
    right = evaluate(context, BytesSource(b"binding-right"))
    assert isinstance(left, WideEvaluation)
    assert isinstance(right, WideEvaluation)

    state = left.states[0]
    history = left.histories[0]
    left_binding = RoundBinding(left.prepared.binding, history)
    substituted = RoundBinding(right.prepared.binding, history)
    left_layout = derive_history_layout(
        context, left_binding, round_index=0, base_length=len(state)
    )
    substituted_layout = derive_history_layout(
        context, substituted, round_index=0, base_length=len(state)
    )
    left_frame = RoundFrame(context, left_binding, left_layout, 0, state).to_bytes()
    substituted_frame = RoundFrame(context, substituted, substituted_layout, 0, state).to_bytes()
    assert left_frame != substituted_frame


def test_history_from_another_suite_is_rejected() -> None:
    wide_context = _context(Suite.WIDE)
    deep_context = _context(Suite.DEEP)
    wide = evaluate(wide_context, BytesSource(b"cross-suite"))
    assert isinstance(wide, WideEvaluation)
    with pytest.raises(ValueError, match="suites differ"):
        history_seed(deep_context, wide.prepared.binding)


def test_history_parser_rejects_every_truncated_prefix() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"truncated-history"))
    assert isinstance(evaluation, WideEvaluation)
    encoded = evaluation.histories[0].to_bytes()
    for length in range(len(encoded)):
        with pytest.raises(DecodeError):
            HistoryCommitment.from_bytes(encoded[:length])


def test_deep_vector_history_consumes_the_complete_previous_vector() -> None:
    context = _context(Suite.DEEP_VECTOR)
    evaluation = evaluate(context, BytesSource(b"vector-history"))
    assert isinstance(evaluation, DeepVectorEvaluation)
    vector = evaluation.states[0]
    history = evaluation.histories[0]
    round_binding = RoundBinding(evaluation.prepared.binding, history)
    layout = derive_history_layout(context, round_binding, round_index=0, base_length=len(vector))
    original = VectorRoundFrame(context, round_binding, layout, 0, vector).to_bytes()
    mutated = bytearray(vector)
    mutated[len(mutated) // 2] ^= 1
    changed = VectorRoundFrame(context, round_binding, layout, 0, bytes(mutated)).to_bytes()
    assert original != changed
    assert history_step(context, evaluation.prepared.binding, history, 0, vector) != history_step(
        context, evaluation.prepared.binding, history, 0, bytes(mutated)
    )


def test_history_step_rejects_replay_under_wrong_round_index() -> None:
    context = _context(Suite.WIDE)
    evaluation = evaluate(context, BytesSource(b"replay"))
    assert isinstance(evaluation, WideEvaluation)
    with pytest.raises(ValueError, match="round_index"):
        history_step(
            context,
            evaluation.prepared.binding,
            evaluation.histories[0],
            1,
            evaluation.states[0],
        )


@pytest.mark.parametrize(
    ("suite_id", "expected_type"),
    (
        (Suite.WIDE, WideEvaluation),
        (Suite.DEEP, DeepEvaluation),
        (Suite.DEEP_VECTOR, DeepVectorEvaluation),
    ),
)
def test_all_history_families_keep_one_history_per_state(
    suite_id: Suite,
    expected_type: type,
) -> None:
    evaluation = evaluate(_context(suite_id), BytesSource(b"all-families"))
    assert isinstance(evaluation, expected_type)
    assert isinstance(
        evaluation,
        (WideEvaluation, DeepEvaluation, DeepVectorEvaluation),
    )
    assert len(evaluation.histories) == len(evaluation.states)
    assert len(evaluation.round_layouts) == len(evaluation.states) - 1


@pytest.mark.parametrize("suite_id", HISTORY_SUITES)
def test_history_digest_full_verification_recomputes_feedback(suite_id: Suite) -> None:
    message = b"history-full-verify"
    evaluation = evaluate(_context(suite_id), BytesSource(message))
    digest = digest_from_evaluation(evaluation)
    assert verify_full(BytesSource(message), digest, expected_context=digest.context)
    assert not verify_full(BytesSource(message + b"!"), digest, expected_context=digest.context)


@pytest.mark.parametrize(
    "suite_id",
    (Suite.DEEP, Suite.DEEP_VECTOR),
)
def test_history_deep_thread_backend_is_mathematically_identical(
    suite_id: Suite,
) -> None:
    context = _context(suite_id)
    serial = evaluate(context, BytesSource(b"backend-equality"))
    threaded = evaluate(
        context,
        BytesSource(b"backend-equality"),
        backend=ThreadDeepBranchBackend(2),
    )
    assert isinstance(serial, (DeepEvaluation, DeepVectorEvaluation))
    assert isinstance(threaded, (DeepEvaluation, DeepVectorEvaluation))
    assert digest_from_evaluation(serial).to_bytes() == digest_from_evaluation(threaded).to_bytes()
    assert serial.states == threaded.states
    assert serial.histories == threaded.histories


def test_history_evaluations_are_factory_only() -> None:
    with pytest.raises(TypeError):
        WideEvaluation()
    evaluation = evaluate(
        _context(Suite.WIDE),
        BytesSource(b"factory-only"),
    )
    with pytest.raises(TypeError):
        dataclasses.replace(evaluation)
