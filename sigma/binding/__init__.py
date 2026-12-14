"""Typed Sigma persistent-identity and history-feedback objects."""

from .history import (
    HISTORY_ALGORITHM,
    HistoryCommitment,
    RoundBinding,
    history_seed,
    history_step,
)
from .parameters import ByteReader, derive_trajectory_parameters, sample_uniform
from .prepare import (
    MessageSink,
    PreparedBinding,
    derive_length_signature,
    prepare_anchor,
    prepare_binding,
    prepare_input,
)
from .types import (
    Anchor,
    CardinalityDescriptor,
    JointSignature,
    LengthSignature,
    PersistentBinding,
    PublicTrajectoryHeader,
    TrajectoryParameters,
    TrajectoryWindow,
)

__all__ = [
    "HISTORY_ALGORITHM",
    "Anchor",
    "ByteReader",
    "CardinalityDescriptor",
    "HistoryCommitment",
    "JointSignature",
    "LengthSignature",
    "MessageSink",
    "PersistentBinding",
    "PreparedBinding",
    "PublicTrajectoryHeader",
    "RoundBinding",
    "TrajectoryParameters",
    "TrajectoryWindow",
    "derive_length_signature",
    "derive_trajectory_parameters",
    "history_seed",
    "history_step",
    "prepare_anchor",
    "prepare_binding",
    "prepare_input",
    "sample_uniform",
]
