from __future__ import annotations

import pytest

from sigma.binding import JointSignature, PersistentBinding, derive_trajectory_parameters
from sigma.crypto.primitives import domain_tag
from sigma.outputs.digest import (
    Digest,
    ExplicitAuditEvidence,
    digest_from_evaluation,
    verify_explicit_full,
    verify_full,
    verify_prepared,
    verify_structure,
)
from sigma.rounds.trajectory import evaluate_wide_bytes
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.encoding import DecodeError, encode_tlv_field, encode_uint
from sigma.spec.ids import DomainId, EvidenceId, OutputProfileId, Suite
from sigma.suites.registry import get_evidence_envelope, get_suite


def _context() -> Context:
    return Context.for_suite(
        Suite.WIDE,
        salt=b"R8-salt",
        challenge=b"R8-challenge",
        application_context=b"tests/v3/digest",
    )


def _digest(message: bytes = b"digest-message"):
    evaluation = evaluate_wide_bytes(_context(), message)
    return evaluation, digest_from_evaluation(evaluation)


def _fields(encoded: bytes) -> list[bytes]:
    result = []
    offset = 14
    while offset < len(encoded):
        length = int.from_bytes(encoded[offset + 2 : offset + 6], "big")
        end = offset + 6 + length
        result.append(encoded[offset:end])
        offset = end
    assert offset == len(encoded)
    return result


def _with_fields(encoded: bytes, fields: list[bytes]) -> bytes:
    body = b"".join(fields)
    return encoded[:10] + encode_uint(len(body), 4) + body


def test_digest_round_trip_and_structure_makes_no_binding_claim() -> None:
    evaluation, digest = _digest()
    encoded = digest.to_bytes()

    assert Digest.from_bytes(encoded) == digest
    structure = verify_structure(encoded)
    assert structure.evidence == digest
    assert structure.structure_valid
    assert not structure.message_binding_verified
    assert verify_prepared(evaluation, digest)


def test_digest_rejects_header_bound_to_another_context() -> None:
    evaluation, digest = _digest()
    other_context = Context.for_suite(
        Suite.WIDE,
        salt=digest.context.salt + b"x",
        challenge=digest.context.challenge,
        application_context=digest.context.application_context,
    )

    with pytest.raises(ValueError, match="length signature"):
        Digest(other_context, evaluation.header, evaluation.window)


def test_full_verification_recomputes_header_and_entire_window() -> None:
    message = b"fully-bound"
    _, digest = _digest(message)

    assert verify_full(BytesSource(message), digest, expected_context=digest.context)
    assert not verify_full(BytesSource(b"fully-bounD"), digest, expected_context=digest.context)
    _, other = _digest(b"other-message")
    assert not verify_full(BytesSource(message), other, expected_context=other.context)


def test_implicit_digest_excludes_j_and_explicit_envelope_is_separate() -> None:
    evaluation, digest = _digest()
    binding = evaluation.prepared.binding
    implicit = digest.to_bytes()
    explicit = ExplicitAuditEvidence(digest, binding)

    assert binding.joint_signature.to_bytes() not in implicit
    assert binding.to_bytes() in explicit.to_bytes()
    assert ExplicitAuditEvidence.from_bytes(explicit.to_bytes()) == explicit
    assert explicit.to_bytes()[:8] != implicit[:8]
    assert verify_explicit_full(
        BytesSource(b"digest-message"), explicit, expected_context=explicit.digest.context
    )


def test_explicit_envelope_rejects_joint_signature_with_different_parameters() -> None:
    evaluation, digest = _digest(b"explicit-j")
    binding = evaluation.prepared.binding
    mutated = None
    for delta in range(1, 256):
        component = (
            bytes((binding.joint_signature.components[0][0] ^ delta,))
            + binding.joint_signature.components[0][1:]
        )
        joint = JointSignature(
            binding.joint_signature.algorithms,
            (component, *binding.joint_signature.components[1:]),
        )
        candidate = PersistentBinding(
            binding.anchor,
            binding.cardinality,
            binding.length_signature,
            joint,
        )
        if derive_trajectory_parameters(digest.context, candidate) != digest.header.parameters:
            mutated = candidate
            break
    assert mutated is not None
    with pytest.raises(ValueError, match="different trajectory"):
        ExplicitAuditEvidence(digest, mutated)


def test_explicit_full_rejects_mutated_j_even_when_parameters_collide() -> None:
    message = b"explicit-parameter-collision"
    evaluation, digest = _digest(message)
    binding = evaluation.prepared.binding
    colliding = None
    original_component = binding.joint_signature.components[0]
    for position in range(len(original_component)):
        for delta in range(1, 256):
            changed = bytearray(original_component)
            changed[position] ^= delta
            candidate = PersistentBinding(
                binding.anchor,
                binding.cardinality,
                binding.length_signature,
                JointSignature(
                    binding.joint_signature.algorithms,
                    (bytes(changed), *binding.joint_signature.components[1:]),
                ),
            )
            if derive_trajectory_parameters(digest.context, candidate) == digest.header.parameters:
                colliding = candidate
                break
        if colliding is not None:
            break
    assert colliding is not None
    forged = ExplicitAuditEvidence(digest, colliding)
    assert ExplicitAuditEvidence.from_bytes(forged.to_bytes()) == forged
    assert not verify_explicit_full(
        BytesSource(message), forged, expected_context=forged.digest.context
    )
    assert not verify_explicit_full(
        BytesSource(message + b"x"), forged, expected_context=forged.digest.context
    )


