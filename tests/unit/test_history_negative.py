from __future__ import annotations

import dataclasses
from dataclasses import replace

import pytest

from sigma.binding import (
    HistoryCommitment,
    RoundBinding,
    history_seed,
    history_step,
)
from sigma.layout import (
    HistoryLayoutPlacement,
    HistoryLayoutPlan,
    derive_history_layout,
    history_placed_length,
    iter_placed_round_binding,
    place_round_binding,
)
from sigma.rounds.evaluate import evaluate
from sigma.rounds.framing import (
    DeepBranchFrame,
    DeepFoldFrame,
    RoundFrame,
    VectorRoundFrame,
)
from sigma.rounds.trajectory import (
    DeepEvaluation,
    DeepVectorEvaluation,
    WideEvaluation,
)
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError
from sigma.spec.ids import AlgorithmId, RoundBindingFieldId, Suite


def _context(suite_id: Suite) -> Context:
    return Context.for_suite(
        suite_id,
        salt=b"negative-history",
        challenge=b"negative-history",
        application_context=b"tests/unit/history-negative",
    )


def _wide() -> WideEvaluation:
    value = evaluate(
        _context(Suite.WIDE),
        BytesSource(b"negative-wide"),
    )
    assert isinstance(value, WideEvaluation)
    return value


def _deep() -> DeepEvaluation:
    value = evaluate(
        _context(Suite.DEEP),
        BytesSource(b"negative-deep"),
    )
    assert isinstance(value, DeepEvaluation)
    return value


def _vector() -> DeepVectorEvaluation:
    value = evaluate(
        _context(Suite.DEEP_VECTOR),
        BytesSource(b"negative-vector"),
    )
    assert isinstance(value, DeepVectorEvaluation)
    return value


@pytest.mark.parametrize(
    ("round_index", "digest", "error"),
    (
        (True, b"x" * 64, TypeError),
        (-1, b"x" * 64, ValueError),
        (0, "bad", TypeError),
        (0, b"x" * 63, ValueError),
    ),
)
def test_history_commitment_rejects_invalid_construction(
    round_index, digest, error: type[Exception]
) -> None:
    with pytest.raises(error):
        HistoryCommitment(round_index, digest)


def test_history_and_round_binding_parsers_reject_malformed_wire() -> None:
    with pytest.raises(DecodeError):
        HistoryCommitment.from_bytes(b"bad")
    with pytest.raises(DecodeError):
        RoundBinding.from_bytes(b"bad")


def test_round_binding_rejects_invalid_components() -> None:
    evaluation = _wide()
    history = evaluation.histories[0]
    with pytest.raises(TypeError):
        RoundBinding(object(), history)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        RoundBinding(evaluation.prepared.binding, object())  # type: ignore[arg-type]


def test_history_seed_rejects_nonhistory_context_and_suite_mismatch() -> None:
    history_eval = _wide()
    old_context = object.__new__(Context)
    for field in dataclasses.fields(history_eval.context):
        object.__setattr__(old_context, field.name, getattr(history_eval.context, field.name))
    object.__setattr__(old_context, "trajectory_profile", object())
    with pytest.raises(ValueError, match="history feedback"):
        history_seed(old_context, history_eval.prepared.binding)

    deep = _deep()
    with pytest.raises(ValueError, match="suites differ"):
        history_seed(history_eval.context, deep.prepared.binding)

    with pytest.raises(TypeError):
        history_seed(object(), history_eval.prepared.binding)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "mutation",
    ("history-type", "index-type", "index-range", "index-mismatch", "state-type", "state-size"),
)
def test_history_step_rejects_malformed_transition(mutation: str) -> None:
    evaluation = _wide()
    context = evaluation.context
    binding = evaluation.prepared.binding
    history = evaluation.histories[0]
    state = evaluation.states[0]

    if mutation == "history-type":
        with pytest.raises(TypeError):
            history_step(context, binding, object(), 0, state)  # type: ignore[arg-type]
    elif mutation == "index-type":
        with pytest.raises(TypeError):
            history_step(context, binding, history, True, state)
    elif mutation == "index-range":
        with pytest.raises(ValueError):
            history_step(context, binding, history, -1, state)
    elif mutation == "index-mismatch":
        with pytest.raises(ValueError, match="round_index"):
            history_step(context, binding, history, 1, state)
    elif mutation == "state-type":
        with pytest.raises(TypeError):
            history_step(context, binding, history, 0, "bad")  # type: ignore[arg-type]
    else:
        with pytest.raises(ValueError, match="state width"):
            history_step(context, binding, history, 0, state[:-1])


