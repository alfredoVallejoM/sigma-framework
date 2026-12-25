"""Synchronous native observations and owned, invocation-local diagnostics."""

from __future__ import annotations

import ctypes as C
from contextlib import contextmanager
from contextvars import ContextVar

from sigma import _native as n

_COUNTER_OWNER = ContextVar('sigma_counter_owner', default=None)
_CAPTURE_OWNER = ContextVar('sigma_capture_owner', default=None)
_CAPTURE_RECORDS = ContextVar('sigma_capture_records', default=None)

_AUXILIARY = frozenset('sigma_py_v1_' + name for name in (
    'info', 'scalar', 'copy', 'free', 'observer_new', 'observer_query',
    'observer_free', 'invoke'))


@contextmanager
def observation(slot, owner):
    token = slot.set(owner)
    active = tuple({id(value): value for value in (
        _COUNTER_OWNER.get(), _CAPTURE_OWNER.get()) if value is not None}.values())
    leases = n._ACTIVE_OBSERVERS.set(active)
    try:
        yield
    finally:
        n._ACTIVE_OBSERVERS.reset(leases)
        slot.reset(token)


def observer(flags, limit=0):
    return n.create('observer', 'sigma_py_v1_observer_new', flags, limit,
        free=n.fn('sigma_py_v1_observer_free'))


def snapshot(owner):
    with n.create('private_response', 'sigma_py_v1_observer_query', owner,
            free=n.fn('sigma_py_v1_free')) as response:
        scalars, blobs = n.response_values(response, operation=0)
    if len(scalars) < 4:
        raise RuntimeError('native observer snapshot has an incomplete header')
    compat, physical, captured, retained = scalars[:4]
    end = 4 + 5 * (compat + physical)
    if len(scalars) != end + captured or len(blobs) != captured:
        raise RuntimeError('native observer snapshot has an invalid shape')
    rows = tuple(tuple(scalars[index:index + 5]) for index in range(4, end, 5))
    return rows[:compat], rows[compat:], tuple(zip(scalars[end:], blobs)), retained


def _raw_response(response):
    """Read only the fixed invoke envelope, without reentering the call hook."""
    operation, scalars, blobs = n.U32(), n.Z(), n.Z()
    n.check(n.fn('sigma_py_v1_info')(response, C.byref(operation), C.byref(scalars), C.byref(blobs)))
    if (operation.value, scalars.value, blobs.value) != (0, 3, 1):
        raise RuntimeError('native invocation response has an invalid shape')
    values = []
    for index in range(3):
        value = n.U64()
        n.check(n.fn('sigma_py_v1_scalar')(response, index, C.byref(value)))
        values.append(value.value)
    needed = n.Z()
    copy = n.fn('sigma_py_v1_copy')
    n.check(copy(response, 0, None, 0, C.byref(needed)))
    capacity = needed.value
    destination = (n.U8 * capacity)() if capacity else None
    if capacity:
        n.check(copy(response, 0, destination, capacity, C.byref(needed)))
        if needed.value != capacity:
            raise RuntimeError('native invocation diagnostic changed length')
    message = bytes(destination).decode('utf-8') if destination is not None else ''
    status, has_errno, bits = values
    if status > 0x7fffffff or has_errno not in (0, 1) or bits > 0xffffffff or (not has_errno and bits):
        raise RuntimeError('native invocation response has invalid status or errno')
    return status, message or None, C.c_int32(bits).value if has_errno else None


def invoke(function, name, raw, owners):
    if name in _AUXILIARY:
        return function(*raw), None, None
    failure = None
    returned = None

    @n.INVOKE
    def callback(_user):
        nonlocal failure, returned
        try:
            returned = function(*raw)
            return n.OK if returned is None else returned
        except BaseException as error:
            failure = error, error.__traceback__
            return n.CALLBACK

    counter, capture = _COUNTER_OWNER.get(), _CAPTURE_OWNER.get()
    output = n.H()
    # The outer call already leases every active observer and owner dependency.
    # This sole Response is never exposed and always freed before those leases.
    try:
        transport = n.fn('sigma_py_v1_invoke')(
            counter.pointer if counter is not None else None,
            capture.pointer if capture is not None else None,
            callback, None, C.byref(output))
        if failure is not None:
            error, traceback = failure
            raise error.with_traceback(traceback)
        n.check(transport)
        if not output.value:
            raise RuntimeError('native invocation did not publish its response')
        status, diagnostic, errno = _raw_response(output)
        return (None if returned is None and status == n.OK else status), diagnostic, errno
    finally:
        records = _CAPTURE_RECORDS.get()
        if records is not None:
            records._dirty = True
        if output.value:
            n.fn('sigma_py_v1_free')(output)
