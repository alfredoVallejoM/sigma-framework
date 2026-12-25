"""Dispatch the three registered Sigma constructions."""

from typing import Literal, overload

from sigma.backends.branches import DeepBranchBackend
from sigma.rounds.control import CancellationToken
from sigma.rounds.trajectory import (
    Evaluation,
    WindowEvaluation,
    evaluate_deep,
    evaluate_deep_vector,
    evaluate_wide,
)
from sigma.sources import CanonicalSource
from sigma.spec.context import Context
from sigma.spec.ids import RoundProfileId


@overload
def evaluate(
    context: Context,
    source: CanonicalSource,
    *,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
    retain_trace: Literal[True] = True,
) -> Evaluation: ...


@overload
def evaluate(
    context: Context,
    source: CanonicalSource,
    *,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
    retain_trace: Literal[False],
) -> WindowEvaluation: ...


@overload
def evaluate(
    context: Context,
    source: CanonicalSource,
    *,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
    retain_trace: bool,
) -> Evaluation | WindowEvaluation: ...


def evaluate(
    context: Context,
    source: CanonicalSource,
    *,
    backend: DeepBranchBackend | None = None,
    cancellation: CancellationToken | None = None,
    retain_trace: bool = True,
) -> Evaluation | WindowEvaluation:
    if not isinstance(context, Context):
        raise TypeError("context must be Context")
    if not isinstance(retain_trace, bool):
        raise TypeError("retain_trace must be bool")
    if context.round_profile is RoundProfileId.WIDE_ONCE:
        if backend is not None:
            raise ValueError("Wide does not accept a Deep branch backend")
        return evaluate_wide(context, source, cancellation=cancellation, retain_trace=retain_trace)
    if context.round_profile is RoundProfileId.DEEP:
        if backend is None:
            return evaluate_deep(
                context, source, cancellation=cancellation, retain_trace=retain_trace
            )
        return evaluate_deep(
            context, source, backend, cancellation=cancellation, retain_trace=retain_trace
        )
    if backend is None:
        return evaluate_deep_vector(
            context, source, cancellation=cancellation, retain_trace=retain_trace
        )
    return evaluate_deep_vector(
        context, source, backend, cancellation=cancellation, retain_trace=retain_trace
    )


__all__ = ["Evaluation", "evaluate"]
