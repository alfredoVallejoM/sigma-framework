"""Streaming input adapter for the immutable independent reference, never sigma."""

from contextlib import contextmanager
import hashlib
from pathlib import Path
from unittest.mock import patch

from reference import sigma_reference as reference

BLOCK = 1 << 20


class FileInput:
    def __init__(self, path, length):
        self.path, self.length = Path(path), length

    def __len__(self):
        return self.length

    def chunks(self):
        with self.path.open("rb") as source:
            remaining = self.length
            while remaining:
                chunk = source.read(min(BLOCK, remaining))
                if not chunk:
                    raise ValueError("reference input ended before declared length")
                remaining -= len(chunk)
                yield chunk
            if source.read(1):
                raise ValueError("reference input exceeds declared length")


class StreamValue:
    def __init__(self, length, chunks):
        self.length, self.chunks = length, chunks

    def __len__(self):
        return self.length


def chunks(value):
    if isinstance(value, (StreamValue, FileInput)):
        yield from value.chunks()
    else:
        yield value


def engine(algorithm):
    return {1: hashlib.sha512, 2: hashlib.sha3_512, 3: hashlib.blake2b, 4: hashlib.shake_256}[algorithm]()


def digest(engine_value, algorithm):
    return engine_value.digest(64) if algorithm == reference.ALG_SHAKE256_512 else engine_value.digest()


@contextmanager
def streaming_reference():
    """Change only transport of large input/INIT, keeping reference round code intact."""
    original = {name: getattr(reference, name) for name in ("_anchor", "_joint", "_placed", "_transcript", "_hash")}

    def transcript(domain, fields):
        if not any(isinstance(value, (FileInput, StreamValue)) for _, value in fields):
            return original["_transcript"](domain, fields)
        length = 12 + sum(10 + len(value) for _, value in fields)
        def emit():
            yield b"SIGMA3TR" + reference._u(3, 2) + reference._u(domain, 2)
            for tag, value in fields:
                yield reference._u(tag, 2) + reference._u(len(value), 8)
                yield from chunks(value)
        return StreamValue(length, emit)

    def many_hashes(domain, payload):
        engines = [engine(algorithm) for algorithm in reference.ALGORITHMS]
        for item in engines:
            item.update(reference._domain(domain))
        for chunk in chunks(payload):
            for item in engines:
                item.update(chunk)
        return tuple(digest(item, algorithm) for item, algorithm in zip(engines, reference.ALGORITHMS, strict=True))

    def anchor(context, cardinality, message, suite_id=reference.SUITE):
        if not isinstance(message, FileInput):
            return original["_anchor"](context, cardinality, message, suite_id)
        components = many_hashes(reference.DOMAIN_ANCHOR, transcript(reference.DOMAIN_ANCHOR, ((1, context), (2, cardinality), (3, message))))
        encoded = reference._record(b"SIGMA3AN", ((1, reference._u(suite_id, 2)), (2, reference._u(len(message), 8)), (3, reference._u16_sequence(reference.ALGORITHMS)), (4, reference._bytes_sequence(components))))
        return encoded, components

    def joint(context, cardinality, message, anchor, length_signature):
        if not isinstance(message, FileInput):
            return original["_joint"](context, cardinality, message, anchor, length_signature)
        components = many_hashes(reference.DOMAIN_JOINT, transcript(reference.DOMAIN_JOINT, ((1, context), (2, cardinality), (3, message), (4, anchor), (5, length_signature))))
        return reference._record(b"SIGMA3JS", ((1, reference._u16_sequence(reference.ALGORITHMS)), (2, reference._bytes_sequence(components)))), components

    def placed(base, plan, placements, values):
        if not isinstance(base, FileInput):
            return original["_placed"](base, plan, placements, values)
        records = {field: b"SIGMA3BF" + reference._domain(reference.DOMAIN_BINDING_FIELD) + reference._u(field, 2) + reference._u(len(value), 8) + value for field, value in values.items()}
        body_length = len(base) + sum(map(len, records.values()))
        header = b"SIGMA3PS" + reference._u(3, 2) + reference._u(len(plan), 4) + plan + reference._u(body_length, 8)
        def emit():
            yield header
            with base.path.open("rb") as source:
                previous = 0
                for field, slot in placements:
                    remaining = slot - previous
                    while remaining:
                        chunk = source.read(min(BLOCK, remaining))
                        if not chunk:
                            raise ValueError("reference placed input is short")
                        remaining -= len(chunk)
                        yield chunk
                    previous = slot
                    yield records[field]
                remaining = len(base) - previous
                while remaining:
                    chunk = source.read(min(BLOCK, remaining))
                    if not chunk:
                        raise ValueError("reference placed input is short")
                    remaining -= len(chunk)
                    yield chunk
                if source.read(1):
                    raise ValueError("reference placed input has trailing bytes")
        return StreamValue(len(header) + body_length, emit)

    def hash_value(algorithm, domain, data):
        if not isinstance(data, StreamValue):
            return original["_hash"](algorithm, domain, data)
        item = engine(algorithm)
        item.update(reference._domain(domain))
        for chunk in data.chunks():
            item.update(chunk)
        return digest(item, algorithm)

    with patch.multiple(reference, _anchor=anchor, _joint=joint, _placed=placed, _transcript=transcript, _hash=hash_value):
        yield


def evaluate_file(path, length, **context):
    message = FileInput(path, length)
    with streaming_reference():
        result = reference.evaluate_suite(message, **context)
    if result.pop("message") is not message:
        raise ValueError("independent reference replaced its input")
    return result


def compare_stream(path, expected):
    """Compare every byte, retaining the first exact offset on disagreement."""
    actual_hash, expected_hash = hashlib.sha256(), hashlib.sha256()
    offset = 0
    maximum_chunk = 0
    with Path(path).open("rb") as source:
        for wanted in expected.chunks():
            maximum_chunk = max(maximum_chunk, len(wanted))
            got = source.read(len(wanted))
            actual_hash.update(got)
            expected_hash.update(wanted)
            if got != wanted:
                common = min(len(got), len(wanted))
                position = next((index for index in range(common) if got[index] != wanted[index]), common)
                return {"status": "error", "first_offset": offset + position, "actual_byte": got[position] if position < len(got) else None, "expected_byte": wanted[position] if position < len(wanted) else None, "compared_prefix_bytes": offset + position}
            offset += len(wanted)
        extra = source.read(1)
        if extra:
            return {"status": "error", "first_offset": offset, "actual_byte": extra[0], "expected_byte": None, "compared_prefix_bytes": offset}
    if offset != len(expected):
        raise ValueError("reference stream length differs from its descriptor")
    return {"status": "ok", "bytes_compared": offset, "expected_bytes": len(expected), "actual_bytes": Path(path).stat().st_size, "expected_sha256": expected_hash.hexdigest(), "actual_sha256": actual_hash.hexdigest(), "maximum_comparison_chunk": maximum_chunk}
