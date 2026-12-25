"""Native parameter derivation and a borrowed external byte-reader adapter."""
from __future__ import annotations

from typing import Protocol
from sigma import _native as n
from sigma.binding.types import PersistentBinding, TrajectoryParameters
from sigma.crypto.primitives import ShakeReader
from sigma.spec.context import Context
from sigma.spec.ids import DomainId
from sigma.spec.transcript import encode_transcript
from sigma.suites.registry import get_suite


class ByteReader(Protocol):
    def read(self, length: int) -> bytes: ...


def sample_uniform(reader: ByteReader, minimum: int, maximum: int) -> int:
    if not callable(getattr(reader, 'read', None)):
        raise TypeError('reader must provide read(length)')
    for name, value in (('minimum', minimum), ('maximum', maximum)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f'{name} must be int')
    if minimum < 0:
        raise ValueError('minimum must be non-negative')
    if maximum < minimum:
        raise ValueError('sample range is inverted')
    state, current = n.CallbackState(), None

    @n.READ_EXACT
    def read(user, length, output):
        nonlocal current
        try:
            data = reader.read(length)
            if not isinstance(data, bytes):
                raise TypeError('reader output must be bytes')
            if len(data) != length:
                raise ValueError('reader returned an unexpected number of bytes')
            current = n.byte_input(data)
            output[0] = n.BytesArg(n.C.cast(current, n.P(n.U8)), len(data))
            return n.OK
        except BaseException as error:
            return state.retain(error)

    if maximum > n.MAX_U64:
        left = minimum.to_bytes(max(1, (minimum.bit_length() + 7) // 8), 'big')
        right = maximum.to_bytes(max(1, (maximum.bit_length() + 7) // 8), 'big')
        with n.create('private_response', 'sigma_py_v1_sample_wide',
                n.byte_input(left), len(left), n.byte_input(right), len(right), read, None,
                callbacks=(state,), free=n.fn('sigma_py_v1_free')) as response:
            return int.from_bytes(n.response_values(response)[1][0], 'big')
    result = n.U64()
    n.call('sigma_py_v1_sample', minimum, maximum, read, None, n.C.byref(result), callbacks=(state,))
    return result.value


def derive_trajectory_parameters(context: Context, binding: PersistentBinding) -> TrajectoryParameters:
    if not isinstance(context, Context):
        raise TypeError('context must be Context')
    if not isinstance(binding, PersistentBinding):
        raise TypeError('binding must be PersistentBinding')
    if binding.anchor.suite_id != context.suite_id:
        raise ValueError('binding and context suites do not match')
    suite = get_suite(context.suite_id)
    transcript = encode_transcript(DomainId.PARAMETER_DERIVATION,
        ((1, context.to_bytes()), (2, binding.to_bytes())))
    reader = ShakeReader(DomainId.PARAMETER_DERIVATION, transcript)
    target_round = sample_uniform(reader, suite.t_min, suite.t_max)
    state_count = sample_uniform(reader, suite.k_min, suite.k_max)
    return TrajectoryParameters(target_round, state_count)