@pytest.mark.parametrize(
    ("field", "slot", "error"),
    (
        (1, 0, TypeError),
        (RoundBindingFieldId.ANCHOR, True, TypeError),
        (RoundBindingFieldId.ANCHOR, -1, ValueError),
    ),
)
def test_history_layout_placement_rejects_invalid_values(
    field, slot, error: type[Exception]
) -> None:
    with pytest.raises(error):
        HistoryLayoutPlacement(field, slot)


def test_history_layout_parser_and_plan_invariants_reject_bad_inputs() -> None:
    evaluation = _wide()
    plan = evaluation.round_layouts[0]

    with pytest.raises(DecodeError):
        HistoryLayoutPlan.from_bytes(b"bad")
    with pytest.raises(TypeError):
        HistoryLayoutPlan(True, plan.base_length, plan.placements)
    with pytest.raises(ValueError):
        HistoryLayoutPlan(-1, plan.base_length, plan.placements)
    with pytest.raises(TypeError):
        HistoryLayoutPlan(plan.round_index, plan.base_length, list(plan.placements))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="every round binding field"):
        HistoryLayoutPlan(plan.round_index, plan.base_length, plan.placements[:-1])

    oversized = replace(plan.placements[0], slot=plan.base_length + 1)
    with pytest.raises(ValueError, match="exceeds"):
        HistoryLayoutPlan(
            plan.round_index,
            plan.base_length,
            (oversized, *plan.placements[1:]),
        )

    if len({item.slot for item in plan.placements}) > 1:
        with pytest.raises(ValueError, match="canonical"):
            HistoryLayoutPlan(plan.round_index, plan.base_length, tuple(reversed(plan.placements)))


def test_history_layout_derivation_rejects_wrong_context_binding_and_indices() -> None:
    evaluation = _wide()
    binding = RoundBinding(evaluation.prepared.binding, evaluation.histories[0])
    old_context = object.__new__(Context)
    for field in dataclasses.fields(evaluation.context):
        object.__setattr__(old_context, field.name, getattr(evaluation.context, field.name))
    object.__setattr__(old_context, "trajectory_profile", object())

    with pytest.raises(TypeError):
        derive_history_layout(object(), binding, round_index=0, base_length=64)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="history feedback"):
        derive_history_layout(old_context, binding, round_index=0, base_length=64)
    with pytest.raises(TypeError):
        derive_history_layout(evaluation.context, object(), round_index=0, base_length=64)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        derive_history_layout(evaluation.context, binding, round_index=True, base_length=64)
    with pytest.raises(ValueError):
        derive_history_layout(evaluation.context, binding, round_index=-1, base_length=64)

    wrong_history = HistoryCommitment(1, evaluation.histories[0].digest)
    with pytest.raises(ValueError, match="round indices differ"):
        derive_history_layout(
            evaluation.context,
            RoundBinding(evaluation.prepared.binding, wrong_history),
            round_index=0,
            base_length=64,
        )


