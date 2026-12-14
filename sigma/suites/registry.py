"""Closed suite descriptors for the Sigma type system."""

from dataclasses import dataclass
from types import MappingProxyType

from sigma.spec.ids import (
    AlgorithmId,
    AnchorProfileId,
    CardinalityProfileId,
    DomainId,
    EvidenceId,
    InputProfileId,
    JointProfileId,
    LayoutProfileId,
    OutputProfileId,
    RoundProfileId,
    Suite,
    TrajectoryProfileId,
)


@dataclass(frozen=True)
class SuiteDescriptor:
    suite_id: Suite
    input_profile: InputProfileId
    anchor_profile: AnchorProfileId
    round_profile: RoundProfileId
    output_profile: OutputProfileId
    cardinality_profile: CardinalityProfileId
    joint_profile: JointProfileId
    layout_profile: LayoutProfileId
    trajectory_profile: TrajectoryProfileId
    anchor_algorithms: tuple[AlgorithmId, ...]
    joint_algorithms: tuple[AlgorithmId, ...]
    length_algorithm: AlgorithmId
    state_algorithm: AlgorithmId
    chunk_size: int
    state_size: int
    t_min: int
    t_max: int
    k_min: int
    k_max: int

    def __post_init__(self) -> None:
        enum_fields = (
            ("suite_id", self.suite_id, Suite),
            ("input_profile", self.input_profile, InputProfileId),
            ("anchor_profile", self.anchor_profile, AnchorProfileId),
            ("round_profile", self.round_profile, RoundProfileId),
            ("output_profile", self.output_profile, OutputProfileId),
            ("cardinality_profile", self.cardinality_profile, CardinalityProfileId),
            ("joint_profile", self.joint_profile, JointProfileId),
            ("layout_profile", self.layout_profile, LayoutProfileId),
            ("trajectory_profile", self.trajectory_profile, TrajectoryProfileId),
            ("length_algorithm", self.length_algorithm, AlgorithmId),
            ("state_algorithm", self.state_algorithm, AlgorithmId),
        )
        for name, value, expected_type in enum_fields:
            if not isinstance(value, expected_type):
                raise TypeError(f"{name} must be {expected_type.__name__}")
        for name, algorithms in (
            ("anchor_algorithms", self.anchor_algorithms),
            ("joint_algorithms", self.joint_algorithms),
        ):
            if not isinstance(algorithms, tuple) or not algorithms:
                raise ValueError(f"{name} must be a non-empty tuple")
            if any(not isinstance(algorithm, AlgorithmId) for algorithm in algorithms):
                raise TypeError(f"{name} must contain AlgorithmId values")
            if len(algorithms) != len(set(algorithms)):
                raise ValueError(f"{name} must contain unique values")
        for name, number, minimum, maximum in (
            ("chunk_size", self.chunk_size, 1, 1 << 30),
            ("state_size", self.state_size, 1, 4096),
            ("t_min", self.t_min, 0, 1_000_000),
            ("t_max", self.t_max, 0, 1_000_000),
            ("k_min", self.k_min, 1, 64),
            ("k_max", self.k_max, 1, 64),
        ):
            if isinstance(number, bool) or not isinstance(number, int):
                raise TypeError(f"{name} must be int")
            if not minimum <= number <= maximum:
                raise ValueError(f"{name} is out of range")
        if self.t_min > self.t_max:
            raise ValueError("target round range is invalid")
        if self.k_min > self.k_max:
            raise ValueError("state count range is invalid")


REFERENCE_ALGORITHMS = (
    AlgorithmId.SHA512,
    AlgorithmId.SHA3_512,
    AlgorithmId.BLAKE2B_512,
    AlgorithmId.SHAKE256_512,
)


WIDE = SuiteDescriptor(
    suite_id=Suite.WIDE,
    input_profile=InputProfileId.CANONICAL_BYTES,
    anchor_profile=AnchorProfileId.STREAM_WIDE,
    round_profile=RoundProfileId.WIDE_ONCE,
    output_profile=OutputProfileId.IMPLICIT_J,
    cardinality_profile=CardinalityProfileId.BYTE_LENGTH,
    joint_profile=JointProfileId.VECTOR,
    layout_profile=LayoutProfileId.SHAKE256_HISTORY_REJECTION,
    trajectory_profile=TrajectoryProfileId.HISTORY_FEEDBACK,
    anchor_algorithms=REFERENCE_ALGORITHMS,
    joint_algorithms=REFERENCE_ALGORITHMS,
    length_algorithm=AlgorithmId.SHA3_512,
    state_algorithm=AlgorithmId.SHA512,
    chunk_size=1 << 20,
    state_size=64,
    t_min=2,
    t_max=32,
    k_min=2,
    k_max=4,
)

