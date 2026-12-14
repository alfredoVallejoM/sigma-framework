"""Canonical Sigma evidence and deliberately separated verification APIs."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from enum import IntEnum

from sigma.binding import (
    PersistentBinding,
    PublicTrajectoryHeader,
    TrajectoryWindow,
    derive_length_signature,
    derive_trajectory_parameters,
)
from sigma.crypto.primitives import domain_tag
from sigma.rounds.evaluate import evaluate
from sigma.rounds.trajectory import (
    DeepEvaluation,
    DeepVectorEvaluation,
    WideEvaluation,
    WindowEvaluation,
)
from sigma.sources import CanonicalSource
from sigma.spec.codec import decode_record, encode_record, validate_record_prefix
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError, encode_uint
from sigma.spec.ids import DomainId, EvidenceId, OutputProfileId

_DIGEST_MAGIC = b"SIGMA3DG"
_AUDIT_MAGIC = b"SIGMA3EA"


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
            raise TypeError("context must be Context")
        if not isinstance(self.header, PublicTrajectoryHeader):
            raise TypeError("header must be PublicTrajectoryHeader")
        if not isinstance(self.window, TrajectoryWindow):
            raise TypeError("window must be TrajectoryWindow")
        if self.context.output_profile is not OutputProfileId.IMPLICIT_J:
            raise ValueError("Digest requires IMPLICIT_J context")
        if self.header.anchor.suite_id != self.context.suite_id:
            raise ValueError("header and context suites differ")
        expected_length_signature = derive_length_signature(
            self.context,
            self.header.cardinality,
        )
        if self.header.length_signature != expected_length_signature:
            raise ValueError("header length signature does not match context")
        if self.header.parameters != self.window.parameters:
            raise ValueError("header and window parameters differ")
        if any(len(state) != self.context.state_size for state in self.window.states):
            raise ValueError("window state size does not match context")

    def to_bytes(self) -> bytes:
        return encode_record(
            _DIGEST_MAGIC,
            (
                (_DigestField.PROFILE, encode_uint(OutputProfileId.IMPLICIT_J, 2)),
                (_DigestField.DOMAIN, domain_tag(DomainId.EVIDENCE)),
                (_DigestField.CONTEXT, self.context.to_bytes()),
                (_DigestField.HEADER, self.header.to_bytes()),
                (_DigestField.WINDOW, self.window.to_bytes()),
            ),
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> Digest:
        validate_record_prefix(
            data,
            magic=_DIGEST_MAGIC,
            expected_fields=(
                (
                    int(_DigestField.PROFILE),
                    encode_uint(OutputProfileId.IMPLICIT_J, 2),
                ),
                (
                    int(_DigestField.DOMAIN),
                    domain_tag(DomainId.EVIDENCE),
                ),
            ),
        )
        fields = decode_record(
            data,
            magic=_DIGEST_MAGIC,
            allowed_tags=frozenset(int(field) for field in _DigestField),
        )
        try:
            if fields[_DigestField.PROFILE] != encode_uint(OutputProfileId.IMPLICIT_J, 2):
                raise ValueError("unexpected output profile")
            if fields[_DigestField.DOMAIN] != domain_tag(DomainId.EVIDENCE):
                raise ValueError("unexpected evidence domain")
            return cls(
                Context.from_bytes(fields[_DigestField.CONTEXT]),
                PublicTrajectoryHeader.from_bytes(fields[_DigestField.HEADER]),
                TrajectoryWindow.from_bytes(fields[_DigestField.WINDOW]),
            )
        except DecodeError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise DecodeError("invalid Sigma digest") from exc


@dataclass(frozen=True)
class ExplicitAuditEvidence:
    """Separate audit envelope; never confused with the IMPLICIT_J digest."""

    digest: Digest
    binding: PersistentBinding

    def __post_init__(self) -> None:
        if not isinstance(self.digest, Digest):
            raise TypeError("digest must be Digest")
        if not isinstance(self.binding, PersistentBinding):
            raise TypeError("binding must be PersistentBinding")
        header = self.digest.header
        if (
            header.anchor != self.binding.anchor
            or header.cardinality != self.binding.cardinality
            or header.length_signature != self.binding.length_signature
        ):
            raise ValueError("explicit binding does not match public header")
        if (
            derive_trajectory_parameters(self.digest.context, self.binding)
            != self.digest.header.parameters
        ):
            raise ValueError("explicit binding derives different trajectory parameters")

    def to_bytes(self) -> bytes:
        return encode_record(
            _AUDIT_MAGIC,
            (
                (_AuditField.SUITE, encode_uint(EvidenceId.EXPLICIT_AUDIT, 2)),
                (_AuditField.PROFILE, encode_uint(OutputProfileId.EXPLICIT_BINDING, 2)),
                (
                    _AuditField.DOMAIN,
                    domain_tag(DomainId.EXPLICIT_EVIDENCE),
                ),
                (_AuditField.DIGEST, self.digest.to_bytes()),
                (_AuditField.BINDING, self.binding.to_bytes()),
            ),
        )

    @classmethod
    def from_bytes(cls, data: bytes) -> ExplicitAuditEvidence:
        validate_record_prefix(
            data,
            magic=_AUDIT_MAGIC,
            expected_fields=(
                (
                    int(_AuditField.SUITE),
                    encode_uint(EvidenceId.EXPLICIT_AUDIT, 2),
                ),
                (
                    int(_AuditField.PROFILE),
                    encode_uint(OutputProfileId.EXPLICIT_BINDING, 2),
                ),
                (
                    int(_AuditField.DOMAIN),
                    domain_tag(DomainId.EXPLICIT_EVIDENCE),
                ),
            ),
        )
        fields = decode_record(
            data,
            magic=_AUDIT_MAGIC,
            allowed_tags=frozenset(int(field) for field in _AuditField),
        )
        try:
            if fields[_AuditField.SUITE] != encode_uint(EvidenceId.EXPLICIT_AUDIT, 2):
                raise ValueError("unexpected explicit audit suite")
            if fields[_AuditField.PROFILE] != encode_uint(OutputProfileId.EXPLICIT_BINDING, 2):
                raise ValueError("unexpected audit profile")
            if fields[_AuditField.DOMAIN] != domain_tag(DomainId.EXPLICIT_EVIDENCE):
                raise ValueError("unexpected evidence domain")
            return cls(
                Digest.from_bytes(fields[_AuditField.DIGEST]),
                PersistentBinding.from_bytes(fields[_AuditField.BINDING]),
            )
        except DecodeError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise DecodeError("invalid explicit audit evidence") from exc


@dataclass(frozen=True)
class StructureVerification:
    evidence: Digest
    structure_valid: bool = True
    message_binding_verified: bool = False


Evaluation = WideEvaluation | DeepEvaluation | DeepVectorEvaluation | WindowEvaluation


def digest_from_evaluation(evaluation: Evaluation) -> Digest:
    if not isinstance(
        evaluation,
        (
            WideEvaluation,
            WindowEvaluation,
            WindowEvaluation,
            DeepEvaluation,
            DeepVectorEvaluation,
        ),
    ):
        raise TypeError("evaluation must be a Sigma evaluation")
    return Digest(evaluation.context, evaluation.header, evaluation.window)


def verify_structure(data: bytes) -> StructureVerification:
    """Parse syntax only; this never makes a message-binding claim."""

    return StructureVerification(Digest.from_bytes(data))


def verify_prepared(evaluation: Evaluation, evidence: Digest) -> bool:
    expected = digest_from_evaluation(evaluation).to_bytes()
    return hmac.compare_digest(expected, evidence.to_bytes())


def _evaluate_for_context(context: Context, source: CanonicalSource) -> WindowEvaluation:
    return evaluate(context, source, retain_trace=False)


def verify_full(source: CanonicalSource, evidence: Digest, *, expected_context: Context) -> bool:
    """Recompute binding and the complete public window from canonical bytes."""

    if not isinstance(source, CanonicalSource):
        raise TypeError("source must be CanonicalSource")
    if not isinstance(evidence, Digest):
        raise TypeError("evidence must be Digest")
    if not isinstance(expected_context, Context):
        raise TypeError("expected_context must be Context")
    if evidence.context != expected_context:
        return False
    evaluation = _evaluate_for_context(expected_context, source)
    return verify_prepared(evaluation, evidence)


def verify_explicit_full(
    source: CanonicalSource, evidence: ExplicitAuditEvidence, *, expected_context: Context
) -> bool:
    """Verify both public trajectory and the explicitly published internal binding."""

    if not isinstance(evidence, ExplicitAuditEvidence):
        raise TypeError("evidence must be ExplicitAuditEvidence")
    if not isinstance(expected_context, Context):
        raise TypeError("expected_context must be Context")
    if evidence.digest.context != expected_context:
        return False
    evaluation = _evaluate_for_context(expected_context, source)
    return hmac.compare_digest(
        evaluation.prepared.binding.to_bytes(), evidence.binding.to_bytes()
    ) and verify_prepared(evaluation, evidence.digest)
