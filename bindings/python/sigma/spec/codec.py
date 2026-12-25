"""Bounded canonical record helpers delegated to the native implementation."""
from __future__ import annotations

from typing import Iterable
from sigma import _native
from sigma.spec.encoding import DecodeError, _checked_fields

RECORD_VERSION = 3
MAX_RECORD_BODY_LENGTH = 1 << 20
MAX_SEQUENCE_ITEMS = 64
MAX_SEQUENCE_ITEM_LENGTH = 1 << 16


def validate_record_prefix(data: bytes, *, magic: bytes, expected_fields: tuple[tuple[int, bytes], ...]) -> None:
    if not isinstance(data, bytes):
        raise DecodeError("record must be bytes")
    if not isinstance(magic, bytes) or len(magic) != 8:
        raise ValueError("record magic must be exactly 8 bytes")
    tags, values = _checked_fields(expected_fields)
    _native.private_call(11, tags, (data, magic, *values))


def encode_record(magic: bytes, fields: Iterable[tuple[int, bytes]]) -> bytes:
    if not isinstance(magic, bytes) or len(magic) != 8:
        raise ValueError("record magic must be exactly 8 bytes")
    tags, values = _checked_fields(fields)
    return _native.private_call(9, tags, (magic, *values))[1][0]


def decode_record(data: bytes, *, magic: bytes, allowed_tags: frozenset[int], required_tags: frozenset[int] | None = None) -> dict[int, bytes]:
    if not isinstance(data, bytes):
        raise TypeError("record encoding must be bytes")
    allowed = tuple(map(int, allowed_tags))
    required = () if required_tags is None else tuple(map(int, required_tags))
    count = (1 << 64) - 1 if required_tags is None else len(required)
    tags, values = _native.private_call(10, (len(allowed), count, *allowed, *required), (data, magic))
    return dict(zip(tags, values))


def encode_bytes_sequence(values: Iterable[bytes]) -> bytes:
    items = tuple(values)
    if not items or len(items) > MAX_SEQUENCE_ITEMS:
        raise ValueError("byte sequence item count is out of range")
    for item in items:
        if not isinstance(item, bytes):
            raise TypeError("byte sequence items must be bytes")
        if not item or len(item) > MAX_SEQUENCE_ITEM_LENGTH:
            raise ValueError("byte sequence item length is out of range")
    return _native.private_call(12, blobs=items)[1][0]


def decode_bytes_sequence(data: bytes) -> tuple[bytes, ...]:
    if not isinstance(data, bytes) or len(data) < 2:
        raise DecodeError("truncated byte sequence")
    return _native.private_call(13, blobs=(data,))[1]
