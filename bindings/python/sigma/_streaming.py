"""Pull one copied native placement block at a time."""
from sigma import _native as n


def iter_placed(base_chunks, binding, plan):
    from sigma.binding.history import RoundBinding
    state = n.CallbackState()
    iterator, current = None, None

    @n.NEXT
    def next_chunk(user, data, eof):
        nonlocal iterator, current
        try:
            if iterator is None:
                iterator = iter(base_chunks)
            try:
                chunk = next(iterator)
            except StopIteration:
                data[0] = n.BytesArg(None, 0)
                eof[0] = 1
                return n.OK
            if not isinstance(chunk, bytes):
                raise TypeError('base chunks must be bytes')
            current = n.byte_input(chunk)
            data[0] = n.BytesArg(n.C.cast(current, n.P(n.U8)), len(chunk))
            eof[0] = 0
            return n.OK
        except BaseException as error:
            return state.retain(error)

    binding_wire, plan_wire = binding.to_bytes(), plan.to_bytes()
    kind = 2 if isinstance(binding, RoundBinding) else 1
    with n.create('placement', 'sigma_py_v1_placed_new', kind,
            n.byte_input(binding_wire), len(binding_wire), n.byte_input(plan_wire), len(plan_wire),
            next_chunk, None, callbacks=(state,), keepalive=(next_chunk, base_chunks),
            free=n.fn('sigma_py_v1_placed_free')) as owner:
        while True:
            eof = n.U8()
            with n.create('private_response', 'sigma_py_v1_placed_next', owner, n.C.byref(eof),
                    free=n.fn('sigma_py_v1_free')) as response:
                _, blobs = n.response_values(response)
            if eof.value:
                return
            yield blobs[0]
