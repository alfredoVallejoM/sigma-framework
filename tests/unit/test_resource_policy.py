from io import BytesIO

import pytest

from sigma import Context, Hasher, Suite, hash_bytes, hash_reader
from sigma.sources import SourceLimitError


def test_incremental_limit_rejects_before_mutating_prefix() -> None:
    context = Context.for_suite(Suite.WIDE)
    with Hasher(context, max_memory_bytes=2, max_spool_bytes=4) as hasher:
        with pytest.raises(SourceLimitError):
            hasher.update(b"12345")
        assert hasher.offset == 0
        assert hasher.checkpoint().digest == hash_bytes(b"", context)
        hasher.update(b"1234")
        with pytest.raises(SourceLimitError):
            hasher.update(b"5")
        assert hasher.offset == 4
        assert hasher.finalize() == hash_bytes(b"1234", context)


def test_execution_spool_policy_does_not_change_digest_bytes() -> None:
    context = Context.for_suite(Suite.DEEP_VECTOR)
    message = b"same input with distinct spool budgets"
    assert hash_reader(
        BytesIO(message), context, max_memory_bytes=2, max_spool_bytes=128
    ) == hash_reader(BytesIO(message), context, max_memory_bytes=64, max_spool_bytes=256)


@pytest.mark.parametrize("field", ("max_memory_bytes", "max_spool_bytes"))
@pytest.mark.parametrize("value", (True, False, -1, 1.0, "1", None))
def test_invalid_spool_policy_is_rejected(field, value) -> None:
    with pytest.raises((TypeError, ValueError)):
        Hasher(Context.for_suite(Suite.WIDE), **{field: value})