def test_history_placement_helpers_reject_type_length_and_replay_errors() -> None:
    evaluation = _wide()
    binding = RoundBinding(evaluation.prepared.binding, evaluation.histories[0])
    plan = evaluation.round_layouts[0]
    state = evaluation.states[0]

    with pytest.raises(TypeError):
        history_placed_length(object(), plan)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        history_placed_length(binding, object())  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        b"".join(iter_placed_round_binding((), object(), plan))  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        b"".join(iter_placed_round_binding((), binding, object()))  # type: ignore[arg-type]

    wrong_history = HistoryCommitment(1, evaluation.histories[0].digest)
    with pytest.raises(ValueError, match="round indices differ"):
        b"".join(
            iter_placed_round_binding(
                (state,),
                RoundBinding(evaluation.prepared.binding, wrong_history),
                plan,
            )
        )

    with pytest.raises(TypeError, match="chunks"):
        b"".join(iter_placed_round_binding(("bad",), binding, plan))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="longer"):
        b"".join(iter_placed_round_binding((state + b"x",), binding, plan))
    with pytest.raises(ValueError, match="shorter"):
        b"".join(iter_placed_round_binding((state[:-1],), binding, plan))
    with pytest.raises(TypeError):
        place_round_binding("bad", binding, plan)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="too large"):
        place_round_binding(b"x" * ((1 << 20) + 1), binding, plan)


def test_history_round_frame_rejects_bad_state_history_and_layout() -> None:
    evaluation = _wide()
    binding = RoundBinding(evaluation.prepared.binding, evaluation.histories[0])
    plan = evaluation.round_layouts[0]
    state = evaluation.states[0]

    with pytest.raises(ValueError, match="round indices differ"):
        RoundFrame(
            evaluation.context,
            RoundBinding(
                evaluation.prepared.binding,
                HistoryCommitment(1, evaluation.histories[0].digest),
            ),
            plan,
            0,
            state,
        )
    with pytest.raises(TypeError):
        RoundFrame(evaluation.context, binding, plan, 0, "bad")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="state size"):
        RoundFrame(evaluation.context, binding, plan, 0, state[:-1])
    with pytest.raises(ValueError, match="layout length"):
        RoundFrame(
            evaluation.context,
            binding,
            replace(plan, base_length=plan.base_length + 1),
            0,
            state,
        )


def test_history_vector_frame_rejects_empty_and_wrong_width_vectors() -> None:
    evaluation = _vector()
    binding = RoundBinding(evaluation.prepared.binding, evaluation.histories[0])
    plan = evaluation.round_layouts[0]
    vector = evaluation.states[0]

    with pytest.raises(ValueError, match="non-empty"):
        VectorRoundFrame(evaluation.context, binding, plan, 0, b"")
    with pytest.raises(ValueError, match="vector width"):
        VectorRoundFrame(evaluation.context, binding, plan, 0, vector[:-1])


def test_history_deep_branch_frame_rejects_bad_position_algorithm_and_profile() -> None:
    evaluation = _deep()
    round_binding = RoundBinding(evaluation.prepared.binding, evaluation.histories[0])
    state_frame = RoundFrame(
        evaluation.context,
        round_binding,
        evaluation.round_layouts[0],
        0,
        evaluation.states[0],
    )

    with pytest.raises(ValueError, match="branch_index"):
        DeepBranchFrame(
            evaluation.context,
            0,
            -1,
            AlgorithmId.SHA512,
            state_frame,
        )
    with pytest.raises(ValueError, match="algorithm"):
        DeepBranchFrame(
            evaluation.context,
            0,
            0,
            AlgorithmId.SHA3_512,
            state_frame,
        )

    wide = _wide()
    wide_binding = RoundBinding(wide.prepared.binding, wide.histories[0])
    wide_frame = RoundFrame(
        wide.context,
        wide_binding,
        wide.round_layouts[0],
        0,
        wide.states[0],
    )
    with pytest.raises(ValueError, match="Deep profile"):
        DeepBranchFrame(
            wide.context,
            0,
            0,
            AlgorithmId.SHA512,
            wide_frame,
        )


def test_history_deep_fold_frame_rejects_wrong_profile_and_branch_shape() -> None:
    deep = _deep()
    branches = deep.branch_outputs[0]
    vector = _vector()

    with pytest.raises(ValueError, match="Deep scalar"):
        DeepFoldFrame(vector.context, 0, vector.branch_outputs[0])
    with pytest.raises(TypeError):
        DeepFoldFrame(deep.context, 0, list(branches))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="match joint algorithms"):
        DeepFoldFrame(deep.context, 0, branches[:-1])
    with pytest.raises(ValueError, match="branch width"):
        DeepFoldFrame(
            deep.context,
            0,
            (branches[0][:-1], *branches[1:]),
        )
