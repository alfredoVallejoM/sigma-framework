"""Causal history commitments and effective round bindings for Sigma."""
from __future__ import annotations
from sigma import _native, _values
from dataclasses import dataclass
from enum import IntEnum
from sigma.binding.types import MAX_U64, PersistentBinding
from sigma.spec.codec import decode_record, encode_record
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError, decode_uint, encode_uint
from sigma.spec.ids import ALGORITHM_OUTPUT_SIZE, AlgorithmId, DomainId, TrajectoryProfileId
_HISTORY_MAGIC = b'SIG3HIST'
_ROUND_BINDING_MAGIC = b'SIG3RDBD'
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
            raise TypeError('round_index must be int')
        if not 0 <= self.round_index <= MAX_U64:
            raise ValueError('round_index is out of range')
        if not isinstance(self.digest, bytes):
            raise TypeError('history digest must be bytes')
        if len(self.digest) != ALGORITHM_OUTPUT_SIZE:
            raise ValueError('history digest must match algorithm output size')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'HistoryCommitment':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class RoundBinding:
    """Effective round binding: persistent input identity plus causal history."""
    persistent: PersistentBinding
    history: HistoryCommitment

    def __post_init__(self) -> None:
        if not isinstance(self.persistent, PersistentBinding):
            raise TypeError('persistent must be PersistentBinding')
        if not isinstance(self.history, HistoryCommitment):
            raise TypeError('history must be HistoryCommitment')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'RoundBinding':
        return _values.decode(cls, data)

def _validate_history_context(context: Context, binding: PersistentBinding) -> None:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if context.trajectory_profile is not TrajectoryProfileId.HISTORY_FEEDBACK:
        raise ValueError('context does not use history feedback')
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if binding.anchor.suite_id != context.suite_id:
        raise ValueError('binding and context suites differ')
__all__ = ['HISTORY_ALGORITHM', 'HistoryCommitment', 'RoundBinding', 'history_seed', 'history_step']

def history_seed(context: Context, binding: PersistentBinding) -> HistoryCommitment:
    """Create H_0. No previous state exists at genesis."""
    _validate_history_context(context, binding)
    return _values.value('HistoryCommitment', *_native.private_call(202, blobs=(context.to_bytes(), binding.to_bytes())))

def history_step(context: Context, binding: PersistentBinding, history: HistoryCommitment, round_index: int, state: bytes) -> HistoryCommitment:
    """Advance H_i to H_(i+1) after round i consumed S_i.

    H_i commits to the strict past S_0..S_(i-1). The update consumes S_i only
    after the round-i binding has already been fixed, avoiding circularity.
    """
    _validate_history_context(context, binding)
    if not isinstance(history, HistoryCommitment):
        raise TypeError('history must be HistoryCommitment')
    if isinstance(round_index, bool) or not isinstance(round_index, int):
        raise TypeError('round_index must be int')
    if not 0 <= round_index < MAX_U64:
        raise ValueError('round_index is out of range')
    if history.round_index != round_index:
        raise ValueError('history does not belong to round_index')
    if not isinstance(state, bytes):
        raise TypeError('state must be bytes')
    if len(state) != context.state_size:
        raise ValueError('state width does not match context')
    return _values.value('HistoryCommitment', *_native.private_call(203, (round_index,), (context.to_bytes(), binding.to_bytes(), history.to_bytes(), state)))
