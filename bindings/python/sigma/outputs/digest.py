"""Canonical Sigma evidence and deliberately separated verification APIs."""
from __future__ import annotations
from sigma import _native, _values
import hmac
from dataclasses import dataclass
from enum import IntEnum
from sigma.binding import PersistentBinding, PublicTrajectoryHeader, TrajectoryWindow, derive_length_signature, derive_trajectory_parameters
from sigma.crypto.primitives import domain_tag
from sigma.rounds.evaluate import evaluate
from sigma.rounds.trajectory import DeepEvaluation, DeepVectorEvaluation, WideEvaluation, WindowEvaluation
from sigma.sources import CanonicalSource
from sigma.spec.codec import decode_record, encode_record, validate_record_prefix
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError, encode_uint
from sigma.spec.ids import DomainId, EvidenceId, OutputProfileId
_DIGEST_MAGIC = b'SIGMA3DG'
_AUDIT_MAGIC = b'SIGMA3EA'

class _DigestField(IntEnum):
    PROFILE = 1
    DOMAIN = 2
    CONTEXT = 3
    HEADER = 4
    WINDOW = 5

class _AuditField(IntEnum):
    SUITE = 1
    PROFILE = 2
    DOMAIN = 3
    DIGEST = 4
    BINDING = 5

@dataclass(frozen=True)
class Digest:
    context: Context
    header: PublicTrajectoryHeader
    window: TrajectoryWindow

    def __post_init__(self) -> None:
        if not isinstance(self.context, Context):
            raise TypeError('context must be Context')
        if not isinstance(self.header, PublicTrajectoryHeader):
            raise TypeError('header must be PublicTrajectoryHeader')
        if not isinstance(self.window, TrajectoryWindow):
            raise TypeError('window must be TrajectoryWindow')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> Digest:
        return _values.decode(cls, data)

@dataclass(frozen=True)
class ExplicitAuditEvidence:
    """Separate audit envelope; never confused with the IMPLICIT_J digest."""
    digest: Digest
    binding: PersistentBinding

    def __post_init__(self) -> None:
        if not isinstance(self.digest, Digest):
            raise TypeError('digest must be Digest')
        if not isinstance(self.binding, PersistentBinding):
            raise TypeError('binding must be PersistentBinding')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> ExplicitAuditEvidence:
        return _values.decode(cls, data)

@dataclass(frozen=True)
class StructureVerification:
    evidence: Digest
    structure_valid: bool = True
    message_binding_verified: bool = False
Evaluation = WideEvaluation | DeepEvaluation | DeepVectorEvaluation | WindowEvaluation

def digest_from_evaluation(evaluation: Evaluation) -> Digest:
    if not isinstance(evaluation, (WideEvaluation, WindowEvaluation, DeepEvaluation, DeepVectorEvaluation)):
        raise TypeError('evaluation must be a Sigma evaluation')
    return Digest(evaluation.context, evaluation.header, evaluation.window)

def verify_structure(data: bytes) -> StructureVerification:
    """Parse syntax only; this never makes a message-binding claim."""
    return StructureVerification(Digest.from_bytes(data))


def verify_prepared(evaluation: Evaluation, evidence: Digest) -> bool:
    expected = digest_from_evaluation(evaluation).to_bytes()
    return bool(_native.private_call(17, blobs=(expected, evidence.to_bytes()))[0][0])


def _evaluate_for_context(context: Context, source: CanonicalSource) -> WindowEvaluation:
    from sigma.rounds.trajectory import _evaluate_owned
    evaluation, owner = _evaluate_owned(source, context, retain_trace=False)
    owner.close()
    return evaluation


def verify_full(source: CanonicalSource, evidence: Digest, *, expected_context: Context) -> bool:
    """Recompute the digest after checking the explicit expected context."""
    if not isinstance(source, CanonicalSource):
        raise TypeError("source must be CanonicalSource")
    if not isinstance(evidence, Digest):
        raise TypeError("evidence must be Digest")
    if not isinstance(expected_context, Context):
        raise TypeError("expected_context must be Context")
    if evidence.context != expected_context:
        return False
    from sigma.rounds.trajectory import _evaluate_owned
    evaluation, owner = _evaluate_owned(source, expected_context, retain_trace=False)
    with owner:
        return verify_prepared(evaluation, evidence)


def verify_explicit_full(source: CanonicalSource, evidence: ExplicitAuditEvidence, *, expected_context: Context) -> bool:
    """Verify the complete digest and the explicitly published binding."""
    if not isinstance(evidence, ExplicitAuditEvidence):
        raise TypeError("evidence must be ExplicitAuditEvidence")
    if not isinstance(expected_context, Context):
        raise TypeError("expected_context must be Context")
    if evidence.digest.context != expected_context:
        return False
    from sigma.rounds.trajectory import _evaluate_owned
    evaluation, owner = _evaluate_owned(source, expected_context, retain_trace=False)
    with owner:
        matches = _native.private_call(17, blobs=(evaluation.prepared.binding.to_bytes(), evidence.binding.to_bytes()))[0][0]
        return bool(matches) and verify_prepared(evaluation, evidence.digest)
