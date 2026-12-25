"""Exercise the real Python lease code with barriers, never unsafe Rust races."""

import ast
import ctypes
from contextvars import ContextVar
from contextlib import contextmanager
import gc
from pathlib import Path
from threading import Barrier, Event, RLock, Thread, get_ident, local
import unittest
import weakref

SOURCE = Path(__file__).resolve().parents[1] / "bindings/python/sigma/_native.py"


class Harness:
    def __init__(self):
        names = {"_LeaseState", "Owner", "CallbackState", "_family", "_queue_free",
                 "_drain_frees", "_finalize_owner", "_lease_guard", "call", "check",
                 "_owner_adopter", "create", "copy_bytes", "response_values"}
        constants = {"_LEASE_LOCK", "_LEASE_CONTEXT", "_ACTIVE_OBSERVERS", "_PENDING_FREES", "_EXCLUSIVE_KINDS", "_OPTION_WRITES", "_INVOKE_HOOK"}
        nodes = []
        for node in ast.parse(SOURCE.read_text()).body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef)) and node.name in names:
                nodes.append(node)
            elif isinstance(node, ast.Assign) and any(
                    isinstance(target, ast.Name) and target.id in constants for target in node.targets):
                nodes.append(node)
        self.functions, self.freed = {}, []
        self.namespace = {"C": ctypes, "H": ctypes.c_void_p, "weakref": weakref, "RLock": RLock,
                          "local": local, "contextmanager": contextmanager,
                          "get_ident": get_ident,
                          "ContextVar": ContextVar, "fn": lambda name: self.functions[name]}
        self.namespace.update(zip(("OK", "ARGUMENT", "DECODE", "LIMIT", "IO", "CHANGED",
            "STATE", "CANCELLED", "BACKEND", "BUFFER", "UNSUPPORTED", "CALLBACK", "INTERNAL", "RANGE"), range(14)))
        self.namespace.update({"Z": ctypes.c_size_t, "U8": ctypes.c_uint8,
                               "U32": ctypes.c_uint32, "U64": ctypes.c_uint64})
        exec(compile(ast.Module(body=nodes, type_ignores=[]), str(SOURCE), "exec"), self.namespace)
        self.Owner, self.call = self.namespace["Owner"], self.namespace["call"]

    def owner(self, kind, address, keepalive=(), callbacks=()):
        return self.Owner(kind, address, keepalive, callbacks=callbacks,
                          free=lambda pointer: self.freed.append(pointer.value))

    def blocked(self, *owners):
        entered, release = Event(), Event()
        errors = []

        def native(*arguments):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("test native barrier")
            return 0

        self.functions["blocked"] = native

        def invoke():
            try:
                self.call("blocked", *owners)
            except BaseException as error:
                errors.append(error)

        thread = Thread(target=invoke)
        thread.start()
        if not entered.wait(5):
            release.set(); thread.join(); raise AssertionError("native call not entered")
        return release, thread, errors


