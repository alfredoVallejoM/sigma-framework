import pytest

from experiments.seeds import SeedStream, derive_seed, frame, message_bytes, message_chunks


def test_domains_and_typed_fields_separate_inputs() -> None:
    master = bytes(range(32))
    assert derive_seed(master, "pilot", "context") != derive_seed(master, "confirmatory", "context")
    assert frame("x", b"ab", b"c") != frame("x", b"a", b"bc")
    with pytest.raises(ValueError):
        derive_seed(b"short", "pilot", "context")
    with pytest.raises(ValueError):
        derive_seed(master, "unlabelled", "context")


def test_stream_and_messages_are_independent_of_read_boundaries() -> None:
    seed = bytes(range(32))
    whole = SeedStream(seed, "test").read(8200)
    fragmented = SeedStream(seed, "test")
    assert b"".join(fragmented.read(n) for n in (1, 4095, 0, 3, 4101)) == whole
    for corpus in ("uniform", "structured"):
        expected = message_bytes(seed, 8200, corpus=corpus, counter=7)
        for chunk in (1, 7, 4096):
            assert (
                b"".join(message_chunks(seed, 8200, corpus=corpus, counter=7, chunk_bytes=chunk))
                == expected
            )
    structured = message_bytes(seed, 30, corpus="structured", counter=7)
    assert structured[16:24] == (7).to_bytes(8, "big")
    assert structured[24:] == b"\xaa\x55" * 3


def test_rejection_does_not_reduce_rejected_bytes_modulo_bound() -> None:
    class Scripted(SeedStream):
        def __init__(self) -> None:
            self.values = iter((b"\xff", b"\xfa", b"\xf9"))

        def read(self, size: int) -> bytes:
            assert size == 1
            return next(self.values)

    assert Scripted().randbelow(10) == 9
    values = SeedStream(bytes(32), "permutation").permutation(256)
    assert sorted(values) == list(range(256))
