from dataclasses import FrozenInstanceError, replace
from io import BytesIO

import pytest

import sigma
from sigma import (
    Context,
    Digest,
    Hasher,
    Suite,
    evaluate,
    hash_bytes,
    hash_file,
    hash_reader,
    verify,
    verify_structure,
)
from sigma.outputs.digest import digest_from_evaluation
from sigma.sources import SourceLimitError


@pytest.fixture(params=tuple(Suite))
def context(request) -> Context:
    return Context.for_suite(
        request.param, salt=b"salt", challenge=b"challenge", application_context=b"api-test"
    )


def test_public_suites_context_and_digest_are_strict_and_immutable(context: Context) -> None:
    assert set(Suite.__members__) == {"WIDE", "DEEP", "DEEP_VECTOR"}
    assert not hasattr(sigma, "SigmaContextV2")
    assert not hasattr(sigma, "SigmaDigestV2")
    assert Context.from_bytes(context.to_bytes()) == context
    assert Context.for_suite(context.suite_id).salt == b""
    with pytest.raises((TypeError, ValueError)):
        Context.for_suite(int(context.suite_id))
    with pytest.raises(TypeError):
        Context.for_suite(context.suite_id, salt=bytearray(b"salt"))
    with pytest.raises(FrozenInstanceError):
        context.salt = b"other"
    digest = hash_bytes(b"api-message", context)
    assert Digest.from_bytes(digest.to_bytes()) == digest
    with pytest.raises(FrozenInstanceError):
        digest.context = Context.for_suite(context.suite_id)
    with pytest.raises(ValueError):
        Digest.from_bytes(digest.to_bytes() + b"trailing")
    with pytest.raises(TypeError):
        hash_bytes(bytearray(b"message"), context)


def test_public_input_routes_share_the_canonical_digest(context: Context, tmp_path) -> None:
    message = bytes(range(137)) + b"fragmentation"
    path = tmp_path / "input.bin"
    path.write_bytes(message)
    expected = hash_bytes(message, context)
    assert hash_file(path, context) == expected
    assert hash_file(path, context, use_mmap=True) == expected
    reader = BytesIO(message)
    assert (
        hash_reader(reader, context, read_size=13, max_memory_bytes=32, max_spool_bytes=1024)
        == expected
    )
    assert not reader.closed
    assert digest_from_evaluation(evaluate(message, context)) == expected
    with Hasher(context, max_memory_bytes=32, max_spool_bytes=1024) as hasher:
        hasher.update(message[:71])
        checkpoint = hasher.checkpoint()
        assert checkpoint.offset == 71
        assert checkpoint.provisional is True
        assert checkpoint.digest == hash_bytes(message[:71], context)
        hasher.update(message[71:])
        assert hasher.rolled_to_disk
        assert hasher.finalize() == expected
        for operation in (hasher.finalize, hasher.checkpoint, lambda: hasher.update(b"")):
            with pytest.raises(RuntimeError):
                operation()
    hasher.close()
    with pytest.raises(RuntimeError):
        hasher.update(b"later")
    with pytest.raises(SourceLimitError):
        hash_reader(BytesIO(message), context, max_memory_bytes=8, max_spool_bytes=16)


def test_verify_requires_expected_context_before_recomputation(
    context: Context, monkeypatch
) -> None:
    message = b"expected-context-bound-message"
    digest = hash_bytes(message, context)
    assert verify(message, digest, expected_context=context)
    assert not verify(message + b"!", digest, expected_context=context)
    with pytest.raises(TypeError):
        verify(message, digest)

    def forbidden(*args, **kwargs):
        raise AssertionError("context mismatch must not recompute the message")

    monkeypatch.setattr("sigma.outputs.digest._evaluate_for_context", forbidden)
    for field in ("salt", "challenge", "application_context"):
        assert not verify(message, digest, expected_context=replace(context, **{field: b"other"}))
    other_suite = next(suite for suite in Suite if suite != context.suite_id)
    assert not verify(message, digest, expected_context=Context.for_suite(other_suite))
    with pytest.raises(TypeError):
        verify(message, digest, expected_context=None)


def test_structure_is_not_full_message_verification(context: Context) -> None:
    message = b"syntax-does-not-authenticate"
    digest = hash_bytes(message, context)
    first, *rest = digest.window.states
    changed = bytes([first[0] ^ 1]) + first[1:]
    altered = replace(digest, window=replace(digest.window, states=(changed, *rest)))
    structure = verify_structure(altered.to_bytes())
    assert structure.structure_valid is True
    assert structure.message_binding_verified is False
    assert not verify(message, altered, expected_context=context)