class OwnerLeaseTests(unittest.TestCase):
    def test_exclusive_call_and_cursor_dependency_reject_conflicts_and_close(self):
        h = Harness(); parent = h.owner("private_source", 11)
        cursor = h.owner("source_cursor", 12, keepalive=(parent,))
        release, thread, errors = h.blocked(parent)
        try:
            with self.assertRaises(RuntimeError): h.call("blocked", parent)
            with self.assertRaises(RuntimeError): h.call("blocked", cursor)
            with self.assertRaises(RuntimeError): cursor.close()
            with self.assertRaises(RuntimeError): parent.close()
            self.assertFalse(parent.closed); self.assertFalse(cursor.closed)
            self.assertEqual(h.freed, [])
        finally:
            release.set(); thread.join()
        self.assertEqual(errors, []); self.assertEqual(parent._active, 0)
        parent.close(); cursor.close(); parent.close(); cursor.close()
        self.assertEqual(h.freed, [11, 12])

    def test_reentry_fails_without_waiting(self):
        h = Harness(); owner = h.owner("hasher", 21)
        def native(*arguments):
            with self.assertRaises(RuntimeError): h.call("reenter", owner)
            return 0
        h.functions["reenter"] = native
        h.call("reenter", owner); self.assertEqual(owner._active, 0); owner.close()

    def test_immutable_owners_and_option_snapshots_can_share(self):
        for kind in ("context", "result", "cancel", "private_response", "options"):
            with self.subTest(kind=kind):
                h = Harness(); owner = h.owner(kind, 31); barrier = Barrier(3); errors = []
                def native(*arguments): barrier.wait(5); barrier.wait(5); return 0
                h.functions["shared"] = native
                def invoke():
                    try: h.call("shared", owner)
                    except BaseException as error: errors.append(error)
                threads = [Thread(target=invoke) for _ in range(2)]
                for thread in threads: thread.start()
                barrier.wait(5)
                try:
                    self.assertEqual(owner._active, 2)
                    with self.assertRaises(RuntimeError): owner.close()
                finally:
                    barrier.wait(5)
                    for thread in threads: thread.join()
                self.assertEqual(errors, []); self.assertEqual(owner._active, 0); owner.close()

    def test_option_setter_cannot_race_with_snapshots(self):
        h = Harness(); owner = h.owner("options", 41)
        release, thread, errors = h.blocked(owner)
        try:
            with self.assertRaises(RuntimeError): h.call("options_observe", owner)
        finally:
            release.set(); thread.join()
        self.assertEqual(errors, []); owner.close()

    def test_cursor_finalizer_defers_until_parent_native_call_finishes(self):
        h = Harness(); parent = h.owner("private_source", 51)
        cursor = h.owner("source_cursor", 52, keepalive=(parent,)); reference = weakref.ref(cursor)
        release, thread, errors = h.blocked(parent)
        try:
            del cursor; gc.collect()
            self.assertIsNone(reference()); self.assertEqual(h.freed, [])
            self.assertEqual(len(h.namespace["_PENDING_FREES"]), 1)
        finally:
            release.set(); thread.join()
        self.assertEqual(errors, []); self.assertEqual(h.freed, [52])
        self.assertEqual(h.namespace["_PENDING_FREES"], [])
        parent.close(); self.assertEqual(h.freed, [52, 51])

    def test_parent_keepalive_survives_until_cursor_and_cycles_do_not_leak(self):
        h = Harness(); parent = h.owner("private_source", 61)
        cursor = h.owner("source_cursor", 62, keepalive=(parent,)); parent_ref = weakref.ref(parent)
        del parent; gc.collect(); self.assertIsNotNone(parent_ref()); self.assertEqual(h.freed, [])
        cursor.close(); del cursor; gc.collect()
        self.assertIsNone(parent_ref()); self.assertEqual(sorted(h.freed), [61, 62])
        cycle = []; owner = h.owner("source", 63, keepalive=(cycle,)); cycle.append(owner)
        reference = weakref.ref(owner); del owner, cycle; gc.collect()
        self.assertIsNone(reference()); self.assertEqual(h.freed.count(63), 1)

    def test_callback_exception_context_is_restored_and_lease_released(self):
        h = Harness(); state = h.namespace["CallbackState"](); marker = object()
        state._error.set(marker); owner = h.owner("source", 71, callbacks=(state,))
        def failed(*arguments): return state.retain(ValueError("callback failure"))
        h.functions["failed"] = failed
        with self.assertRaisesRegex(ValueError, "callback failure"): h.call("failed", owner)
        self.assertIs(state._error.get(), marker); self.assertEqual(owner._active, 0); owner.close()

    def test_lookup_failure_releases_lease_and_preserves_requested_state_error(self):
        h = Harness(); owner = h.owner("source", 81)
        with self.assertRaises(KeyError): h.call("absent", owner)
        self.assertEqual(owner._active, 0); owner.close()
        class ClosedError(RuntimeError): pass
        with self.assertRaises(ClosedError): h.call("absent", owner, state_error=ClosedError)

    def test_owner_adoption_finishes_before_dependency_lease_is_released(self):
        h = Harness(); parent = h.owner("private_source", 91)
        h.functions["create"] = lambda *arguments: 0
        def adopt():
            self.assertEqual(parent._active, 1)
            with self.assertRaises(RuntimeError): parent.close()
            return h.owner("source_cursor", 92, keepalive=(parent,))
        cursor = h.call("create", parent, _on_success=adopt)
        self.assertEqual(parent._active, 0)
        self.assertIs(cursor.keepalive[0], parent)
        def fail_adoption():
            self.assertEqual(parent._active, 1)
            raise MemoryError("owner allocation")
        with self.assertRaises(MemoryError):
            h.call("create", parent, _on_success=fail_adoption)
        self.assertEqual(parent._active, 0)
        cursor.close(); parent.close()

    def test_gc_inside_coordinator_queues_free_without_holding_lock_across_native(self):
        h = Harness(); freed = []
        def free(pointer):
            self.assertEqual(h.namespace["_LEASE_CONTEXT"].depth, 0)
            acquired = Event()
            def other_thread():
                with h.namespace["_LEASE_LOCK"]: acquired.set()
            thread = Thread(target=other_thread); thread.start(); thread.join(5)
            self.assertTrue(acquired.is_set())
            freed.append(pointer.value)
        owner = h.Owner("private_source", 101, free=free)
        reference = weakref.ref(owner)
        with h.namespace["_lease_guard"]():
            del owner; gc.collect()
            self.assertIsNone(reference()); self.assertEqual(freed, [])
            self.assertEqual(len(h.namespace["_PENDING_FREES"]), 1)
        self.assertEqual(freed, [101]); self.assertEqual(h.namespace["_PENDING_FREES"], [])

    def test_only_observers_allow_same_thread_reentry(self):
        h = Harness(); owner = h.owner("observer", 111)
        def inner(*arguments):
            self.assertEqual(owner._active, 2)
            with self.assertRaises(RuntimeError): owner.close()
            return 0
        def outer(*arguments):
            h.call("inner", owner)
            self.assertEqual(owner._active, 1)
            self.assertTrue(owner._lease.exclusive)
            return 0
        h.functions.update(inner=inner, outer=outer)
        h.call("outer", owner); self.assertEqual(owner._active, 0)
        release, thread, errors = h.blocked(owner)
        try:
            with self.assertRaises(RuntimeError): h.call("inner", owner)
        finally:
            release.set(); thread.join()
        self.assertEqual(errors, []); owner.close()
        for kind in ("primitive", "transcript", "placement", "raw_hash", "backend_session"):
            owner = h.owner(kind, 112)
            def reenter(*arguments):
                with self.assertRaises(RuntimeError): h.call("reenter", owner)
                return 0
            h.functions["reenter"] = reenter
            h.call("reenter", owner); owner.close()

    def test_active_observers_and_retained_dependencies_are_deduplicated(self):
        h = Harness(); observer = h.owner("observer", 121)
        primitive = h.owner("primitive", 122, keepalive=(observer,))
        context = h.namespace["_ACTIVE_OBSERVERS"]
        token = context.set((observer, observer))
        def native(*arguments):
            self.assertEqual(observer._active, 1)
            self.assertEqual(primitive._active, 1)
            return 0
        h.functions["observed"] = native
        try:
            h.call("observed", primitive)
        finally:
            context.reset(token)
        self.assertEqual(context.get(), ())
        release, thread, errors = h.blocked(primitive)
        try:
            with self.assertRaises(RuntimeError): h.call("observed", observer)
        finally:
            release.set(); thread.join()
        self.assertEqual(errors, []); primitive.close(); observer.close()

    def test_partial_owner_allocation_frees_publication_once_under_dependency_lease(self):
        for partial in (False, True):
            with self.subTest(partial=partial):
                h = Harness(); parent = h.owner("private_source", 131)
                freed = []
                def release(pointer):
                    self.assertEqual(parent._active, 1)
                    freed.append(pointer.value)
                def native(*arguments):
                    ctypes.cast(arguments[-1], ctypes.POINTER(ctypes.c_void_p))[0] = 132
                    return 0
                h.functions["create_cursor"] = native
                class FailingOwner(h.Owner):
                    def __init__(self, *arguments, **keywords):
                        if partial:
                            super().__init__(*arguments, **keywords)
                        raise MemoryError("owner allocation")
                h.namespace["Owner"] = FailingOwner
                # The dependency traversal must keep recognizing existing Owners.
                # Make only construction fail, preserving isinstance on its base.
                class ConstructionFailure(type):
                    def __instancecheck__(cls, instance): return isinstance(instance, h.Owner)
                    def __call__(cls, *args, **kwargs): return FailingOwner(*args, **kwargs)
                h.namespace["Owner"] = ConstructionFailure("Owner", (), {})
                with self.assertRaises(MemoryError):
                    h.namespace["create"]("source_cursor", "create_cursor", parent,
                        keepalive=(parent,), free=release)
                gc.collect()
                self.assertEqual(freed, [132]); self.assertEqual(parent._active, 0)
                self.assertEqual(h.namespace["_PENDING_FREES"], [])
                parent.close()

    def test_published_owner_is_cleaned_if_invocation_hook_fails_before_adoption(self):
        h = Harness(); parent = h.owner("private_source", 141); freed = []
        def native(*arguments):
            ctypes.cast(arguments[-1], ctypes.POINTER(ctypes.c_void_p))[0] = 142
            return 0
        def hook(function, name, raw, owners):
            function(*raw)
            raise MemoryError("invocation response allocation")
        def release(pointer):
            self.assertEqual(parent._active, 1)
            freed.append(pointer.value)
        h.functions["create_cursor"] = native; h.namespace["_INVOKE_HOOK"] = hook
        with self.assertRaises(MemoryError):
            h.namespace["create"]("source_cursor", "create_cursor", parent,
                keepalive=(parent,), free=release)
        self.assertEqual(freed, [142]); self.assertEqual(parent._active, 0)
        h.namespace["_INVOKE_HOOK"] = None; h.functions["ok"] = lambda *args: 0
        h.call("ok", parent); parent.close()

    def test_explicit_deferred_close_retains_dependencies_until_call_finishes(self):
        h = Harness()
        class Keepalive: pass
        borrowed = Keepalive(); reference = weakref.ref(borrowed)
        parent = h.owner("private_source", 151, keepalive=(borrowed,))
        del borrowed
        release, thread, errors = h.blocked(parent)
        try:
            parent.close_deferred(); parent.close_deferred()
            self.assertTrue(parent.closed)
            with self.assertRaises(RuntimeError): h.call("blocked", parent)
            gc.collect(); self.assertIsNotNone(reference()); self.assertEqual(h.freed, [])
        finally:
            release.set(); thread.join()
        self.assertEqual(errors, []); self.assertEqual(h.freed, [151])
        gc.collect(); self.assertIsNone(reference())
        self.assertEqual(h.namespace["_PENDING_FREES"], [])


if __name__ == "__main__":
    unittest.main()
