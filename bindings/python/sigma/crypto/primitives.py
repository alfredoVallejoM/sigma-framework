"""Typed Python owners for the fixed native Sigma primitive registry."""

from __future__ import annotations

from operator import index
import sys
from typing import Any

from sigma import _native
from sigma.spec.ids import ALGORITHM_OUTPUT_SIZE, AlgorithmId, DomainId

MAX_SHAKE_READER_BYTES = 1 << 20


class _RawHash:
    """A provider state without a Sigma domain, prefix, or observation record."""

    def __init__(self, algorithm):
        self._algorithm = algorithm
        self._owner = _native.create('raw_hash', 'sigma_py_v1_raw_new', int(algorithm),
            free=_native.fn('sigma_py_v1_raw_free'))

    @property
    def name(self):
        return {AlgorithmId.SHA512: 'sha512', AlgorithmId.SHA3_512: 'sha3_512',
            AlgorithmId.BLAKE2B_512: 'blake2b', AlgorithmId.SHAKE256_512: 'shake_256'}[self._algorithm]

    @property
    def block_size(self):
        return {AlgorithmId.SHA512: 128, AlgorithmId.SHA3_512: 72,
            AlgorithmId.BLAKE2B_512: 128, AlgorithmId.SHAKE256_512: 136}[self._algorithm]

    @property
    def digest_size(self):
        return 0 if self._algorithm is AlgorithmId.SHAKE256_512 else ALGORITHM_OUTPUT_SIZE

    def update(self, data, /):
        # A temporary contiguous copy is borrowed for this update only. Neither
        # Python nor Rust retains an input transcript for later recomputation.
        if not isinstance(data, bytes):
            view = memoryview(data)
            if not view.c_contiguous:
                raise BufferError('memoryview: underlying buffer is not C-contiguous')
            data = view.tobytes()
        _native.call('sigma_py_v1_raw_update', self._owner, _native.byte_input(data), len(data))

    def _digest(self, length):
        with _native.create('private_response', 'sigma_py_v1_raw_digest', self._owner,
                length, free=_native.fn('sigma_py_v1_free')) as response:
            return _native.response_values(response)[1][0]

    def digest(self):
        return self._digest(ALGORITHM_OUTPUT_SIZE)

    def hexdigest(self):
        return self.digest().hex()

    def copy(self):
        copied = object.__new__(type(self))
        copied._algorithm = self._algorithm
        copied._owner = _native.create('raw_hash', 'sigma_py_v1_raw_copy', self._owner,
            free=_native.fn('sigma_py_v1_raw_free'))
        return copied


class _RawShake(_RawHash):
    def digest(self, length):
        length = index(length)
        if length > sys.maxsize or length < -sys.maxsize - 1:
            raise OverflowError('Python int too large to convert to C ssize_t')
        if length < 0:
            # The original CPython SHAKE factory reports this exact category.
            raise SystemError('Negative size passed to PyBytes_FromStringAndSize')
        return self._digest(length)

    def hexdigest(self, length):
        return self.digest(length).hex()


class _RawBlake2b(_RawHash):
    MAX_DIGEST_SIZE = 64
    MAX_KEY_SIZE = 64
    SALT_SIZE = 16
    PERSON_SIZE = 16


def _new_hash(algorithm: AlgorithmId) -> Any:
    if not isinstance(algorithm, AlgorithmId):
        raise TypeError('algorithm must be AlgorithmId')
    provider = {AlgorithmId.SHA512: _RawHash, AlgorithmId.SHA3_512: _RawHash,
        AlgorithmId.BLAKE2B_512: _RawBlake2b, AlgorithmId.SHAKE256_512: _RawShake}[algorithm]
    return provider(algorithm)


def domain_tag(domain: DomainId) -> bytes:
    if not isinstance(domain, DomainId):
        raise TypeError("domain must be DomainId")
    return _native.private_call(14, (int(domain),))[1][0]


def _call(owner, operation, *, amount=0, data=b""):
    with _native.create('private_response', 'sigma_py_v1_primitive_call', owner,
            operation, amount, _native.byte_input(data), len(data),
            free=_native.fn('sigma_py_v1_free')) as response:
        return _native.response_values(response)


class HashAccumulator:
    """Incremental fixed-width hashing with an explicit native domain."""

    def __init__(self, algorithm: AlgorithmId, domain: DomainId) -> None:
        if not isinstance(algorithm, AlgorithmId):
            raise TypeError("algorithm must be AlgorithmId")
        if not isinstance(domain, DomainId):
            raise TypeError("domain must be DomainId")
        self.algorithm, self.domain = algorithm, domain
        self._owner = _native.create('primitive', 'sigma_py_v1_primitive_new',
            1, int(algorithm), int(domain), None, 0,
            free=_native.fn('sigma_py_v1_primitive_free'))
        self._finished = False

    def update(self, data: bytes) -> None:
        if self._finished:
            raise RuntimeError("hash accumulator is finalized")
        if not isinstance(data, bytes):
            raise TypeError("hash input must be bytes")
        _call(self._owner, 1, data=data)

    def digest(self) -> bytes:
        if self._finished:
            raise RuntimeError("hash accumulator is finalized")
        self._finished = True
        return _call(self._owner, 2)[1][0]


def hash_bytes(algorithm: AlgorithmId, domain: DomainId, data: bytes) -> bytes:
    accumulator = HashAccumulator(algorithm, domain)
    accumulator.update(data)
    return accumulator.digest()


class ShakeReader:
    """A native SHAKE stream retaining its bounded monotonic cursor."""

    def __init__(self, domain: DomainId, seed: bytes) -> None:
        if not isinstance(seed, bytes):
            raise TypeError("seed must be bytes")
        if not isinstance(domain, DomainId):
            raise TypeError("domain must be DomainId")
        self._owner = _native.create('primitive', 'sigma_py_v1_primitive_new',
            2, 0, int(domain), _native.byte_input(seed), len(seed),
            free=_native.fn('sigma_py_v1_primitive_free'))

    def read(self, length: int) -> bytes:
        if isinstance(length, bool) or not isinstance(length, int):
            raise TypeError("length must be int")
        if not 0 <= length <= MAX_SHAKE_READER_BYTES:
            raise ValueError("length is out of range")
        return _call(self._owner, 3, amount=length)[1][0]

    @property
    def buffered_bytes(self) -> int:
        return _call(self._owner, 4)[0][0]
