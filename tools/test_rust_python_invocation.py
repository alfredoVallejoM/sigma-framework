"""Exercise Python observation/lease plumbing without unsafe native races."""

import ast
import asyncio
import ctypes as C
from contextvars import ContextVar
from pathlib import Path
import runpy
import sys
from types import ModuleType, SimpleNamespace
import unittest

from tools.test_rust_python_leases import Harness

ROOT = Path(__file__).resolve().parents[1]
IDS = runpy.run_path(str(ROOT / 'sigma/spec/ids.py'))
AlgorithmId, DomainId = IDS['AlgorithmId'], IDS['DomainId']
ALGORITHM, DOMAIN = next(iter(AlgorithmId)), next(iter(DomainId))


def load(name, relative, **namespace):
    tree = ast.parse((ROOT / relative).read_text())
    tree.body = [node for node in tree.body if not (isinstance(node, ast.ImportFrom)
                 and node.module and node.module.startswith('sigma'))]
    module = ModuleType(name); module.__dict__.update(namespace); sys.modules[name] = module
    exec(compile(tree, str(ROOT / relative), 'exec'), module.__dict__)
    return module


def put(pointer, kind, value):
    C.cast(pointer, C.POINTER(kind))[0] = value


class Binding:
    def __init__(self):
        self.h = Harness()
        self.n = SimpleNamespace(**self.h.namespace)
        self.n.INVOKE = C.CFUNCTYPE(C.c_int32, C.c_void_p)
        self.responses, self.observers, self.frames, self.freed = {}, {}, [], []
        self.next = 200
        self.h.functions.update({
            'sigma_py_v1_info': self.info, 'sigma_py_v1_scalar': self.scalar,
            'sigma_py_v1_copy': self.copy, 'sigma_py_v1_free': self.free,
            'sigma_py_v1_invoke': self.invoke, 'sigma_py_v1_observer_new': self.observer_new,
            'sigma_py_v1_observer_query': self.query, 'sigma_py_v1_observer_free': self.observer_free})
        self.invocation = load('_sigma_test_invocation', 'bindings/python/sigma/_invocation.py', n=self.n)
        self.h.namespace['_INVOKE_HOOK'] = self.invocation.invoke
        self.instrumentation = load('_sigma_test_instrumentation', 'bindings/python/sigma/instrumentation.py',
            invocation=self.invocation, AlgorithmId=AlgorithmId, DomainId=DomainId)

    def allocate(self, table, value, out):
        self.next += 1; table[self.next] = value
        put(out, C.c_void_p, self.next)

    def observer_new(self, flags, limit, out):
        self.allocate(self.observers, {'flags': flags, 'limit': limit, 'counts': [],
            'physical': [], 'records': []}, out)
        return 0

    def observer_free(self, pointer):
        self.observers.pop(pointer.value); return None

    def query(self, pointer, out):
        value = self.observers[pointer.value]
        rows = [*value['counts'], *value['physical']]
        records = value['records']
        words = [len(value['counts']), len(value['physical']), len(records),
                 sum(len(data) for _, data in records)]
        words.extend(item for row in rows for item in row)
        words.extend(algorithm for algorithm, _ in records)
        self.allocate(self.responses, (tuple(words), tuple(data for _, data in records)), out)
        return 0

    def invoke(self, counter, capture, callback, user, out):
        frame = {}; self.frames.append(frame)
        try:
            status = callback(user)
        finally:
            self.frames.pop()
        detail = frame.get(status, (None, None)) if status else (None, None)
        errno, message = detail
        self.allocate(self.responses, ((status, int(errno is not None), (errno or 0) & 0xffffffff),
            ((message or '').encode(),)), out)
        return 0

    def info(self, pointer, operation, scalars, blobs):
        words, data = self.responses[pointer.value]
        put(operation, C.c_uint32, 0); put(scalars, C.c_size_t, len(words)); put(blobs, C.c_size_t, len(data))
        return 0

    def scalar(self, pointer, index, out):
        put(out, C.c_uint64, self.responses[pointer.value][0][index]); return 0

    def copy(self, pointer, index, destination, capacity, needed):
        data = self.responses[pointer.value][1][index]
        put(needed, C.c_size_t, len(data))
        if destination is not None and capacity:
            C.memmove(destination, data, len(data))
        return 0

    def free(self, pointer):
        self.responses.pop(pointer.value); self.freed.append(pointer.value)

    def emit(self, data):
        def operation():
            owner = self.invocation._CAPTURE_OWNER.get()
            if owner is not None:
                self.observers[owner.pointer.value]['records'].append((int(ALGORITHM), data))
            return 0
        self.h.functions['emit'] = operation
        self.h.call('emit')


