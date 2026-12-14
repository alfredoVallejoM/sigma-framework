"""Immutable pre-input context for the Sigma family."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from sigma.spec.codec import decode_record, encode_record
from sigma.spec.encoding import (
    DecodeError,
    decode_u16_sequence,
    decode_uint,
    encode_u16_sequence,
    encode_uint,
)
from sigma.spec.ids import (
    AlgorithmId,
    AnchorProfileId,
    CardinalityProfileId,
    InputProfileId,
    JointProfileId,
    LayoutProfileId,
    OutputProfileId,
    RoundProfileId,
    Suite,
    TrajectoryProfileId,
)
from sigma.suites.registry import get_suite

CONTEXT_MAGIC = b"SIGMACT3"
MAX_CONTEXT_COMPONENT_BYTES = 4096
MAX_STATE_SIZE = 4096
MAX_TARGET_ROUND = 1_000_000
MAX_STATE_COUNT = 64


class ContextFieldId(IntEnum):
    SUITE = 1
    INPUT_PROFILE = 2
    ANCHOR_PROFILE = 3
    ROUND_PROFILE = 4
    OUTPUT_PROFILE = 5
    CARDINALITY_PROFILE = 6
    JOINT_PROFILE = 7
    LAYOUT_PROFILE = 8
    TRAJECTORY_PROFILE = 9
    ANCHOR_ALGORITHMS = 10
    JOINT_ALGORITHMS = 11
    STATE_ALGORITHM = 12
    BRANCH_COUNT = 13
    CHUNK_SIZE = 14
    STATE_SIZE = 15
    T_MIN = 16
    T_MAX = 17
    K_MIN = 18
    K_MAX = 19
    SALT = 20
    CHALLENGE = 21
    APPLICATION_CONTEXT = 22
    LENGTH_ALGORITHM = 23


_FIELDS = frozenset(int(field) for field in ContextFieldId)


@dataclass(frozen=True)
class Context:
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
    branch_count: int
    chunk_size: int
    state_size: int
    t_min: int
    t_max: int
    k_min: int
    k_max: int
    salt: bytes
    challenge: bytes
    application_context: bytes

    def __post_init__(self) -> None:
        enum_fields = (
            ("suite_id", Suite),
            ("input_profile", InputProfileId),
            ("anchor_profile", AnchorProfileId),
            ("round_profile", RoundProfileId),
            ("output_profile", OutputProfileId),
            ("cardinality_profile", CardinalityProfileId),
            ("joint_profile", JointProfileId),
            ("layout_profile", LayoutProfileId),
            ("trajectory_profile", TrajectoryProfileId),
            ("length_algorithm", AlgorithmId),
            ("state_algorithm", AlgorithmId),
        )
        for name, enum_type in enum_fields:
            if not isinstance(getattr(self, name), enum_type):
                raise TypeError(f"{name} must be {enum_type.__name__}")
        for name in ("anchor_algorithms", "joint_algorithms"):
            values = getattr(self, name)
            if not isinstance(values, tuple) or not values:
                raise ValueError(f"{name} must be a non-empty tuple")
            if any(not isinstance(value, AlgorithmId) for value in values):
                raise TypeError(f"{name} must contain AlgorithmId values")
            if len(values) != len(set(values)):
                raise ValueError(f"{name} must not contain duplicates")
        integer_ranges = (
            ("branch_count", 1, 64),
            ("chunk_size", 0, 1 << 30),
            ("state_size", 1, MAX_STATE_SIZE),
            ("t_min", 0, MAX_TARGET_ROUND),
            ("t_max", 0, MAX_TARGET_ROUND),
            ("k_min", 1, MAX_STATE_COUNT),
            ("k_max", 1, MAX_STATE_COUNT),
        )
        for name, minimum, maximum in integer_ranges:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f"{name} must be int")
            if not minimum <= value <= maximum:
                raise ValueError(f"{name} is out of range")
        if self.t_min > self.t_max or self.k_min > self.k_max:
            raise ValueError("trajectory parameter range is inverted")
        if self.branch_count != len(self.anchor_algorithms):
            raise ValueError("branch_count must match anchor_algorithms")
        for name in ("salt", "challenge", "application_context"):
            value = getattr(self, name)
            if not isinstance(value, bytes):
                raise TypeError(f"{name} must be bytes")
            if len(value) > MAX_CONTEXT_COMPONENT_BYTES:
                raise ValueError(f"{name} is too large")
        descriptor = get_suite(self.suite_id)
        expected = (
            descriptor.input_profile,
            descriptor.anchor_profile,
            descriptor.round_profile,
            descriptor.output_profile,
            descriptor.cardinality_profile,
            descriptor.joint_profile,
            descriptor.layout_profile,
            descriptor.trajectory_profile,
            descriptor.anchor_algorithms,
            descriptor.joint_algorithms,
            descriptor.length_algorithm,
            descriptor.state_algorithm,
            len(descriptor.anchor_algorithms),
            descriptor.chunk_size,
            descriptor.state_size,
            descriptor.t_min,
            descriptor.t_max,
            descriptor.k_min,
            descriptor.k_max,
        )
        actual = (
            self.input_profile,
            self.anchor_profile,
            self.round_profile,
            self.output_profile,
            self.cardinality_profile,
            self.joint_profile,
            self.layout_profile,
            self.trajectory_profile,
            self.anchor_algorithms,
            self.joint_algorithms,
            self.length_algorithm,
            self.state_algorithm,
            self.branch_count,
            self.chunk_size,
            self.state_size,
            self.t_min,
            self.t_max,
            self.k_min,
            self.k_max,
        )
        if actual != expected:
            raise ValueError("context does not match its registered suite")

    @classmethod
    def for_suite(
        cls,
        suite: Suite,
        *,
        salt: bytes = b"",
        challenge: bytes = b"",
        application_context: bytes = b"",
    ) -> "Context":
        descriptor = get_suite(suite)
        return cls(
            suite_id=descriptor.suite_id,
            input_profile=descriptor.input_profile,
            anchor_profile=descriptor.anchor_profile,
            round_profile=descriptor.round_profile,
            output_profile=descriptor.output_profile,
            cardinality_profile=descriptor.cardinality_profile,
            joint_profile=descriptor.joint_profile,
            layout_profile=descriptor.layout_profile,
            trajectory_profile=descriptor.trajectory_profile,
            anchor_algorithms=descriptor.anchor_algorithms,
            joint_algorithms=descriptor.joint_algorithms,
            length_algorithm=descriptor.length_algorithm,
            state_algorithm=descriptor.state_algorithm,
            branch_count=len(descriptor.anchor_algorithms),
            chunk_size=descriptor.chunk_size,
            state_size=descriptor.state_size,
            t_min=descriptor.t_min,
            t_max=descriptor.t_max,
            k_min=descriptor.k_min,
            k_max=descriptor.k_max,
            salt=salt,
            challenge=challenge,
            application_context=application_context,
        )

    def to_bytes(self) -> bytes:
        fields = (
            (ContextFieldId.SUITE, encode_uint(self.suite_id, 2)),
            (ContextFieldId.INPUT_PROFILE, encode_uint(self.input_profile, 2)),
            (ContextFieldId.ANCHOR_PROFILE, encode_uint(self.anchor_profile, 2)),
            (ContextFieldId.ROUND_PROFILE, encode_uint(self.round_profile, 2)),
            (ContextFieldId.OUTPUT_PROFILE, encode_uint(self.output_profile, 2)),
            (ContextFieldId.CARDINALITY_PROFILE, encode_uint(self.cardinality_profile, 2)),
            (ContextFieldId.JOINT_PROFILE, encode_uint(self.joint_profile, 2)),
            (ContextFieldId.LAYOUT_PROFILE, encode_uint(self.layout_profile, 2)),
            (ContextFieldId.TRAJECTORY_PROFILE, encode_uint(self.trajectory_profile, 2)),
            (ContextFieldId.ANCHOR_ALGORITHMS, encode_u16_sequence(self.anchor_algorithms)),
            (ContextFieldId.JOINT_ALGORITHMS, encode_u16_sequence(self.joint_algorithms)),
            (ContextFieldId.STATE_ALGORITHM, encode_uint(self.state_algorithm, 2)),
            (ContextFieldId.BRANCH_COUNT, encode_uint(self.branch_count, 2)),
            (ContextFieldId.CHUNK_SIZE, encode_uint(self.chunk_size, 4)),
            (ContextFieldId.STATE_SIZE, encode_uint(self.state_size, 2)),
            (ContextFieldId.T_MIN, encode_uint(self.t_min, 4)),
            (ContextFieldId.T_MAX, encode_uint(self.t_max, 4)),
            (ContextFieldId.K_MIN, encode_uint(self.k_min, 2)),
            (ContextFieldId.K_MAX, encode_uint(self.k_max, 2)),
            (ContextFieldId.SALT, self.salt),
            (ContextFieldId.CHALLENGE, self.challenge),
            (ContextFieldId.APPLICATION_CONTEXT, self.application_context),
            (ContextFieldId.LENGTH_ALGORITHM, encode_uint(self.length_algorithm, 2)),
        )
        return encode_record(CONTEXT_MAGIC, fields)

    @classmethod
    def from_bytes(cls, data: bytes) -> "Context":
        try:
            return cls._decode_bytes(data)
        except DecodeError:
            raise
        except (TypeError, ValueError) as exc:
            raise DecodeError("invalid Sigma context") from exc

    @classmethod
    def _decode_bytes(cls, data: bytes) -> "Context":
        fields = decode_record(data, magic=CONTEXT_MAGIC, allowed_tags=_FIELDS)

        def enum(field: ContextFieldId, enum_type: type[IntEnum]) -> IntEnum:
            try:
                return enum_type(decode_uint(fields[field], 2))
            except ValueError as exc:
                raise DecodeError(f"unknown {field.name.lower()}") from exc

        try:
            anchor_algorithms = tuple(
                AlgorithmId(value)
                for value in decode_u16_sequence(fields[ContextFieldId.ANCHOR_ALGORITHMS])
            )
            joint_algorithms = tuple(
                AlgorithmId(value)
                for value in decode_u16_sequence(fields[ContextFieldId.JOINT_ALGORITHMS])
            )
        except ValueError as exc:
            raise DecodeError("unknown algorithm identifier") from exc
        return cls(
            suite_id=Suite(enum(ContextFieldId.SUITE, Suite)),
            input_profile=InputProfileId(enum(ContextFieldId.INPUT_PROFILE, InputProfileId)),
            anchor_profile=AnchorProfileId(enum(ContextFieldId.ANCHOR_PROFILE, AnchorProfileId)),
            round_profile=RoundProfileId(enum(ContextFieldId.ROUND_PROFILE, RoundProfileId)),
            output_profile=OutputProfileId(enum(ContextFieldId.OUTPUT_PROFILE, OutputProfileId)),
            cardinality_profile=CardinalityProfileId(
                enum(ContextFieldId.CARDINALITY_PROFILE, CardinalityProfileId)
            ),
            joint_profile=JointProfileId(enum(ContextFieldId.JOINT_PROFILE, JointProfileId)),
            layout_profile=LayoutProfileId(enum(ContextFieldId.LAYOUT_PROFILE, LayoutProfileId)),
            trajectory_profile=TrajectoryProfileId(
                enum(ContextFieldId.TRAJECTORY_PROFILE, TrajectoryProfileId)
            ),
            anchor_algorithms=anchor_algorithms,
            joint_algorithms=joint_algorithms,
            length_algorithm=AlgorithmId(enum(ContextFieldId.LENGTH_ALGORITHM, AlgorithmId)),
            state_algorithm=AlgorithmId(enum(ContextFieldId.STATE_ALGORITHM, AlgorithmId)),
            branch_count=decode_uint(fields[ContextFieldId.BRANCH_COUNT], 2),
            chunk_size=decode_uint(fields[ContextFieldId.CHUNK_SIZE], 4),
            state_size=decode_uint(fields[ContextFieldId.STATE_SIZE], 2),
            t_min=decode_uint(fields[ContextFieldId.T_MIN], 4),
            t_max=decode_uint(fields[ContextFieldId.T_MAX], 4),
            k_min=decode_uint(fields[ContextFieldId.K_MIN], 2),
            k_max=decode_uint(fields[ContextFieldId.K_MAX], 2),
            salt=fields[ContextFieldId.SALT],
            challenge=fields[ContextFieldId.CHALLENGE],
            application_context=fields[ContextFieldId.APPLICATION_CONTEXT],
        )
