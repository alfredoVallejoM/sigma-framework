"""Python value projections; canonical construction and decoding belong to Rust."""

from importlib import import_module
from dataclasses import MISSING, fields

from sigma import _native


_TYPES = {
    "Context": (1, "spec.context"),
    "CardinalityDescriptor": (2, "binding.types"),
    "Anchor": (3, "binding.types"),
    "JointSignature": (4, "binding.types"),
    "LengthSignature": (5, "binding.types"),
    "PersistentBinding": (6, "binding.types"),
    "TrajectoryParameters": (7, "binding.types"),
    "PublicTrajectoryHeader": (8, "binding.types"),
    "TrajectoryWindow": (9, "binding.types"),
    "HistoryCommitment": (10, "binding.history"),
    "RoundBinding": (11, "binding.history"),
    "LayoutPlacement": (12, "layout.types"),
    "LayoutPlan": (13, "layout.types"),
    "HistoryLayoutPlacement": (14, "layout.history"),
    "HistoryLayoutPlan": (15, "layout.history"),
    "Digest": (16, "outputs.digest"),
    "ExplicitAuditEvidence": (17, "outputs.digest"),
    "PreparedBinding": (18, "binding.prepare"),
}
_CONTEXT_SCALARS = (
    "suite_id", "input_profile", "anchor_profile", "round_profile", "output_profile",
    "cardinality_profile", "joint_profile", "layout_profile", "trajectory_profile",
    "length_algorithm", "state_algorithm", "branch_count", "chunk_size", "state_size",
    "t_min", "t_max", "k_min", "k_max",
)
_CONTEXT_ENUMS = (
    "Suite", "InputProfileId", "AnchorProfileId", "RoundProfileId", "OutputProfileId",
    "CardinalityProfileId", "JointProfileId", "LayoutProfileId", "TrajectoryProfileId",
    "AlgorithmId", "AlgorithmId",
)


def _name(cls):
    return next(base.__name__ for base in cls.__mro__ if base.__name__ in _TYPES)


def _sequence(values):
    return _native.private_call(3, tuple(map(int, values)))[1][0]


def _algorithms(wire):
    from sigma.spec.ids import AlgorithmId
    return tuple(map(AlgorithmId, _native.private_call(4, blobs=(wire,))[0]))


def construct(value, *, _child=None):
    """Return the native value projection, including its canonical wire when defined."""
    name = _name(type(value))
    kind = _TYPES[name][0]
    if _child is None:
        _child = lambda item: item.to_bytes()
    scalars, blobs = (), ()
    if kind == 1:
        scalars = tuple(int(getattr(value, field)) for field in _CONTEXT_SCALARS)
        blobs = (_sequence(value.anchor_algorithms), _sequence(value.joint_algorithms),
                 value.salt, value.challenge, value.application_context)
    elif kind == 2:
        scalars = (value.byte_length,)
    elif kind == 3:
        scalars = (int(value.suite_id), value.message_length, *map(int, value.algorithms))
        blobs = value.components
    elif kind == 4:
        scalars, blobs = tuple(map(int, value.algorithms)), value.components
    elif kind == 5:
        blobs = (_child(value.descriptor), value.digest)
    elif kind == 6:
        blobs = tuple(_child(getattr(value, field)) for field in
                      ("anchor", "cardinality", "length_signature", "joint_signature"))
    elif kind == 7:
        scalars = (value.target_round, value.state_count)
    elif kind == 8:
        blobs = tuple(_child(getattr(value, field)) for field in
                      ("cardinality", "anchor", "length_signature", "parameters"))
    elif kind == 9:
        blobs = (_child(value.parameters), *value.states)
    elif kind == 10:
        scalars, blobs = (value.round_index,), (value.digest,)
    elif kind == 11:
        blobs = (_child(value.persistent), _child(value.history))
    elif kind in (12, 14):
        scalars = (int(value.field), value.slot)
    elif kind == 13:
        scalars = (int(value.kind), value.round_index, value.base_length)
        blobs = tuple(_child(placement) for placement in value.placements)
    elif kind == 15:
        scalars = (value.round_index, value.base_length)
        blobs = tuple(_child(placement) for placement in value.placements)
    elif kind == 16:
        blobs = (_child(value.context), _child(value.header), _child(value.window))
    elif kind == 17:
        blobs = (_child(value.digest), _child(value.binding))
    elif kind == 18:
        blobs = (_child(value.binding), value.source_sha256)
    return _native.private_call(101, (kind, *scalars), blobs)


