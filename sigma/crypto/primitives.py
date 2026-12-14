"""Small wrappers around the fixed Sigma primitive registry."""

from __future__ import annotations

import hashlib
from typing import Any

from sigma.instrumentation import active_capture, record_oracle_input, record_primitive_call
from sigma.spec.ids import ALGORITHM_OUTPUT_SIZE, AlgorithmId, DomainId

MAX_SHAKE_READER_BYTES = 1 << 20


def domain_tag(domain: DomainId) -> bytes:
    if not isinstance(domain, DomainId):
        raise TypeError("domain must be DomainId")
    return b"SIGMA3DS" + int(domain).to_bytes(2, "big")


def _new_hash(algorithm: AlgorithmId) -> Any:
    if not isinstance(algorithm, AlgorithmId):
        raise TypeError("algorithm must be AlgorithmId")
    if algorithm is AlgorithmId.SHA512:
        return hashlib.sha512()
    if algorithm is AlgorithmId.SHA3_512:
        return hashlib.sha3_512()
    if algorithm is AlgorithmId.BLAKE2B_512:
        return hashlib.blake2b(digest_size=ALGORITHM_OUTPUT_SIZE)
    if algorithm is AlgorithmId.SHAKE256_512:
        return hashlib.shake_256()
    raise ValueError("unsupported algorithm")  # pragma: no cover


class HashAccumulator:
    """Incremental fixed-width hashing with an explicit domain."""

    def __init__(self, algorithm: AlgorithmId, domain: DomainId) -> None:
        self.algorithm = algorithm
        self.domain = domain
        self._hash = _new_hash(algorithm)
        prefix = domain_tag(domain)
        self._hash.update(prefix)
        self._input_bytes = len(prefix)
        self._capture = bytearray(prefix) if active_capture() is not None else None
        self._finished = False

    def update(self, data: bytes) -> None:
        if self._finished:
            raise RuntimeError("hash accumulator is finalized")
        if not isinstance(data, bytes):
            raise TypeError("hash input must be bytes")
        self._hash.update(data)
        self._input_bytes += len(data)
        if self._capture is not None:
            self._capture.extend(data)

    def digest(self) -> bytes:
        if self._finished:
            raise RuntimeError("hash accumulator is finalized")
        self._finished = True
        if self.algorithm is AlgorithmId.SHAKE256_512:
            digest = self._hash.digest(ALGORITHM_OUTPUT_SIZE)
        else:
            digest = self._hash.digest()
        if len(digest) != ALGORITHM_OUTPUT_SIZE:  # pragma: no cover
            raise RuntimeError("unexpected primitive output size")
        record_primitive_call(self.algorithm, self.domain, self._input_bytes, len(digest))
        if self._capture is not None:
            record_oracle_input(self.algorithm, bytes(self._capture))
        return digest


def hash_bytes(algorithm: AlgorithmId, domain: DomainId, data: bytes) -> bytes:
    accumulator = HashAccumulator(algorithm, domain)
    accumulator.update(data)
    return accumulator.digest()


class ShakeReader:
    """Deterministic SHAKE256 stream with a monotonic read cursor."""

    def __init__(self, domain: DomainId, seed: bytes) -> None:
        if not isinstance(seed, bytes):
            raise TypeError("seed must be bytes")
        self._domain = domain
        payload = domain_tag(domain) + seed
        self._input_bytes = len(payload)
        self._capture = payload if active_capture() is not None else None
        self._shake = hashlib.shake_256(payload)
        self._output = b""
        self._offset = 0

    def read(self, length: int) -> bytes:
        if isinstance(length, bool) or not isinstance(length, int):
            raise TypeError("length must be int")
        if not 0 <= length <= MAX_SHAKE_READER_BYTES:
            raise ValueError("length is out of range")
        end = self._offset + length
        if end > MAX_SHAKE_READER_BYTES:
            raise ValueError("total SHAKE reader output exceeds limit")
        if end > len(self._output):
            # hashlib has no consuming SHAKE API. Grow geometrically so tiny
            # consumers stay tiny and repeated reads have amortized linear cost.
            target = max(64, 1 << (end - 1).bit_length())
            produced = min(target, MAX_SHAKE_READER_BYTES)
            self._output = self._shake.digest(produced)
            record_primitive_call(
                AlgorithmId.SHAKE256_512, self._domain, self._input_bytes, produced
            )
            if self._capture is not None:
                record_oracle_input(AlgorithmId.SHAKE256_512, self._capture)
        output = self._output[self._offset : end]
        self._offset = end
        return output

    @property
    def buffered_bytes(self) -> int:
        """Current bounded XOF cache size, exposed for resource assertions."""
        return len(self._output)