def test_digest_parser_rejects_unknown_duplicate_order_and_downgrade() -> None:
    _, digest = _digest()
    encoded = digest.to_bytes()
    fields = _fields(encoded)

    with pytest.raises(DecodeError):
        Digest.from_bytes(_with_fields(encoded, [*fields, encode_tlv_field(6, b"")]))
    with pytest.raises(DecodeError):
        Digest.from_bytes(_with_fields(encoded, [fields[0], fields[0], *fields[1:]]))
    with pytest.raises(DecodeError):
        Digest.from_bytes(_with_fields(encoded, [fields[1], fields[0], *fields[2:]]))

    downgraded = bytearray(encoded)
    downgraded[20:22] = encode_uint(0x0302, 2)
    with pytest.raises(DecodeError):
        Digest.from_bytes(bytes(downgraded))


def test_invalid_digest_profile_is_rejected_before_full_body_slice() -> None:
    class TrackingBytes(bytes):
        slices: list[slice]

        def __new__(cls, value: bytes):
            instance = super().__new__(cls, value)
            instance.slices = []
            return instance

        def __getitem__(self, key):
            if isinstance(key, slice):
                self.slices.append(key)
            return super().__getitem__(key)

    _, digest = _digest()
    fields = _fields(digest.to_bytes())
    oversized_but_bounded = _with_fields(
        digest.to_bytes(),
        [
            encode_tlv_field(1, encode_uint(OutputProfileId.EXPLICIT_BINDING, 2)),
            fields[1],
            encode_tlv_field(3, b"x" * 900_000),
            *fields[3:],
        ],
    )
    tracked = TrackingBytes(oversized_but_bounded)

    with pytest.raises(DecodeError, match="discriminator"):
        Digest.from_bytes(tracked)
    assert not any(item.start == 14 and item.stop is None for item in tracked.slices)


def test_explicit_wire_rejects_malformed_discriminators_and_tlv() -> None:
    evaluation, digest = _digest(b"explicit-negative-wire")
    encoded = ExplicitAuditEvidence(digest, evaluation.prepared.binding).to_bytes()
    fields = _fields(encoded)

    malformed = [
        _with_fields(encoded, [*fields, encode_tlv_field(6, b"")]),
        _with_fields(encoded, [fields[0], fields[0], *fields[1:]]),
        _with_fields(encoded, [fields[1], fields[0], *fields[2:]]),
        encoded + b"\x00",
        _with_fields(
            encoded,
            [
                encode_tlv_field(1, encode_uint(Suite.WIDE, 2)),
                *fields[1:],
            ],
        ),
        _with_fields(
            encoded,
            [
                fields[0],
                encode_tlv_field(2, encode_uint(OutputProfileId.IMPLICIT_J, 2)),
                *fields[2:],
            ],
        ),
        _with_fields(
            encoded,
            [
                *fields[:2],
                encode_tlv_field(3, domain_tag(DomainId.EVIDENCE)),
                *fields[3:],
            ],
        ),
    ]
    bad_length = bytearray(encoded)
    bad_length[10:14] = encode_uint(len(encoded) - 13, 4)
    malformed.append(bytes(bad_length))

    for candidate in malformed:
        with pytest.raises(DecodeError):
            ExplicitAuditEvidence.from_bytes(candidate)


def test_explicit_wire_has_registered_suite_and_distinct_domain() -> None:
    evaluation, digest = _digest(b"explicit-suite-domain")
    encoded = ExplicitAuditEvidence(digest, evaluation.prepared.binding).to_bytes()
    fields = _fields(encoded)

    assert fields[0] == encode_tlv_field(1, encode_uint(EvidenceId.EXPLICIT_AUDIT, 2))
    assert fields[2] == encode_tlv_field(3, domain_tag(DomainId.EXPLICIT_EVIDENCE))
    descriptor = get_evidence_envelope(EvidenceId.EXPLICIT_AUDIT)
    assert descriptor.output_profile is (OutputProfileId.EXPLICIT_BINDING)
    assert descriptor.inner_output_profile is OutputProfileId.IMPLICIT_J
    with pytest.raises(TypeError, match="suite"):
        get_suite(EvidenceId.EXPLICIT_AUDIT)
    with pytest.raises(TypeError, match="suite"):
        Context.for_suite(
            EvidenceId.EXPLICIT_AUDIT,
            salt=b"",
            challenge=b"",
            application_context=b"",
        )
