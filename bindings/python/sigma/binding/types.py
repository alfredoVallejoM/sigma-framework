"""Immutable Sigma binding and public-header types."""
from __future__ import annotations
from sigma import _native, _values
from dataclasses import dataclass
from enum import IntEnum
from typing import Callable, TypeVar
from sigma.spec.codec import decode_bytes_sequence, decode_record, encode_bytes_sequence, encode_record
from sigma.spec.encoding import DecodeError, decode_u16_sequence, decode_uint, encode_u16_sequence, encode_uint
from sigma.spec.ids import ALGORITHM_OUTPUT_SIZE, AlgorithmId, Suite
from sigma.suites.registry import get_suite
MAX_U64 = (1 << 64) - 1
MAX_STATE_SIZE = 4096
_T = TypeVar('_T')

class _AnchorField(IntEnum):
    SUITE = 1
    MESSAGE_LENGTH = 2
    ALGORITHMS = 3
    COMPONENTS = 4

class _LengthField(IntEnum):
    DESCRIPTOR = 1
    DIGEST = 2

class _JointField(IntEnum):
    ALGORITHMS = 1
    COMPONENTS = 2

class _BindingField(IntEnum):
    ANCHOR = 1
    CARDINALITY = 2
    LENGTH_SIGNATURE = 3
    JOINT_SIGNATURE = 4

class _ParameterField(IntEnum):
    TARGET_ROUND = 1
    STATE_COUNT = 2

class _HeaderField(IntEnum):
    CARDINALITY = 1
    ANCHOR = 2
    LENGTH_SIGNATURE = 3
    PARAMETERS = 4

class _WindowField(IntEnum):
    PARAMETERS = 1
    STATES = 2
_ANCHOR_MAGIC = b'SIGMA3AN'
_CARDINALITY_MAGIC = b'SIGMA3CD'
_LENGTH_MAGIC = b'SIGMA3LS'
_JOINT_MAGIC = b'SIGMA3JS'
_BINDING_MAGIC = b'SIGMA3BI'
_PARAMETERS_MAGIC = b'SIGMA3TP'
_HEADER_MAGIC = b'SIGMA3PH'
_WINDOW_MAGIC = b'SIGMA3TW'

def _field_set(enum_type: type[IntEnum]) -> frozenset[int]:
    return frozenset((int(field) for field in enum_type))

def _validate_bytes(name: str, value: bytes, *, maximum: int) -> None:
    if not isinstance(value, bytes):
        raise TypeError(f'{name} must be bytes')
    if not value or len(value) > maximum:
        raise ValueError(f'{name} length is out of range')

def _decode_value(name: str, constructor: Callable[[], _T]) -> _T:
    try:
        return constructor()
    except DecodeError:
        raise
    except (TypeError, ValueError) as exc:
        raise DecodeError(f'invalid {name}') from exc

def _decode_algorithms(data: bytes) -> tuple[AlgorithmId, ...]:
    try:
        return tuple(AlgorithmId(value) for value in decode_u16_sequence(data))
    except ValueError as exc:
        raise DecodeError("unknown algorithm identifier") from exc


