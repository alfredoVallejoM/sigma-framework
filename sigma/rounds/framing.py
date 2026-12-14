"""Canonical history-feedback frame builders for Sigma."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from sigma.binding import RoundBinding, derive_length_signature
from sigma.binding.prepare import PreparedBinding
from sigma.binding.types import MAX_U64, PersistentBinding
from sigma.layout import (
    HistoryLayoutPlan,
    LayoutPlan,
    derive_history_layout,
    derive_layout,
    iter_placed_binding,
    iter_placed_round_binding,
    placed_binding_length,
)
from sigma.sources import CanonicalSource
from sigma.spec.codec import encode_bytes_sequence
from sigma.spec.context import Context
from sigma.spec.encoding import encode_uint
from sigma.spec.ids import (
    ALGORITHM_OUTPUT_SIZE,
    AlgorithmId,
    DomainId,
    LayoutKind,
    RoundProfileId,
    TrajectoryProfileId,
)
from sigma.spec.transcript import TranscriptSink, TranscriptWriter, encode_transcript

MAX_MATERIALIZED_FRAME = 1 << 20


def _validate_persistent_binding(context: Context, binding: PersistentBinding) -> None:
    if not isinstance(context, Context):
        raise TypeError("context must be Context")
    if not isinstance(binding, PersistentBinding):
        raise TypeError("binding must be PersistentBinding")
    if binding.anchor.suite_id != context.suite_id:
        raise ValueError("binding and context suites differ")
    if binding.length_signature != derive_length_signature(context, binding.cardinality):
        raise ValueError("binding length signature does not match context")


def _validate_index(index: int) -> None:
    if isinstance(index, bool) or not isinstance(index, int):
        raise TypeError("round_index must be int")
    if not 0 <= index <= MAX_U64:
        raise ValueError("round_index is out of range")


def _validate_canonical_layout(
    context: Context,
    binding: PersistentBinding,
    layout: LayoutPlan,
    *,
    kind: LayoutKind,
    round_index: int,
    base_length: int,
) -> None:
    expected = derive_layout(
        context,
        binding,
        kind=kind,
        round_index=round_index,
        base_length=base_length,
    )
    if layout != expected:
        raise ValueError("layout is not canonical for context and binding")


@dataclass(frozen=True)
class InitFrame:
    context: Context
    prepared: PreparedBinding
    layout: LayoutPlan
    source: CanonicalSource

    def __post_init__(self) -> None:
        if not isinstance(self.prepared, PreparedBinding):
            raise TypeError("prepared must be PreparedBinding")
        _validate_persistent_binding(self.context, self.prepared.binding)
        if not isinstance(self.layout, LayoutPlan):
            raise TypeError("layout must be LayoutPlan")
        if self.layout.kind is not LayoutKind.INIT:
            raise ValueError("init frame requires INIT layout")
        if not isinstance(self.source, CanonicalSource):
            raise TypeError("source must be CanonicalSource")
        if self.layout.base_length != self.source.byte_length:
            raise ValueError("init layout length does not match source")
        if self.prepared.binding.cardinality.byte_length != self.source.byte_length:
            raise ValueError("binding cardinality does not match source")
        _validate_canonical_layout(
            self.context,
            self.prepared.binding,
            self.layout,
            kind=LayoutKind.INIT,
            round_index=0,
            base_length=self.source.byte_length,
        )

    @property
    def encoded_length(self) -> int:
        placed_length = placed_binding_length(self.prepared.binding, self.layout)
        return (
            12
            + (10 + len(self.context.to_bytes()))
            + (10 + len(self.layout.to_bytes()))
            + (10 + placed_length)
        )

    def write_to(self, sink: TranscriptSink) -> None:
        source_digest = hashlib.sha256()

        def checked_chunks():
            for chunk in self.source.iter_chunks(self.context.chunk_size):
                source_digest.update(chunk)
                yield chunk

        writer = TranscriptWriter(sink, DomainId.INIT_FRAME)
        writer.write_bytes(1, self.context.to_bytes())
        writer.write_bytes(2, self.layout.to_bytes())
        writer.write_field(
            3,
            placed_binding_length(self.prepared.binding, self.layout),
            iter_placed_binding(
                checked_chunks(),
                self.prepared.binding,
                self.layout,
            ),
        )
        if source_digest.digest() != self.prepared.source_sha256:
            raise ValueError("init source content does not match prepared binding")
        writer.finish()

    def to_bytes(self) -> bytes:
        if self.encoded_length > MAX_MATERIALIZED_FRAME:
            raise ValueError("init frame is too large to materialize")

        class Sink:
            def __init__(self) -> None:
                self.buffer = io.BytesIO()

            def update(self, data: bytes) -> None:
                self.buffer.write(data)

        sink = Sink()
        self.write_to(sink)
        return sink.buffer.getvalue()


def _validate_context_binding(context: Context, binding: RoundBinding) -> None:
    if not isinstance(context, Context):
        raise TypeError("context must be Context")
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError("context does not use history feedback")
    if not isinstance(binding, RoundBinding):
        raise TypeError("binding must be RoundBinding")
    if binding.persistent.anchor.suite_id != context.suite_id:
        raise ValueError("round binding and context suites differ")
    if binding.persistent.length_signature != derive_length_signature(
        context, binding.persistent.cardinality
    ):
        raise ValueError("round binding length signature does not match context")


def _validate_layout(
    context: Context,
    binding: RoundBinding,
    layout: HistoryLayoutPlan,
    *,
    round_index: int,
    base_length: int,
) -> None:
    expected = derive_history_layout(
        context,
        binding,
        round_index=round_index,
        base_length=base_length,
    )
    if layout != expected:
        raise ValueError("history layout is not canonical for round binding")


@dataclass(frozen=True)
class RoundFrame:
    context: Context
    binding: RoundBinding
    layout: HistoryLayoutPlan
    round_index: int
    state: bytes

    def __post_init__(self) -> None:
        _validate_context_binding(self.context, self.binding)
        _validate_index(self.round_index)
        if self.binding.history.round_index != self.round_index:
            raise ValueError("history and frame round indices differ")
        if not isinstance(self.state, bytes):
            raise TypeError("state must be bytes")
        if len(self.state) != self.context.state_size:
            raise ValueError("state size does not match context")
        if self.layout.base_length != len(self.state):
            raise ValueError("layout length does not match state")
        _validate_layout(
            self.context,
            self.binding,
            self.layout,
            round_index=self.round_index,
            base_length=len(self.state),
        )

    def to_bytes(self) -> bytes:
        placed = b"".join(iter_placed_round_binding((self.state,), self.binding, self.layout))
        return encode_transcript(
            DomainId.HISTORY_ROUND_FRAME,
            (
                (1, self.context.to_bytes()),
                (2, encode_uint(self.round_index, 8)),
                (3, self.layout.to_bytes()),
                (4, placed),
            ),
        )


@dataclass(frozen=True)
class VectorRoundFrame:
    context: Context
    binding: RoundBinding
    layout: HistoryLayoutPlan
    round_index: int
    vector: bytes

    def __post_init__(self) -> None:
        _validate_context_binding(self.context, self.binding)
        _validate_index(self.round_index)
        if self.binding.history.round_index != self.round_index:
            raise ValueError("history and frame round indices differ")
        if not isinstance(self.vector, bytes) or not self.vector:
            raise ValueError("vector must be non-empty bytes")
        expected = len(self.context.joint_algorithms) * ALGORITHM_OUTPUT_SIZE
        if len(self.vector) != expected:
            raise ValueError("vector width does not match joint algorithms")
        if self.layout.base_length != len(self.vector):
            raise ValueError("layout length does not match vector")
        _validate_layout(
            self.context,
            self.binding,
            self.layout,
            round_index=self.round_index,
            base_length=len(self.vector),
        )

    def to_bytes(self) -> bytes:
        placed = b"".join(iter_placed_round_binding((self.vector,), self.binding, self.layout))
        return encode_transcript(
            DomainId.HISTORY_VECTOR_ROUND_FRAME,
            (
                (1, self.context.to_bytes()),
                (2, encode_uint(self.round_index, 8)),
                (3, self.layout.to_bytes()),
                (4, placed),
            ),
        )


StateFrame = RoundFrame | VectorRoundFrame


@dataclass(frozen=True)
class DeepBranchFrame:
    context: Context
    round_index: int
    branch_index: int
    algorithm: AlgorithmId
    state_frame: StateFrame

    def __post_init__(self) -> None:
        if not isinstance(self.context, Context):
            raise TypeError("context must be Context")
        _validate_index(self.round_index)
        if isinstance(self.branch_index, bool) or not isinstance(self.branch_index, int):
            raise TypeError("branch_index must be int")
        if not 0 <= self.branch_index < len(self.context.joint_algorithms):
            raise ValueError("branch_index is out of range")
        if not isinstance(self.algorithm, AlgorithmId):
            raise TypeError("algorithm must be AlgorithmId")
        if self.context.joint_algorithms[self.branch_index] is not self.algorithm:
            raise ValueError("branch algorithm does not match context")
        expected_type = (
            RoundFrame if self.context.round_profile is RoundProfileId.DEEP else VectorRoundFrame
        )
        if self.context.round_profile not in (
            RoundProfileId.DEEP,
            RoundProfileId.DEEP_VECTOR,
        ):
            raise ValueError("history branch frame requires a Deep profile")
        if not isinstance(self.state_frame, expected_type):
            raise TypeError(f"state_frame must be {expected_type.__name__}")
        if self.state_frame.context != self.context:
            raise ValueError("state frame context differs from branch context")
        if self.state_frame.round_index != self.round_index:
            raise ValueError("state frame round differs from branch round")

    def to_bytes(self) -> bytes:
        return encode_transcript(
            DomainId.HISTORY_DEEP_BRANCH_FRAME,
            (
                (1, self.context.to_bytes()),
                (2, encode_uint(self.round_index, 8)),
                (3, encode_uint(self.branch_index, 2)),
                (4, encode_uint(self.algorithm, 2)),
                (5, self.state_frame.to_bytes()),
            ),
        )


@dataclass(frozen=True)
class DeepFoldFrame:
    context: Context
    round_index: int
    branches: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.context, Context):
            raise TypeError("context must be Context")
        if self.context.round_profile is not RoundProfileId.DEEP:
            raise ValueError("history fold frame requires Deep scalar profile")
        _validate_index(self.round_index)
        if not isinstance(self.branches, tuple):
            raise TypeError("branches must be tuple")
        if len(self.branches) != len(self.context.joint_algorithms):
            raise ValueError("branches must match joint algorithms")
        if any(
            not isinstance(value, bytes) or len(value) != ALGORITHM_OUTPUT_SIZE
            for value in self.branches
        ):
            raise ValueError("branch width does not match algorithm output size")

    def to_bytes(self) -> bytes:
        return encode_transcript(
            DomainId.HISTORY_DEEP_FOLD,
            (
                (1, self.context.to_bytes()),
                (2, encode_uint(self.round_index, 8)),
                (3, encode_bytes_sequence(self.branches)),
            ),
        )


__all__ = [
    "DeepBranchFrame",
    "DeepFoldFrame",
    "RoundFrame",
    "StateFrame",
    "VectorRoundFrame",
]