DEEP = SuiteDescriptor(
    suite_id=Suite.DEEP,
    input_profile=InputProfileId.CANONICAL_BYTES,
    anchor_profile=AnchorProfileId.STREAM_WIDE,
    round_profile=RoundProfileId.DEEP,
    output_profile=OutputProfileId.IMPLICIT_J,
    cardinality_profile=CardinalityProfileId.BYTE_LENGTH,
    joint_profile=JointProfileId.VECTOR,
    layout_profile=LayoutProfileId.SHAKE256_HISTORY_REJECTION,
    trajectory_profile=TrajectoryProfileId.HISTORY_FEEDBACK,
    anchor_algorithms=REFERENCE_ALGORITHMS,
    joint_algorithms=REFERENCE_ALGORITHMS,
    length_algorithm=AlgorithmId.SHA3_512,
    state_algorithm=AlgorithmId.SHA512,
    chunk_size=1 << 20,
    state_size=64,
    t_min=2,
    t_max=32,
    k_min=2,
    k_max=4,
)

DEEP_VECTOR = SuiteDescriptor(
    suite_id=Suite.DEEP_VECTOR,
    input_profile=InputProfileId.CANONICAL_BYTES,
    anchor_profile=AnchorProfileId.STREAM_WIDE,
    round_profile=RoundProfileId.DEEP_VECTOR,
    output_profile=OutputProfileId.IMPLICIT_J,
    cardinality_profile=CardinalityProfileId.BYTE_LENGTH,
    joint_profile=JointProfileId.VECTOR,
    layout_profile=LayoutProfileId.SHAKE256_HISTORY_REJECTION,
    trajectory_profile=TrajectoryProfileId.HISTORY_FEEDBACK,
    anchor_algorithms=REFERENCE_ALGORITHMS,
    joint_algorithms=REFERENCE_ALGORITHMS,
    length_algorithm=AlgorithmId.SHA3_512,
    state_algorithm=AlgorithmId.SHA512,
    chunk_size=1 << 20,
    state_size=len(REFERENCE_ALGORITHMS) * 64,
    t_min=2,
    t_max=32,
    k_min=2,
    k_max=4,
)

_SUITES = MappingProxyType(
    {
        WIDE.suite_id: WIDE,
        DEEP.suite_id: DEEP,
        DEEP_VECTOR.suite_id: DEEP_VECTOR,
    }
)


@dataclass(frozen=True)
class EvidenceEnvelopeDescriptor:
    suite_id: EvidenceId
    output_profile: OutputProfileId
    domain: DomainId
    inner_output_profile: OutputProfileId

    def __post_init__(self) -> None:
        if not isinstance(self.suite_id, EvidenceId):
            raise TypeError("suite_id must be EvidenceId")
        if not isinstance(self.output_profile, OutputProfileId):
            raise TypeError("output_profile must be OutputProfileId")
        if not isinstance(self.domain, DomainId):
            raise TypeError("domain must be DomainId")
        if not isinstance(self.inner_output_profile, OutputProfileId):
            raise TypeError("inner_output_profile must be OutputProfileId")


EXPLICIT_AUDIT_ENVELOPE = EvidenceEnvelopeDescriptor(
    suite_id=EvidenceId.EXPLICIT_AUDIT,
    output_profile=OutputProfileId.EXPLICIT_BINDING,
    domain=DomainId.EXPLICIT_EVIDENCE,
    inner_output_profile=OutputProfileId.IMPLICIT_J,
)

_EVIDENCE_ENVELOPES = MappingProxyType(
    {
        EXPLICIT_AUDIT_ENVELOPE.suite_id: EXPLICIT_AUDIT_ENVELOPE,
    }
)


def get_suite(suite_id: Suite) -> SuiteDescriptor:
    if not isinstance(suite_id, Suite):
        raise TypeError("suite must be Suite")
    try:
        return _SUITES[suite_id]
    except KeyError as exc:
        raise ValueError("unregistered Sigma suite") from exc


def get_evidence_envelope(
    suite_id: EvidenceId,
) -> EvidenceEnvelopeDescriptor:
    try:
        return _EVIDENCE_ENVELOPES[suite_id]
    except KeyError as exc:
        raise ValueError("unregistered Sigma evidence envelope") from exc
