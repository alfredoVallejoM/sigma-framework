"""Integer and historical TLV helpers backed by the native compatibility ABI."""
from typing import Dict, FrozenSet, Iterable, Tuple
from sigma import _native
from sigma.validation import require_int

MAX_FIELD_LENGTH = 1 << 20
_DOMAIN_MAGIC = b"SIGMADST"


class DecodeError(ValueError):
    """The supplied bytes do not have a canonical Sigma encoding."""


def encode_uint(value: int, width: int) -> bytes:
    if width not in (1, 2, 4, 8):
        raise ValueError("integer width must be 1, 2, 4, or 8 bytes")
    checked = require_int("value", value, minimum=0, maximum=(1 << (width * 8)) - 1)
    return _native.private_call(1, (checked, int(width)))[1][0]


def decode_uint(data: bytes, width: int) -> int:
    if not isinstance(data, bytes):
        raise TypeError("encoded integer must be bytes")
    if width not in (1, 2, 4, 8):
        raise ValueError("integer width must be 1, 2, 4, or 8 bytes")
    if len(data) != width:
        raise DecodeError(f"expected {width}-byte integer")
    return _native.private_call(2, (int(width),), (data,))[0][0]


def _checked_fields(fields):
    tags, values = [], []
    previous = -1
    for tag, value in fields:
        if isinstance(tag, bool) or not isinstance(tag, int) or not 0 < tag <= 0xffff:
            raise ValueError("TLV tag must be an integer in [1, 65535]")
        if not isinstance(value, bytes):
            raise TypeError("TLV values must be bytes")
        if len(value) > MAX_FIELD_LENGTH:
            raise ValueError("TLV field exceeds the configured limit")
        if tag <= previous:
            raise ValueError("TLV tags must be unique and strictly increasing")
        tags.append(tag); values.append(value); previous = tag
    return tuple(tags), tuple(values)


def encode_tlv_field(tag: int, value: bytes) -> bytes:
    tags, values = _checked_fields(((tag, value),))
    return _native.private_call(7, tags, values)[1][0]


def encode_tlv(fields: Iterable[Tuple[int, bytes]]) -> bytes:
    tags, values = _checked_fields(fields)
    return _native.private_call(5, tags, values)[1][0]


def decode_tlv(data: bytes, *, allowed_tags: FrozenSet[int]) -> Dict[int, bytes]:
    if not isinstance(data, bytes):
        raise TypeError("encoded value must be bytes")
    tags, values = _native.private_call(6, tuple(map(int, allowed_tags)), (data,))
    return dict(zip(tags, values))


def encode_u16_sequence(values: Iterable[int]) -> bytes:
    items = tuple(values)
    if len(items) > 0xffff:
        raise ValueError("too many sequence items")
    for item in items:
        require_int("value", item, minimum=0, maximum=0xffff)
    return _native.private_call(3, items)[1][0]


def decode_u16_sequence(data: bytes) -> Tuple[int, ...]:
    if len(data) < 2:
        raise DecodeError("truncated sequence count")
    if not isinstance(data, bytes):
        raise TypeError("encoded integer must be bytes")
    return _native.private_call(4, blobs=(data,))[0]


def domain_tag(domain_id: int) -> bytes:
    require_int("value", domain_id, minimum=0, maximum=0xffff)
    return _native.private_call(8, (domain_id,))[1][0]
