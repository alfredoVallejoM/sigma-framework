"""Research continuations sharing the canonical implementation, never public suites.

HistoryFixed holds H0's digest constant (the typed round index still advances).
BindingFixed extracts the original four-field round framing from the preserved
source: its fields/domains differ, so it is not an isolated history-hash effect.
Forced parameters and either ablation never produce an official Digest.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sigma import Context, Digest, Suite
from sigma.backends.branches import (
    SERIAL_DEEP_BRANCH_BACKEND,
    DeepBranchBackend,
    DeepBranchTask,
    execute_deep_tasks,
)
from sigma.binding import (
    HistoryCommitment,
    PreparedBinding,
    PublicTrajectoryHeader,
    RoundBinding,
    TrajectoryParameters,
    TrajectoryWindow,
    derive_trajectory_parameters,
    history_seed,
    prepare_input,
)
from sigma.crypto.primitives import hash_bytes
from sigma.layout import LayoutPlan, derive_layout, iter_placed_binding
from sigma.layout.history import HistoryLayoutPlan, derive_history_layout
from sigma.rounds.control import CancellationToken, check_cancellation, checked_source
from sigma.rounds.framing import DeepFoldFrame, RoundFrame
from sigma.rounds.trajectory import (
    _history_deep_tasks,
    _history_deep_transition,
    _history_wide_transition,
    _initial_state,
)
from sigma.sources import CanonicalSource
from sigma.spec.codec import encode_bytes_sequence
from sigma.spec.encoding import encode_uint
from sigma.spec.ids import DomainId, LayoutKind
from sigma.spec.transcript import encode_transcript

MODES = ("HistoryAdaptive", "HistoryFixed", "BindingFixed")


@dataclass(frozen=True)
class Preparation:
    context: Context
    prepared: PreparedBinding
    parameters: TrajectoryParameters = field(init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.context, Context) or not isinstance(self.prepared, PreparedBinding):
            raise TypeError("typed context and prepared binding required")
        object.__setattr__(
            self, "parameters", derive_trajectory_parameters(self.context, self.prepared.binding)
        )


def prepare(context: Context, source: CanonicalSource) -> Preparation:
    prepared = prepare_input(context, source)
    return Preparation(context, prepared)


def _binding_fixed_transition(
    context: Context,
    prepared: PreparedBinding,
    index: int,
    state: bytes,
    backend: DeepBranchBackend,
) -> tuple[LayoutPlan, tuple[bytes, ...], bytes]:
    """Direct extraction of four-field frames/transition; no historical import."""
    binding = prepared.binding
    layout = derive_layout(
        context, binding, kind=LayoutKind.ROUND, round_index=index, base_length=len(state)
    )
    placed = b"".join(iter_placed_binding((state,), binding, layout))
    domain = (
        DomainId.VECTOR_ROUND_FRAME
        if context.suite_id is Suite.DEEP_VECTOR
        else DomainId.ROUND_FRAME
    )
    state_frame = encode_transcript(
        domain,
        ((1, context.to_bytes()), (2, encode_uint(index, 8)), (3, layout.to_bytes()), (4, placed)),
    )
    if context.suite_id is Suite.WIDE:
        return layout, (), hash_bytes(context.state_algorithm, domain, state_frame)
    tasks = tuple(
        DeepBranchTask(
            position,
            algorithm,
            encode_transcript(
                DomainId.DEEP_BRANCH_FRAME,
                (
                    (1, context.to_bytes()),
                    (2, encode_uint(index, 8)),
                    (3, encode_uint(position, 2)),
                    (4, encode_uint(algorithm, 2)),
                    (5, state_frame),
                ),
            ),
            DomainId.DEEP_BRANCH_FRAME,
        )
        for position, algorithm in enumerate(context.joint_algorithms)
    )
    branches = execute_deep_tasks(backend, tasks)
    if context.suite_id is Suite.DEEP_VECTOR:
        successor = b"".join(branches)
    else:
        frame = encode_transcript(
            DomainId.DEEP_FOLD,
            (
                (1, context.to_bytes()),
                (2, encode_uint(index, 8)),
                (3, encode_bytes_sequence(branches)),
            ),
        )
        successor = hash_bytes(context.state_algorithm, DomainId.DEEP_FOLD, frame)
    return layout, branches, successor


def continue_prepared(
    preparation: Preparation,
    source: CanonicalSource,
    *,
    forced: tuple[int, int] | None = None,
    mode: str = "HistoryAdaptive",
    backend: DeepBranchBackend | None = None,
    retain_trace: bool = False,
    cancellation: CancellationToken | None = None,
) -> dict[str, Any]:
    if not isinstance(preparation, Preparation) or not isinstance(source, CanonicalSource):
        raise TypeError("typed preparation and canonical source required")
    if mode not in MODES or type(retain_trace) is not bool:
        raise ValueError("invalid research continuation mode")
    context, prepared = preparation.context, preparation.prepared
    check_cancellation(cancellation)
    source = checked_source(source, cancellation)
    if backend is not None and context.suite_id is Suite.WIDE:
        raise ValueError("Wide does not accept a branch backend")
    selected_backend = SERIAL_DEEP_BRANCH_BACKEND if backend is None else backend
    parameters = preparation.parameters if forced is None else TrajectoryParameters(*forced)
    if not (
        context.t_min <= parameters.target_round <= context.t_max
        and context.k_min <= parameters.state_count <= context.k_max
    ):
        raise ValueError("forced parameters exceed the predeclared construction bounds")
    binding = prepared.binding
    init_layout = derive_layout(
        context,
        binding,
        kind=LayoutKind.INIT,
        round_index=0,
        base_length=binding.cardinality.byte_length,
    )
    state = _initial_state(context, prepared, init_layout, source)
    history = history_seed(context, binding)
    h0 = history.digest
    window: list[bytes] = []
    states = [state] if retain_trace else []
    histories = [history.to_bytes()] if retain_trace else []
    layouts: list[bytes] = []
    branches_kept: list[tuple[bytes, ...]] = []
    layout: LayoutPlan | HistoryLayoutPlan
    last_index = parameters.target_round + parameters.state_count - 1
    for index in range(last_index):
        check_cancellation(cancellation)
        branches: tuple[bytes, ...] = ()
        if mode == "BindingFixed":
            layout, branches, state = _binding_fixed_transition(
                context, prepared, index, state, selected_backend
            )
        elif mode == "HistoryAdaptive":
            if context.suite_id is Suite.WIDE:
                layout, state, history = _history_wide_transition(
                    context, prepared, index, state, history
                )
            else:
                layout, branches, state, history = _history_deep_transition(
                    context, prepared, index, state, history, selected_backend
                )
        else:
            # Canonical field codecs and current index, with a fixed H0 value.
            frozen_history = HistoryCommitment(index, h0)
            round_binding = RoundBinding(binding, frozen_history)
            history_layout = derive_history_layout(
                context, round_binding, round_index=index, base_length=len(state)
            )
            layout = history_layout
            if context.suite_id is Suite.WIDE:
                frame = RoundFrame(context, round_binding, history_layout, index, state)
                state = hash_bytes(
                    context.state_algorithm, DomainId.HISTORY_ROUND_FRAME, frame.to_bytes()
                )
            else:
                branches = execute_deep_tasks(
                    selected_backend,
                    _history_deep_tasks(context, round_binding, index, state, history_layout),
                )
                state = (
                    b"".join(branches)
                    if context.suite_id is Suite.DEEP_VECTOR
                    else hash_bytes(
                        context.state_algorithm,
                        DomainId.HISTORY_DEEP_FOLD,
                        DeepFoldFrame(context, index, branches).to_bytes(),
                    )
                )
            history = HistoryCommitment(index + 1, h0)
        if index + 1 >= parameters.target_round:
            window.append(state)
        if retain_trace:
            states.append(state)
            histories.append(history.to_bytes() if mode != "BindingFixed" else b"")
            layouts.append(layout.to_bytes())
            branches_kept.append(branches)
    official = forced is None and mode == "HistoryAdaptive"
    check_cancellation(cancellation)
    wire = None
    if official:
        header = PublicTrajectoryHeader(
            binding.cardinality, binding.anchor, binding.length_signature, parameters
        )
        wire = Digest(context, header, TrajectoryWindow(parameters, tuple(window))).to_bytes()
    return {
        "mode": mode,
        "canonical": official,
        "t": parameters.target_round,
        "k": parameters.state_count,
        "window": tuple(window),
        "wire": wire,
        "states": tuple(states),
        "histories": tuple(histories),
        "layouts": tuple(layouts),
        "branch_outputs": tuple(branches_kept),
    }
