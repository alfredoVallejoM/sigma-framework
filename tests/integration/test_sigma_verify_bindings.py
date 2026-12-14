from sigma import Context, Digest, Suite, hash_bytes, verify
from sigma.spec.encoding import DecodeError


def test_every_digest_byte_is_parser_or_full_verifier_bound() -> None:
    message = b"binding audit"
    context = Context.for_suite(Suite.WIDE)
    encoded = hash_bytes(message, context).to_bytes()
    for offset in range(len(encoded)):
        corrupted = bytearray(encoded)
        corrupted[offset] ^= 1
        try:
            parsed = Digest.from_bytes(bytes(corrupted))
        except DecodeError:
            continue
        assert not verify(message, parsed, expected_context=context), (
            f"unbound digest byte at offset {offset}"
        )