@dataclass(frozen=True)
class CardinalityDescriptor:
    byte_length: int

    def __post_init__(self) -> None:
        if isinstance(self.byte_length, bool) or not isinstance(self.byte_length, int):
            raise TypeError('byte_length must be int')
        if not 0 <= self.byte_length <= MAX_U64:
            raise ValueError('byte_length is out of range')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'CardinalityDescriptor':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class Anchor:
    suite_id: Suite
    message_length: int
    algorithms: tuple[AlgorithmId, ...]
    components: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.suite_id, Suite):
            raise TypeError('suite_id must be Suite')
        CardinalityDescriptor(self.message_length)
        if not isinstance(self.algorithms, tuple) or not self.algorithms:
            raise ValueError('algorithms must be a non-empty tuple')
        if any((not isinstance(value, AlgorithmId) for value in self.algorithms)):
            raise TypeError('algorithms must contain AlgorithmId values')
        if len(self.algorithms) != len(set(self.algorithms)):
            raise ValueError('algorithms must not contain duplicates')
        if self.algorithms != get_suite(self.suite_id).anchor_algorithms:
            raise ValueError('anchor algorithms do not match suite')
        if not isinstance(self.components, tuple) or len(self.components) != len(self.algorithms):
            raise ValueError('components must match algorithms')
        for component in self.components:
            _validate_bytes('anchor component', component, maximum=ALGORITHM_OUTPUT_SIZE)
            if len(component) != ALGORITHM_OUTPUT_SIZE:
                raise ValueError('anchor component must match algorithm output size')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'Anchor':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class LengthSignature:
    descriptor: CardinalityDescriptor
    digest: bytes

    def __post_init__(self) -> None:
        if not isinstance(self.descriptor, CardinalityDescriptor):
            raise TypeError('descriptor must be CardinalityDescriptor')
        _validate_bytes('length signature digest', self.digest, maximum=ALGORITHM_OUTPUT_SIZE)
        if len(self.digest) != ALGORITHM_OUTPUT_SIZE:
            raise ValueError('length signature must match algorithm output size')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'LengthSignature':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class JointSignature:
    algorithms: tuple[AlgorithmId, ...]
    components: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.algorithms, tuple) or not self.algorithms:
            raise ValueError('algorithms must be a non-empty tuple')
        if any((not isinstance(value, AlgorithmId) for value in self.algorithms)):
            raise TypeError('algorithms must contain AlgorithmId values')
        if len(self.algorithms) != len(set(self.algorithms)):
            raise ValueError('algorithms must not contain duplicates')
        if not isinstance(self.components, tuple) or len(self.components) != len(self.algorithms):
            raise ValueError('components must match algorithms')
        for component in self.components:
            _validate_bytes('joint component', component, maximum=ALGORITHM_OUTPUT_SIZE)
            if len(component) != ALGORITHM_OUTPUT_SIZE:
                raise ValueError('joint component must match algorithm output size')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'JointSignature':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class PersistentBinding:
    anchor: Anchor
    cardinality: CardinalityDescriptor
    length_signature: LengthSignature
    joint_signature: JointSignature

    def __post_init__(self) -> None:
        if not isinstance(self.anchor, Anchor):
            raise TypeError('anchor must be Anchor')
        if not isinstance(self.cardinality, CardinalityDescriptor):
            raise TypeError('cardinality must be CardinalityDescriptor')
        if not isinstance(self.length_signature, LengthSignature):
            raise TypeError('length_signature must be LengthSignature')
        if not isinstance(self.joint_signature, JointSignature):
            raise TypeError('joint_signature must be JointSignature')
        if self.anchor.message_length != self.cardinality.byte_length:
            raise ValueError('anchor length must match cardinality')
        if self.length_signature.descriptor != self.cardinality:
            raise ValueError('length signature descriptor must match cardinality')
        if self.joint_signature.algorithms != get_suite(self.anchor.suite_id).joint_algorithms:
            raise ValueError('joint algorithms do not match suite')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'PersistentBinding':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class TrajectoryParameters:
    target_round: int
    state_count: int

    def __post_init__(self) -> None:
        for name, value, minimum in (('target_round', self.target_round, 0), ('state_count', self.state_count, 1)):
            if isinstance(value, bool) or not isinstance(value, int):
                raise TypeError(f'{name} must be int')
            maximum = 1000000 if name == 'target_round' else 64
            if not minimum <= value <= maximum:
                raise ValueError(f'{name} is out of range')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'TrajectoryParameters':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class PublicTrajectoryHeader:
    cardinality: CardinalityDescriptor
    anchor: Anchor
    length_signature: LengthSignature
    parameters: TrajectoryParameters

    def __post_init__(self) -> None:
        if not isinstance(self.cardinality, CardinalityDescriptor):
            raise TypeError('cardinality must be CardinalityDescriptor')
        if not isinstance(self.anchor, Anchor):
            raise TypeError('anchor must be Anchor')
        if not isinstance(self.length_signature, LengthSignature):
            raise TypeError('length_signature must be LengthSignature')
        if not isinstance(self.parameters, TrajectoryParameters):
            raise TypeError('parameters must be TrajectoryParameters')
        if self.anchor.message_length != self.cardinality.byte_length:
            raise ValueError('anchor length must match cardinality')
        if self.length_signature.descriptor != self.cardinality:
            raise ValueError('length signature descriptor must match cardinality')
        descriptor = get_suite(self.anchor.suite_id)
        if not (descriptor.t_min <= self.parameters.target_round <= descriptor.t_max and descriptor.k_min <= self.parameters.state_count <= descriptor.k_max):
            raise ValueError('trajectory parameters do not match the registered suite')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'PublicTrajectoryHeader':
        return _values.decode(cls, data)

@dataclass(frozen=True)
class TrajectoryWindow:
    parameters: TrajectoryParameters
    states: tuple[bytes, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.parameters, TrajectoryParameters):
            raise TypeError('parameters must be TrajectoryParameters')
        if not isinstance(self.states, tuple) or len(self.states) != self.parameters.state_count:
            raise ValueError('states must match state_count')
        for state in self.states:
            _validate_bytes('state', state, maximum=MAX_STATE_SIZE)
        if len({len(state) for state in self.states}) != 1:
            raise ValueError('states must have a uniform size')
        object.__setattr__(self, '_native_wire', _values.construct(self)[1][0])

    def to_bytes(self) -> bytes:
        return _values.encode(self)

    @classmethod
    def from_bytes(cls, data: bytes) -> 'TrajectoryWindow':
        return _values.decode(cls, data)
