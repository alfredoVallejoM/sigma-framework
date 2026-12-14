from __future__ import annotations

import ast
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from reference.sigma_reference import evaluate_suite
from sigma.binding import RoundBinding
from sigma.outputs.digest import digest_from_evaluation
from sigma.rounds.evaluate import evaluate
from sigma.rounds.framing import (
    DeepBranchFrame,
    DeepFoldFrame,
    InitFrame,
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
from sigma.spec.ids import Suite

HISTORY_SUITES = (
    Suite.WIDE,
    Suite.DEEP,
    Suite.DEEP_VECTOR,
)


def _assert_equal(
    suite_id: Suite,
    message: bytes,
    salt: bytes,
    challenge: bytes,
    application_context: bytes,
) -> None:
    context = Context.for_suite(
        suite_id,
        salt=salt,
        challenge=challenge,
        application_context=application_context,
    )
    actual = evaluate(context, BytesSource(message))
    assert isinstance(
        actual,
        (WideEvaluation, DeepEvaluation, DeepVectorEvaluation),
    )
    expected = evaluate_suite(
        message,
        suite_id=int(suite_id),
        salt=salt,
        challenge=challenge,
        application_context=application_context,
    )
    binding = actual.prepared.binding

    assert expected["history_enabled"] is True
    assert actual.init_layout.to_bytes() == expected["init_layout"]
    assert (
        InitFrame(context, actual.prepared, actual.init_layout, BytesSource(message)).to_bytes()
        == expected["init_frame"]
    )
    assert actual.parameters.to_bytes() == expected["parameters"]
    assert binding.anchor.components == expected["anchor_components"]
    assert binding.joint_signature.components == expected["joint_components"]
    assert context.to_bytes() == expected["context"]
    assert binding.to_bytes() == expected["binding"]
    assert tuple(item.to_bytes() for item in actual.histories) == expected["histories"]
    assert (
        tuple(RoundBinding(binding, item).to_bytes() for item in actual.histories[:-1])
        == expected["round_bindings"]
    )
    assert tuple(layout.to_bytes() for layout in actual.round_layouts) == expected["round_layouts"]
    assert (
        tuple(
            tuple((int(item.field), item.slot) for item in layout.placements)
            for layout in actual.round_layouts
        )
        == expected["round_placements"]
    )

    frames: list[bytes] = []
    branch_frames: list[tuple[bytes, ...]] = []
    fold_frames: list[bytes] = []
    for index, (layout, history, state) in enumerate(
        zip(actual.round_layouts, actual.histories[:-1], actual.states[:-1], strict=True)
    ):
        round_binding = RoundBinding(binding, history)
        if isinstance(actual, DeepVectorEvaluation):
            state_frame: RoundFrame | VectorRoundFrame = VectorRoundFrame(
                context, round_binding, layout, index, state
            )
        else:
            state_frame = RoundFrame(context, round_binding, layout, index, state)
        frames.append(state_frame.to_bytes())
        if isinstance(actual, (DeepEvaluation, DeepVectorEvaluation)):
            current = tuple(
                DeepBranchFrame(
                    context,
                    index,
                    position,
                    algorithm,
                    state_frame,
                ).to_bytes()
                for position, algorithm in enumerate(context.joint_algorithms)
            )
            branch_frames.append(current)
            if isinstance(actual, DeepEvaluation):
                fold_frames.append(
                    DeepFoldFrame(context, index, actual.branch_outputs[index]).to_bytes()
                )
        else:
            branch_frames.append(())

    assert tuple(frames) == expected["round_frames"]
    assert tuple(branch_frames) == expected["branch_frames"]
    assert tuple(fold_frames) == expected["fold_frames"]
    if isinstance(actual, (DeepEvaluation, DeepVectorEvaluation)):
        assert actual.branch_outputs == expected["branch_outputs"]
    assert actual.states == expected["states"]
    assert actual.header.to_bytes() == expected["header"]
    assert actual.window.to_bytes() == expected["window"]
    assert digest_from_evaluation(actual).to_bytes() == expected["digest"]


@pytest.mark.parametrize("suite_id", HISTORY_SUITES)
@pytest.mark.parametrize("message", [b"", b"history-r12.5", bytes(range(32))])
def test_independent_reference_matches_history_suites(
    suite_id: Suite,
    message: bytes,
) -> None:
    _assert_equal(
        suite_id,
        message,
        b"r125-differential",
        b"challenge",
        b"tests/differential/history",
    )


@settings(max_examples=12, deadline=None)
@given(
    suite_id=st.sampled_from(HISTORY_SUITES),
    message=st.binary(max_size=48),
    salt=st.binary(max_size=8),
    challenge=st.binary(max_size=8),
    application_context=st.binary(max_size=8),
)
def test_generated_history_differential(
    suite_id: Suite,
    message: bytes,
    salt: bytes,
    challenge: bytes,
    application_context: bytes,
) -> None:
    _assert_equal(suite_id, message, salt, challenge, application_context)


def test_independent_reference_still_never_imports_sigma() -> None:
    path = Path(__file__).parents[2] / "reference" / "sigma_reference.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    imported |= {node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not any(name == "sigma" or name.startswith("sigma.") for name in imported)