def fresh_encode(value):
    """Audit the currently visible metadata tree without trusting cached wires."""
    kind = _TYPES[_name(type(value))][0]
    if not 1 <= kind <= 15:
        raise TypeError("fresh trace encoding requires a metadata value")
    return construct(value, _child=fresh_encode)[1][0]


def encode(value):
    wire = getattr(value, "_native_wire", None)
    if wire is None:
        wire = construct(value)[1][0]
        object.__setattr__(value, "_native_wire", wire)
    return wire


def decode(cls, wire):
    kind = _TYPES[_name(cls)][0]
    scalars, blobs = _native.private_call(100, (kind,), (wire,))
    return project(cls, scalars, blobs)


def value(name, scalars, blobs):
    cls = getattr(import_module("sigma." + _TYPES[name][1]), name)
    return project(cls, scalars, blobs)


def project(cls, scalars, blobs):
    """Build local immutable attributes from a validated native projection."""
    from sigma.spec import ids
    name = _name(cls)
    kind = _TYPES[name][0]
    wire = blobs[0] if kind != 18 else None
    blobs = blobs[1:] if kind != 18 else blobs

    def create(*arguments, **keywords):
        # Native construction/parsing already validated these fields. Calling the
        # dataclass constructor again would repeat logical primitive observations.
        values = dict(zip((field.name for field in fields(cls) if field.init), arguments))
        values.update(keywords)
        result = object.__new__(cls)
        for field in fields(cls):
            if field.name in values:
                value = values[field.name]
            elif field.default is not MISSING:
                value = field.default
            elif field.default_factory is not MISSING:
                value = field.default_factory()
            else:
                raise TypeError(f"missing projected field: {field.name}")
            object.__setattr__(result, field.name, value)
        if wire is not None:
            object.__setattr__(result, "_native_wire", wire)
        return result

    def child(type_name, wire):
        owner = getattr(import_module("sigma." + _TYPES[type_name][1]), type_name)
        return decode(owner, wire)

    if kind == 1:
        values = dict(zip(_CONTEXT_SCALARS, scalars))
        for field, enum_name in zip(_CONTEXT_SCALARS, _CONTEXT_ENUMS):
            values[field] = getattr(ids, enum_name)(values[field])
        values.update(anchor_algorithms=_algorithms(blobs[0]), joint_algorithms=_algorithms(blobs[1]),
                      salt=blobs[2], challenge=blobs[3], application_context=blobs[4])
        return create(**values)
    if kind == 2:
        return create(*scalars)
    if kind == 3:
        return create(ids.Suite(scalars[0]), scalars[1], tuple(map(ids.AlgorithmId, scalars[2:])), tuple(blobs))
    if kind == 4:
        return create(tuple(map(ids.AlgorithmId, scalars)), tuple(blobs))
    if kind == 5:
        return create(child("CardinalityDescriptor", blobs[0]), blobs[1])
    if kind == 6:
        return create(*(child(type_name, wire) for type_name, wire in zip(
            ("Anchor", "CardinalityDescriptor", "LengthSignature", "JointSignature"), blobs)))
    if kind == 7:
        return create(*scalars)
    if kind == 8:
        return create(*(child(type_name, wire) for type_name, wire in zip(
            ("CardinalityDescriptor", "Anchor", "LengthSignature", "TrajectoryParameters"), blobs)))
    if kind == 9:
        return create(child("TrajectoryParameters", blobs[0]), tuple(blobs[1:]))
    if kind == 10:
        return create(scalars[0], blobs[0])
    if kind == 11:
        return create(child("PersistentBinding", blobs[0]), child("HistoryCommitment", blobs[1]))
    if kind in (12, 14):
        enum_type = ids.BindingFieldId if kind == 12 else ids.RoundBindingFieldId
        return create(enum_type(scalars[0]), scalars[1])
    if kind == 13:
        return create(ids.LayoutKind(scalars[0]), scalars[1], scalars[2],
                   tuple(child("LayoutPlacement", wire) for wire in blobs))
    if kind == 15:
        return create(scalars[0], scalars[1], tuple(child("HistoryLayoutPlacement", wire) for wire in blobs))
    if kind == 16:
        return create(*(child(type_name, wire) for type_name, wire in zip(("Context", "PublicTrajectoryHeader", "TrajectoryWindow"), blobs)))
    if kind == 17:
        digest_type = getattr(import_module("sigma.outputs.digest"), "Digest")
        digest = project(digest_type, (), (blobs[0], *blobs[2:5]))
        return create(digest, child("PersistentBinding", blobs[1]))
    if kind == 18:
        return create(child("PersistentBinding", blobs[0]), blobs[1])
    raise ValueError("unsupported native value projection")
