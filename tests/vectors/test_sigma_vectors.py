from __future__ import annotations

import base64
import gzip
import hashlib
import json
from pathlib import Path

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

CORPUS_PATH = (
    Path(__file__).parents[2]
    / "specification"
    / "test-vectors"
    / "conformance-v3-r12-5.json.gz.b64"
)

KATS = {
    "0x0321": "7a193b729984b4000d86ae97db449164dc7e1dbbde18f343216e2043d275e63b",
    "0x0323": "f20d6f602264a5b024651faa9da29a3adbb4f9df9345c19dcab82dc119193258",
    "0x0324": "a2305b9e18a873224ddedef1f6dd6938d199b0bdfc1b59dfd3d37fcd41ee3809",
}


def _document() -> dict[str, object]:
    decoded = gzip.decompress(base64.b64decode(CORPUS_PATH.read_text(encoding="ascii")))
    return json.loads(decoded.decode("utf-8"))


def test_r125_corpus_covers_all_history_suites_and_kats() -> None:
    document = _document()
    assert document["schema"] == "sigma-v3-conformance-r12-5-history"
    cases = document["cases"]
    assert isinstance(cases, list)
    assert {case["suite_id"] for case in cases} == set(KATS)
    assert {case["digest_sha256"] for case in cases} == set(KATS.values())
    for case in cases:
        assert case["t"] == 2
        assert case["k"] == 2
        assert len(case["histories_hex"]) == 4
        assert len(case["round_bindings_hex"]) == 3


def test_r125_corpus_matches_productive_digest_and_history() -> None:
    document = _document()
    cases = document["cases"]
    assert isinstance(cases, list)
    for case in cases:
        suite_id = Suite(int(case["suite_id"], 16))
        message = bytes.fromhex(case["message_hex"])
        context = Context.for_suite(
            suite_id,
            salt=bytes.fromhex(case["salt_hex"]),
            challenge=bytes.fromhex(case["challenge_hex"]),
            application_context=bytes.fromhex(case["application_context_hex"]),
        )
        evaluation = evaluate(context, BytesSource(message))
        assert isinstance(
            evaluation,
            (WideEvaluation, DeepEvaluation, DeepVectorEvaluation),
        )
        binding = evaluation.prepared.binding
        assert context.to_bytes().hex() == case["context_hex"]
        assert binding.to_bytes().hex() == case["binding_hex"]
        assert binding.anchor.to_bytes().hex() == case["anchor_hex"]
        assert [item.hex() for item in binding.anchor.components] == case["anchor_components_hex"]
        assert binding.cardinality.to_bytes().hex() == case["kappa_hex"]
        assert binding.length_signature.to_bytes().hex() == case["lambda_hex"]
        assert binding.joint_signature.to_bytes().hex() == case["joint_hex"]
        assert [item.hex() for item in binding.joint_signature.components] == case[
            "joint_components_hex"
        ]
        assert evaluation.parameters.to_bytes().hex() == case["parameters_hex"]
        assert evaluation.init_layout.to_bytes().hex() == case["init_layout"]["wire_hex"]
        assert (
            InitFrame(context, evaluation.prepared, evaluation.init_layout, BytesSource(message))
            .to_bytes()
            .hex()
            == case["init_frame_hex"]
        )
        assert [item.to_bytes().hex() for item in evaluation.histories] == case["histories_hex"]
        assert [item.to_bytes().hex() for item in evaluation.round_layouts] == [
            row["wire_hex"] for row in case["round_layouts"]
        ]
        frames, branches, folds, round_bindings = [], [], [], []
        for index, (layout, history, state) in enumerate(
            zip(
                evaluation.round_layouts,
                evaluation.histories[:-1],
                evaluation.states[:-1],
                strict=True,
            )
        ):
            round_binding = RoundBinding(binding, history)
            round_bindings.append(round_binding.to_bytes().hex())
            frame = (
                VectorRoundFrame(context, round_binding, layout, index, state)
                if isinstance(evaluation, DeepVectorEvaluation)
                else RoundFrame(context, round_binding, layout, index, state)
            )
            frames.append(frame.to_bytes().hex())
            branches.append(
                [
                    DeepBranchFrame(context, index, position, algorithm, frame).to_bytes().hex()
                    for position, algorithm in enumerate(context.joint_algorithms)
                ]
                if isinstance(evaluation, (DeepEvaluation, DeepVectorEvaluation))
                else []
            )
            if isinstance(evaluation, DeepEvaluation):
                folds.append(
                    DeepFoldFrame(context, index, evaluation.branch_outputs[index]).to_bytes().hex()
                )
        assert round_bindings == case["round_bindings_hex"]
        assert frames == case["round_frames_hex"]
        assert branches == case["branch_frames_hex"]
        assert folds == case["fold_frames_hex"]
        actual_branches = getattr(
            evaluation, "branch_outputs", ((),) * len(evaluation.round_layouts)
        )
        assert [[value.hex() for value in row] for row in actual_branches] == case[
            "branch_outputs_hex"
        ]
        assert [value.hex() for value in evaluation.states] == case["states_hex"]
        assert evaluation.header.to_bytes().hex() == case["header_hex"]
        assert evaluation.window.to_bytes().hex() == case["window_hex"]

        digest = digest_from_evaluation(evaluation).to_bytes()
        assert digest.hex() == case["digest_hex"]
        assert hashlib.sha256(digest).hexdigest() == KATS[case["suite_id"]]