class InvocationTests(unittest.TestCase):
    def test_errno_owned_message_success_and_nested_errors_are_independent(self):
        b = Binding()
        def absent():
            b.frames[-1][4] = 2, 'missing native file'
            return 4
        b.h.functions['absent'] = absent
        with self.assertRaises(FileNotFoundError) as caught: b.h.call('absent')
        self.assertEqual(caught.exception.errno, 2)
        self.assertEqual(caught.exception.strerror, 'missing native file')
        def outer():
            b.frames[-1][1] = None, 'outer argument'
            with self.assertRaises(FileNotFoundError): b.h.call('absent')
            return 1
        b.h.functions['outer'] = outer
        with self.assertRaisesRegex(ValueError, 'outer argument'): b.h.call('outer')
        b.h.functions['ok'] = lambda: 0
        b.h.call('ok'); self.assertEqual(b.responses, {}); self.assertEqual(b.frames, [])

    def test_python_baseexception_is_retained_and_all_leases_are_released(self):
        b = Binding(); owner = b.h.owner('source', 55)
        class Sentinel(BaseException): pass
        error = Sentinel('callback')
        def fail(*args): raise error
        b.h.functions['fail'] = fail
        with self.assertRaises(Sentinel) as caught: b.h.call('fail', owner)
        self.assertIs(caught.exception, error); self.assertEqual(owner._active, 0)
        self.assertEqual(b.responses, {}); owner.close()

    def test_compatibility_and_physical_counts_are_distinct_and_merges_do_not_repeat(self):
        b = Binding(); m = b.instrumentation
        with m.count_primitives() as counters:
            data = b.observers[counters._owner.pointer.value]
            data['counts'] = [(int(ALGORITHM), int(DOMAIN), 2, 20, 128)]
            data['physical'] = [(int(ALGORITHM), int(DOMAIN), 1, 10, 64)]
            counters.merge((m.PrimitiveCount(ALGORITHM, DOMAIN, 3, 30, 192),))
            for _ in range(2):
                self.assertEqual(counters.counts[0].calls, 5)
                self.assertEqual(counters.physical_counts[0].calls, 1)
        self.assertIsNone(m.active_counters())
        self.assertEqual(counters.counts[0].calls, 5)

    def test_capture_is_live_ordered_mutable_and_restores_nested_scopes(self):
        b = Binding(); m = b.instrumentation
        with m.capture_oracle_inputs() as outer:
            self.assertIsInstance(outer, list)
            b.emit(b'first'); self.assertEqual([record.data for record in outer], [b'first'])
            m.record_oracle_input(ALGORITHM, b'manual')
            with m.capture_oracle_inputs() as inner:
                b.emit(b'inner'); self.assertEqual(inner[0].data, b'inner')
            b.emit(b'last')
            self.assertEqual([record.data for record in outer], [b'first', b'manual', b'last'])
            del outer[0]; outer.append(m.OracleInput(ALGORITHM, b'append'))
            self.assertEqual([record.data for record in outer.copy()], [b'manual', b'last', b'append'])
        self.assertIsNone(m.active_capture()); self.assertEqual(b.n._ACTIVE_OBSERVERS.get(), ())
        self.assertEqual([record.data for record in inner], [b'inner'])

    def test_manual_observation_functions_match_original_in_nested_contexts(self):
        original = load('_sigma_test_original_instrumentation', 'sigma/instrumentation.py',
                        AlgorithmId=AlgorithmId, DomainId=DomainId)
        def run(module):
            with module.count_primitives() as outer, module.capture_oracle_inputs() as records:
                module.record_primitive_call(ALGORITHM, DOMAIN, 11, 64)
                module.record_oracle_input(ALGORITHM, b'first')
                with module.count_primitives() as inner, module.capture_oracle_inputs() as captured:
                    module.record_primitive_call(ALGORITHM, DOMAIN, 22, 128)
                    module.record_oracle_input(ALGORITHM, b'inner')
                outer.merge(inner.counts)
                module.extend_oracle_inputs(captured)
                module.record_primitive_call(ALGORITHM, DOMAIN, 33, 256)
            return [(int(row.algorithm), int(row.domain), row.calls, row.input_bytes, row.output_bytes)
                    for row in outer.counts], [(int(row.algorithm), row.data) for row in records]
        self.assertEqual(run(Binding().instrumentation), run(original))

    def test_async_tasks_keep_observer_slots_and_records_isolated(self):
        b = Binding(); m = b.instrumentation
        async def run():
            entered = [asyncio.Event(), asyncio.Event()]
            async def task(index):
                with m.count_primitives() as counters, m.capture_oracle_inputs() as records:
                    counter = b.invocation._COUNTER_OWNER.get()
                    entered[index].set(); await entered[1 - index].wait()
                    self.assertIs(m.active_counters(), counters)
                    self.assertIs(b.invocation._COUNTER_OWNER.get(), counter)
                    b.emit(bytes([index]))
                return [record.data for record in records]
            return await asyncio.gather(task(0), task(1))
        self.assertEqual(asyncio.run(run()), [[b'\0'], [b'\1']])
        self.assertEqual(b.n._ACTIVE_OBSERVERS.get(), ())


if __name__ == '__main__':
    unittest.main()
