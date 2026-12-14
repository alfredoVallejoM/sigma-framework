"""Explicit trace audits reject coherent-width forgeries without replaying inputs."""

from __future__ import annotations

from dataclasses import fields, replace

import pytest

from sigma.binding import HistoryCommitment
from sigma.rounds.evaluate import evaluate
from sigma.rounds.trajectory import DeepEvaluation, DeepVectorEvaluation, Evaluation, WideEvaluation
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.ids import Suite


def _flip(value: bytes) -> bytes:
    return bytes((value[0] ^ 1,)) + value[1:]


def _forge(value: Evaluation, **changes: object) -> Evaluation:
    # Public constructors/replace reject this. Deliberately bypass frozen storage
    # to exercise the separately callable audit against corrupted saved traces.
    forged = object.__new__(type(value))
    for field in fields(value):
        object.__setattr__(forged, field.name, changes.get(field.name, getattr(value, field.name)))
    return forged


@pytest.fixture(scope="module", params=tuple(Suite))
def trace(request: pytest.FixtureRequest) -> Evaluation:
    value = evaluate(
        Context.for_suite(request.param, salt=b"explicit trace audit"),
        BytesSource(b"saved trace with no retained source"),
    )
    assert isinstance(value, (WideEvaluation, DeepEvaluation, DeepVectorEvaluation))
    return value


def test_complete_trace_passes_explicit_validation(trace: Evaluation) -> None:
    trace._validate()


@pytest.mark.parametrize("mutation", ("layout", "successor", "history"))
def test_trace_audit_rejects_tampered_transition(trace: Evaluation, mutation: str) -> None:
    if mutation == "layout":
        changes = {"round_layouts": (trace.round_layouts[1], *trace.round_layouts[1:])}
        reason = "history layout does not match"
    elif mutation == "successor":
        # Index 1 precedes the public window (t >= 2), so this checks the
        # transition itself rather than merely the saved public tail.
        changes = {"states": (trace.states[0], _flip(trace.states[1]), *trace.states[2:])}
        reason = "state transition does not match"
    else:
        old = trace.histories[1]
        altered = HistoryCommitment(old.round_index, _flip(old.digest))
        changes = {"histories": (trace.histories[0], altered, *trace.histories[2:])}
        reason = "history transition does not match"
    with pytest.raises(ValueError, match=reason):
        _forge(trace, **changes)._validate()


def test_deep_trace_audit_rejects_changed_or_missing_branches(trace: Evaluation) -> None:
    if isinstance(trace, WideEvaluation):
        return
    first = trace.branch_outputs[0]
    forged = _forge(
        trace,
        branch_outputs=((_flip(first[0]), *first[1:]), *trace.branch_outputs[1:]),
    )
    with pytest.raises(ValueError, match="branch outputs do not match"):
        forged._validate()
    with pytest.raises(ValueError, match="one branch set required"):
        _forge(trace, branch_outputs=trace.branch_outputs[:-1])._validate()


@pytest.mark.parametrize(
    "mutation,reason",
    (
        ("parameters", "parameters do not match"),
        ("init-layout", "init layout does not match"),
        ("state-count", "trace does not cover"),
        ("history-count", "one causal history required"),
        ("layout-count", "one history layout required"),
        ("state-width", "incorrect width"),
        ("genesis", "genesis history does not match"),
        ("header", "header does not match"),
        ("window", "window does not match"),
    ),
)
def test_trace_audit_rejects_inconsistent_metadata(mutation: str, reason: str) -> None:
    trace = evaluate(
        Context.for_suite(Suite.WIDE, salt=b"metadata audit"), BytesSource(b"trace metadata")
    )
    different_parameters = replace(
        trace.parameters, target_round=2 if trace.parameters.target_round != 2 else 3
    )
    if mutation == "parameters":
        changes = {"parameters": different_parameters}
    elif mutation == "init-layout":
        changes = {
            "init_layout": replace(trace.init_layout, base_length=trace.init_layout.base_length + 1)
        }
    elif mutation == "state-count":
        changes = {"states": trace.states[:-1]}
    elif mutation == "history-count":
        changes = {"histories": trace.histories[:-1]}
    elif mutation == "layout-count":
        changes = {"round_layouts": trace.round_layouts[:-1]}
    elif mutation == "state-width":
        changes = {"states": (trace.states[0][:-1], *trace.states[1:])}
    elif mutation == "genesis":
        changes = {
            "histories": (
                HistoryCommitment(0, _flip(trace.histories[0].digest)),
                *trace.histories[1:],
            )
        }
    elif mutation == "header":
        changes = {"header": replace(trace.header, parameters=different_parameters)}
    else:
        changes = {
            "window": replace(
                trace.window, states=(_flip(trace.window.states[0]), *trace.window.states[1:])
            )
        }
    with pytest.raises(ValueError, match=reason):
        _forge(trace, **changes)._validate()


def test_trace_audit_rejects_untyped_context_or_preparation(trace: Evaluation) -> None:
    with pytest.raises(TypeError, match="context must be Context"):
        _forge(trace, context=object())._validate()
    with pytest.raises(TypeError, match="prepared must be PreparedBinding"):
        _forge(trace, prepared=object())._validate()
