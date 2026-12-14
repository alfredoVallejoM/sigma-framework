"""Causal history commitments and effective round bindings for Sigma."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from sigma.binding.types import MAX_U64, PersistentBinding
from sigma.crypto.primitives import hash_bytes
from sigma.spec.codec import decode_record, encode_record
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError, decode_uint, encode_uint
from sigma.spec.ids import (
    ALGORITHM_OUTPUT_SIZE,
    AlgorithmId,
    DomainId,
    TrajectoryProfileId,
)
from sigma.spec.transcript import encode_transcript

_HISTORY_MAGIC = b"SIG3HIST"
_ROUND_BINDING_MAGIC = b"SIG3RDBD"
HISTORY_ALGORITHM = AlgorithmId.SHA3_512


class _HistoryField(IntEnum):
    ROUND_INDEX = 1
    DIGEST = 2


class _RoundBindingField(IntEnum):
    PERSISTENT = 1
    HISTORY = 2


@dataclass(frozen=True)
class HistoryCommitment:
    """Commitment to the strict trajectory prefix before one round."""

    round_index: int
    digest: bytes

    def __post_init__(self) -> None:
        if isinstance(self.round_index, bool) or not isinstance(self.round_index, int):
            raise TypeError("round_index must be int")
        if not 0 <= self.round_index <= MAX_U64:
            raise ValueError("round_index is out of range")
        if not isinstance(self.digest, bytes):
            raise TypeError("history digest must be bytes")
        if len(self.digest) != ALGORITHM_OUTPUT_SIZE:
            raise ValueError("history digest must match algorithm output size")

    def to_bytes(self) -> bytes:
        return encode_record(
            _HISTORY_MAGIC,
            (
                (_HistoryField.ROUND_INDEX, encode_uint(self.round_index, 8)),
                (_HistoryField.DIGEST, self.digest),
            ),
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> "HistoryCommitment":
        fields = decode_record(
            data,
            magic=_HISTORY_MAGIC,
            allowed_tags=frozenset(int(field) for field in _HistoryField),
        )
        try:
            return cls(
                decode_uint(fields[_HistoryField.ROUND_INDEX], 8),
                fields[_HistoryField.DIGEST],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise DecodeError("invalid history commitment") from exc


@dataclass(frozen=True)
class RoundBinding:
    """Effective round binding: persistent input identity plus causal history."""

    persistent: PersistentBinding
    history: HistoryCommitment

    def __post_init__(self) -> None:
        if not isinstance(self.persistent, PersistentBinding):
            raise TypeError("persistent must be PersistentBinding")
        if not isinstance(self.history, HistoryCommitment):
            raise TypeError("history must be HistoryCommitment")

    def to_bytes(self) -> bytes:
        return encode_record(
            _ROUND_BINDING_MAGIC,
            (
                (_RoundBindingField.PERSISTENT, self.persistent.to_bytes()),
                (_RoundBindingField.HISTORY, self.history.to_bytes()),
            ),
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> "RoundBinding":
        fields = decode_record(
            data,
            magic=_ROUND_BINDING_MAGIC,
            allowed_tags=frozenset(int(field) for field in _RoundBindingField),
        )
        try:
            return cls(
                PersistentBinding.from_bytes(fields[_RoundBindingField.PERSISTENT]),
                HistoryCommitment.from_bytes(fields[_RoundBindingField.HISTORY]),
            )
        except DecodeError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise DecodeError("invalid round binding") from exc


def _validate_history_context(
    context: Context,
    binding: PersistentBinding,
) -> None:
    if not isinstance(context, Context):
        raise TypeError("context must be Context")
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError("context does not use history feedback")
    if not isinstance(binding, PersistentBinding):
        raise TypeError("binding must be PersistentBinding")
    if binding.anchor.suite_id != context.suite_id:
        raise ValueError("binding and context suites differ")


def history_seed(
    context: Context,
    binding: PersistentBinding,
) -> HistoryCommitment:
    """Create H_0. No previous state exists at genesis."""

    _validate_history_context(context, binding)
    transcript = encode_transcript(
        DomainId.HISTORY_SEED,
        (
            (1, context.to_bytes()),
            (2, binding.to_bytes()),
        ),
    )
    return HistoryCommitment(
        0,
        hash_bytes(HISTORY_ALGORITHM, DomainId.HISTORY_SEED, transcript),
    )


def history_step(
    context: Context,
    binding: PersistentBinding,
    history: HistoryCommitment,
    round_index: int,
    state: bytes,
) -> HistoryCommitment:
    """Advance H_i to H_(i+1) after round i consumed S_i.

    H_i commits to the strict past S_0..S_(i-1). The update consumes S_i only
    after the round-i binding has already been fixed, avoiding circularity.
    """

    _validate_history_context(context, binding)
    if not isinstance(history, HistoryCommitment):
        raise TypeError("history must be HistoryCommitment")
    if isinstance(round_index, bool) or not isinstance(round_index, int):
        raise TypeError("round_index must be int")
    if not 0 <= round_index < MAX_U64:
        raise ValueError("round_index is out of range")
    if history.round_index != round_index:
        raise ValueError("history does not belong to round_index")
    if not isinstance(state, bytes):
        raise TypeError("state must be bytes")
    if len(state) != context.state_size:
        raise ValueError("state width does not match context")

    transcript = encode_transcript(
        DomainId.HISTORY_STEP,
        (
            (1, context.to_bytes()),
            (2, binding.to_bytes()),
            (3, encode_uint(round_index, 8)),
            (4, history.to_bytes()),
            (5, state),
        ),
    )
    return HistoryCommitment(
        round_index + 1,
        hash_bytes(HISTORY_ALGORITHM, DomainId.HISTORY_STEP, transcript),
    )


__all__ = [
    "HISTORY_ALGORITHM",
    "HistoryCommitment",
    "RoundBinding",
    "history_seed",
    "history_step",
]
