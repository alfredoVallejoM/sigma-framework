"""Real native pool reuse and explicit foreign-scheduler ownership."""

from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import replace
from threading import Thread
import unittest
from unittest.mock import patch

from sigma.backends import branches
from sigma import Context, Hasher, Suite
from sigma.instrumentation import active_capture, active_counters, capture_oracle_inputs, count_primitives
from sigma.rounds.trajectory import evaluate_deep_bytes
from sigma.spec.ids import AlgorithmId, DomainId


class BackendSessionTests(unittest.TestCase):
    def tasks(self):
        return (branches.DeepBranchTask(0, AlgorithmId.SHA512, b'a'),
            branches.DeepBranchTask(1, AlgorithmId.SHA3_512, b'b'))

    def test_native_session_reuses_owner_and_merges_canonical_observations_once(self):
        backend, tasks = branches.ThreadDeepBranchBackend(2), self.tasks()
        expected = branches.SerialDeepBranchBackend().execute(tasks)
        with branches._backend_evaluation(backend):
            session = branches._POOL_SESSION.get()
            self.assertIsNone(session.executor)
            self.assertEqual(backend.execute(tasks), expected)
            self.assertIsInstance(session.executor, branches._NativePoolExecutor)
            owner = session.executor._owner
            with count_primitives() as counters, capture_oracle_inputs() as captured:
                self.assertEqual(branches.execute_deep_tasks(backend, tasks),
                    tuple(result.value for result in expected))
                self.assertEqual(sum(row.calls for row in counters.counts), 2)
                self.assertEqual(sum(row.calls for row in counters.physical_counts), 2)
                self.assertEqual(len(captured), 2)
            self.assertIs(session.executor._owner, owner)
            self.assertFalse(owner.closed)
        self.assertTrue(owner.closed)
        self.assertTrue(session.closed)
        self.assertIsNone(session.executor)

    def test_nested_and_copied_contexts_do_not_share_or_resurrect_a_foreign_pool(self):
        backend, tasks = branches.ThreadDeepBranchBackend(2), self.tasks()
        with branches._backend_evaluation(backend):
            outer = branches._POOL_SESSION.get()
            first = backend.execute(tasks)
            copied = copy_context()
            with branches._backend_evaluation(backend):
                inner = branches._POOL_SESSION.get()
                self.assertIsNot(inner, outer)
                self.assertEqual(backend.execute(tasks), first)
            self.assertTrue(inner.closed)
            self.assertIs(branches._POOL_SESSION.get(), outer)
            results, failures = [], []
            def other_thread():
                try:
                    results.append(copied.run(backend.execute, tasks))
                except BaseException as error:
                    failures.append(error)
            thread = Thread(target=other_thread)
            thread.start()
            thread.join()
            self.assertFalse(failures)
            self.assertEqual(results, [first])
            self.assertTrue(outer.accepts(backend))
        self.assertTrue(outer.closed)
        self.assertEqual(copied.run(backend.execute, tasks), first)
        self.assertIsNone(outer.executor)

    def test_explicit_executor_replacement_runs_real_foreign_scheduler_and_closes_it(self):
        backend, tasks = branches.ThreadDeepBranchBackend(2), self.tasks()
        executors = []
        def constructor(*, max_workers):
            executor = ThreadPoolExecutor(max_workers=max_workers)
            executors.append(executor)
            return executor
        with patch.object(branches, 'ThreadPoolExecutor', constructor):
            with branches._backend_evaluation(backend):
                session = branches._POOL_SESSION.get()
                expected = branches.SerialDeepBranchBackend().execute(tasks)
                self.assertEqual(backend.execute(tasks), expected)
                with count_primitives() as counters, capture_oracle_inputs() as captured:
                    self.assertEqual(branches.execute_deep_tasks(backend, tasks),
                        tuple(result.value for result in expected))
                    self.assertEqual(sum(row.calls for row in counters.counts), 2)
                    # The foreign callback and its mandatory result check both run.
                    self.assertEqual(sum(row.calls for row in counters.physical_counts), 4)
                    self.assertEqual(len(captured), 2)
                self.assertIs(session.executor, executors[0])
                self.assertEqual(len(executors), 1)
            with self.assertRaises(RuntimeError):
                executors[0].submit(lambda: None)

    def test_substituted_scheduler_full_evaluation_ledgers_and_checkpoint_lifetimes(self):
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        backend = branches.ThreadDeepBranchBackend(2)
        def observed(selected):
            with count_primitives() as counters, capture_oracle_inputs() as capture:
                result = evaluate_deep_bytes(context, b'24', selected, retain_trace=False)
                return result, counters.counts, counters.physical_counts, tuple(capture)
        expected = observed(branches.SerialDeepBranchBackend())
        executors = []
        def constructor(*, max_workers):
            executor = ThreadPoolExecutor(max_workers=max_workers)
            executors.append(executor)
            return executor
        with patch.object(branches, 'ThreadPoolExecutor', constructor):
            actual = observed(backend)
            self.assertEqual(actual[:2], expected[:2])
            self.assertEqual(actual[3], expected[3])
            # Full evaluation checks the callback at the bridge and core boundaries.
            physical = tuple(replace(row, calls=3 * row.calls,
                input_bytes=3 * row.input_bytes, output_bytes=3 * row.output_bytes)
                if row.domain == DomainId.HISTORY_DEEP_BRANCH_FRAME else row
                for row in expected[2])
            self.assertEqual(actual[2], physical)
            self.assertEqual(len(executors), 1)
            with self.assertRaises(RuntimeError):
                executors[0].submit(lambda: None)
            with Hasher(context, backend=backend) as hasher:
                hasher.update(b'2')
                hasher.checkpoint()
                hasher.update(b'4')
                hasher.checkpoint()
                hasher.finalize()
            self.assertEqual(len(executors), 4)
            for executor in executors:
                with self.assertRaises(RuntimeError):
                    executor.submit(lambda: None)

    def test_substituted_scheduler_failure_closes_pool_and_restores_observation_scopes(self):
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        backend = branches.ThreadDeepBranchBackend(2)
        failure = OSError('real foreign scheduler sentinel')
        executors = []
        class FailingExecutor(ThreadPoolExecutor):
            def map(self, function, *iterables, **kwargs):
                def fail_before_primitive(payload):
                    raise failure
                return super().map(fail_before_primitive, *iterables, **kwargs)
        def constructor(*, max_workers):
            executor = FailingExecutor(max_workers=max_workers)
            executors.append(executor)
            return executor
        with patch.object(branches, 'ThreadPoolExecutor', constructor):
            with count_primitives() as counters, capture_oracle_inputs():
                with self.assertRaises(branches.DeepBranchExecutionError) as caught:
                    evaluate_deep_bytes(context, b'24', backend)
                self.assertIs(caught.exception.__cause__, failure)
                # Work before dispatch remains observed, and no fabricated worker
                # counts are added for tasks that failed before their primitive.
                self.assertTrue(counters.physical_counts)
            self.assertEqual(len(executors), 1)
            with self.assertRaises(RuntimeError):
                executors[0].submit(lambda: None)
        self.assertIsNone(active_counters())
        self.assertIsNone(active_capture())
        self.assertIsNone(branches._POOL_SESSION.get())


if __name__ == '__main__':
    unittest.main()
