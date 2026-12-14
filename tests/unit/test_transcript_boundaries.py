"""Primitive boundaries refer to native framed inputs, not message byte lengths."""

import hashlib

import pytest

from sigma.crypto.primitives import HashAccumulator
from sigma.instrumentation import capture_oracle_inputs
from sigma.spec.ids import AlgorithmId, DomainId
from sigma.spec.transcript import TranscriptWriter, encode_transcript


@pytest.mark.parametrize(
    "algorithm,boundary",
    [
        (AlgorithmId.SHA512, 128),
        (AlgorithmId.SHA3_512, 72),
        (AlgorithmId.BLAKE2B_512, 128),
        (AlgorithmId.SHAKE256_512, 136),
    ],
)
@pytest.mark.parametrize("delta", [-1, 0, 1])
@pytest.mark.parametrize("one_byte_chunks", [False, True])
def test_native_transcript_input_at_primitive_boundary(algorithm, boundary, delta, one_byte_chunks):
    domain = DomainId.JOINT_SIGNATURE
    # Native domain tag(10), transcript header(12), typed field header(10).
    payload = bytes(range(boundary + delta - 32))
    transcript = (
        b"SIGMA3TR\x00\x03"
        + int(domain).to_bytes(2, "big")
        + (1).to_bytes(2, "big")
        + len(payload).to_bytes(8, "big")
        + payload
    )
    native = b"SIGMA3DS" + int(domain).to_bytes(2, "big") + transcript
    assert len(native) == boundary + delta
    assert encode_transcript(domain, ((1, payload),)) == transcript
    engines = {
        AlgorithmId.SHA512: hashlib.sha512,
        AlgorithmId.SHA3_512: hashlib.sha3_512,
        AlgorithmId.BLAKE2B_512: hashlib.blake2b,
        AlgorithmId.SHAKE256_512: hashlib.shake_256,
    }
    engine = engines[algorithm](native)
    expected = engine.digest(64) if algorithm is AlgorithmId.SHAKE256_512 else engine.digest()
    chunk = 1 if one_byte_chunks else boundary - 32
    with capture_oracle_inputs() as observed:
        accumulator = HashAccumulator(algorithm, domain)
        writer = TranscriptWriter(accumulator, domain)
        writer.write_field(
            1,
            len(payload),
            (payload[offset : offset + chunk] for offset in range(0, len(payload), chunk)),
        )
        writer.finish()
        actual = accumulator.digest()
    assert actual == expected
    assert len(observed) == 1
    assert observed[0].algorithm is algorithm
    assert observed[0].data == native
