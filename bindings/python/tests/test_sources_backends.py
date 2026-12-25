"""Binding ownership and callback contracts; requires the packaged native engine."""

import io
from pathlib import Path
import tempfile
import unittest

from sigma import Context, Hasher, Suite, hash_bytes, hash_file, hash_reader
from sigma.backends.branches import (DeepBranchBackend, DeepBranchExecutionError,
    DeepBranchResult, DeepBranchTask, SerialDeepBranchBackend, ThreadDeepBranchBackend,
    execute_deep_tasks)
from sigma.rounds.control import CancellationToken, EvaluationCancelled
from sigma.sources import (BytesSource, CanonicalSource, IncrementalSpoolSource, MmapFileSource,
    SourceClosedError, SourceLimitError, SpoolingStreamSource, StableFileSource)
from sigma.spec.ids import AlgorithmId


class SourceBindingTests(unittest.TestCase):
    def test_replaced_builtin_scheduler_cannot_supply_forged_components(self):
        from unittest.mock import patch
        import sigma.backends.branches as branches

        class ForgedPool:
            def __init__(self, **kwargs):
                pass

            def map(self, function, payloads):
                return iter(DeepBranchResult(index, b'x' * 64)
                    for index, _ in enumerate(payloads))

            def shutdown(self, **kwargs):
                pass

        tasks = (DeepBranchTask(0, AlgorithmId.SHA512, b'a'),)
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        with patch.object(branches, 'ThreadPoolExecutor', ForgedPool):
            backend = ThreadDeepBranchBackend(2)
            with self.assertRaisesRegex(DeepBranchExecutionError, 'incorrect component'):
                execute_deep_tasks(backend, tasks)
            with self.assertRaisesRegex(DeepBranchExecutionError, 'incorrect component'):
                hash_bytes(b'24', context, backend=backend)

    def test_source_change_diagnostic_preserves_original_text_and_missing_fallback(self):
        from sigma import _native
        from sigma.sources import SourceChangedError
        for diagnostic, expected in ((None, 'canonical source changed'),
                ('', 'canonical source changed'), ('custom', 'custom'),
                ('source changed: spool length changed', 'spool length changed')):
            with self.assertRaises(SourceChangedError) as caught:
                _native.check(_native.CHANGED, diagnostic=diagnostic)
            self.assertEqual(str(caught.exception), expected)

    def test_preparation_preserves_paused_immutable_source_replays(self):
        from sigma.binding import prepare_input
        from sigma.rounds.trajectory import _base_setup
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        expected = prepare_input(context, BytesSource(b'abcdef'))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'abcdef')
            for factory in (lambda: BytesSource(b'abcdef'), lambda: StableFileSource(path),
                    lambda: MmapFileSource(path)):
                with factory() as source:
                    first, second = source.iter_chunks(2), source.iter_chunks(3)
                    self.assertEqual(next(first), b'ab')
                    self.assertEqual(next(second), b'abc')
                    self.assertEqual(prepare_input(context, source), expected)
                    self.assertEqual(_base_setup(context, source, None)[0], expected)
                    self.assertEqual(b''.join(first), b'cdef')
                    self.assertEqual(b''.join(second), b'def')

    def test_python_spools_preserve_shared_cursor_replay_and_snapshot_semantics(self):
        from sigma import evaluate
        from sigma.binding import prepare_input
        from sigma.rounds.trajectory import _base_setup
        from sigma.sources import SourceChangedError
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        expected = prepare_input(context, BytesSource(b'abcdef'))
        for memory in (1, 64):
            def incremental():
                source = IncrementalSpoolSource(max_memory_bytes=memory)
                source.update(b'abcdef')
                return source.finalize()
            for factory in (lambda: SpoolingStreamSource(io.BytesIO(b'abcdef'),
                    max_memory_bytes=memory), incremental):
                with factory() as source:
                    first = source.iter_chunks(2)
                    self.assertEqual([next(first) for _ in range(3)], [b'ab', b'cd', b'ef'])
                    second = source.iter_chunks(2)
                    self.assertEqual(next(second), b'ab')
                    self.assertEqual(next(first), b'cd')
                    self.assertEqual(next(first), b'ef')
                    with self.assertRaises(SourceChangedError) as caught:
                        next(first)
                    self.assertEqual(str(caught.exception), 'incremental spool length changed'
                        if isinstance(source, IncrementalSpoolSource) else 'spool length changed')
                for operation in (lambda source: prepare_input(context, source),
                        lambda source: _base_setup(context, source, None)[0],
                        lambda source: evaluate(source, context).prepared):
                    with factory() as source:
                        replay = source.iter_chunks(2)
                        self.assertEqual(next(replay), b'ab')
                        self.assertEqual(operation(source), expected)
                        with self.assertRaises(SourceChangedError):
                            next(replay)
                with incremental() as source:
                    replay = source.iter_chunks(2)
                    self.assertEqual(next(replay), b'ab')
                    with source.snapshot() as snapshot:
                        self.assertEqual(b''.join(snapshot.iter_chunks(3)), b'abcdef')
                    with self.assertRaises(SourceChangedError):
                        next(replay)

    def test_incremental_snapshot_uses_the_default_temporary_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'source-only'
            path.mkdir()
            with IncrementalSpoolSource(max_memory_bytes=1, temp_dir=path) as source:
                source.update(b'abcdef')
                source.finalize()
                path.rmdir()
                with source.snapshot() as snapshot:
                    self.assertEqual(b''.join(snapshot.iter_chunks(2)), b'abcdef')

    def test_closed_paused_mapping_and_spool_iterators_keep_original_errors(self):
        def incremental(memory):
            source = IncrementalSpoolSource(max_memory_bytes=memory)
            source.update(b'abcdef')
            return source.finalize()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'abcdef')
            factories = [(lambda: MmapFileSource(path), 'mmap closed or invalid', True)]
            for memory, message in ((1, 'read of closed file'), (64, 'I/O operation on closed file.')):
                factories += [(lambda m=memory: SpoolingStreamSource(io.BytesIO(b'abcdef'),
                    max_memory_bytes=m), message, False),
                    (lambda m=memory: incremental(m), message, False)]
            for factory, message, mapped in factories:
                source = factory()
                replay = source.iter_chunks(2)
                source.close()
                with self.assertRaises(SourceClosedError):
                    next(replay)
                for chunks in (1, 3):
                    with factory() as source:
                        replay = source.iter_chunks(2)
                        for _ in range(chunks):
                            next(replay)
                        source.close()
                        if mapped and chunks == 3:
                            with self.assertRaises(StopIteration):
                                next(replay)
                        else:
                            with self.assertRaises(ValueError) as caught:
                                next(replay)
                            self.assertEqual(str(caught.exception), message)

    def test_chunks_are_lazy_and_spool_policies_are_distinct(self):
        source = BytesSource(b'abcdef')
        self.assertEqual(list(source.iter_chunks(2)), [b'ab', b'cd', b'ef'])
        iterator = source.iter_chunks(0)
        with self.assertRaises(ValueError):
            next(iterator)
        with SpoolingStreamSource(io.BytesIO(b'abc'), max_memory_bytes=9,
                max_spool_bytes=3, read_size=2) as captured:
            self.assertEqual(captured.byte_length, 3)
            self.assertEqual(b''.join(captured.iter_chunks(2)), b'abc')
        with self.assertRaises(ValueError):
            IncrementalSpoolSource(max_memory_bytes=9, max_spool_bytes=3)
        with SpoolingStreamSource(io.BytesIO(), max_spool_bytes=0) as empty:
            self.assertEqual(list(empty.iter_chunks(1)), [])
        with self.assertRaises(SourceLimitError):
            SpoolingStreamSource(io.BytesIO(b'x'), max_spool_bytes=0)

    def test_snapshot_is_independent_and_mapping_owns_immutable_bytes(self):
        with IncrementalSpoolSource(max_memory_bytes=2, max_spool_bytes=16) as source:
            source.update(b'abc')
            snapshot = source.snapshot()
            source.update(b'def')
            self.assertEqual(source.current_length, 6)
            self.assertTrue(source.rolled_to_disk)
        with snapshot:
            self.assertEqual(b''.join(snapshot.iter_chunks(2)), b'abc')
        with self.assertRaises(SourceClosedError):
            _ = snapshot.byte_length
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'old')
            with MmapFileSource(path) as mapped:
                path.write_bytes(b'new')
                self.assertEqual(b''.join(mapped.iter_chunks(1)), b'old')

    def test_stable_close_keeps_an_already_started_replay_alive(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'abcdef')
            source = StableFileSource(path)
            replay = source.iter_chunks(2)
            self.assertEqual(next(replay), b'ab')
            source.close()
            with self.assertRaises(SourceClosedError):
                _ = source.byte_length
            with self.assertRaises(SourceClosedError):
                next(source.iter_chunks(2))
            self.assertEqual(list(replay), [b'cd', b'ef'])
            self.assertTrue(source._owner.closed)

    def test_stable_close_from_backend_defers_free_until_evaluation_returns(self):
        from sigma import _native
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'24')
            source = StableFileSource(path)

            class Closing(DeepBranchBackend):
                name = 'closing'
                def execute(self, tasks):
                    source.close()
                    return SerialDeepBranchBackend().execute(tasks)

            with source._evaluate_result(context, backend=Closing()) as result:
                self.assertEqual(_native.result_info(result)[3], 2)
            self.assertTrue(source._owner.closed)

    def test_reader_callback_preserves_the_original_exception(self):
        failure = OSError('borrowed reader sentinel')

        class Reader:
            def read(self, size):
                raise failure

        with self.assertRaises(OSError) as caught:
            SpoolingStreamSource(Reader())
        self.assertIs(caught.exception, failure)

    def test_custom_source_cancellation_precedes_length_and_replay_errors_keep_identity(self):
        context = Context.for_suite(Suite.WIDE, salt=b'', challenge=b'', application_context=b'')
        token = CancellationToken()
        token.cancel()
        failure = OSError('custom replay sentinel')

        class Unread(CanonicalSource):
            @property
            def byte_length(self):
                raise AssertionError('cancelled source length was queried')
            def iter_chunks(self, chunk_size):
                raise AssertionError('cancelled source was read')

        class Failed(CanonicalSource):
            @property
            def byte_length(self):
                return 1
            def iter_chunks(self, chunk_size):
                raise failure
                yield b''

        with self.assertRaises(EvaluationCancelled):
            Unread()._evaluate_result(context, cancellation=token)
        with self.assertRaises(OSError) as caught:
            Failed()._evaluate_result(context)
        self.assertIs(caught.exception, failure)

    def test_file_open_precedes_later_evaluation_argument_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.bin'
            for snapshot in (False, True):
                for use_mmap in (False, True):
                    with self.assertRaises(OSError):
                        hash_file(path, None, snapshot=snapshot, use_mmap=use_mmap)
        context = Context.for_suite(Suite.WIDE, salt=b'', challenge=b'', application_context=b'')
        from sigma.sources.io import evaluate_file
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'missing.bin'
            with self.assertRaises(OSError):
                evaluate_file(context, path, retain_trace=1)
            with self.assertRaises(OSError):
                evaluate_file(context, path, backend=object())

    def test_file_reader_and_incremental_match_the_same_native_prefix(self):
        context = Context.for_suite(Suite.WIDE, salt=b'', challenge=b'', application_context=b'')
        expected = hash_bytes(b'abc', context)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.bin'
            path.write_bytes(b'abc')
            for snapshot in (False, True):
                for use_mmap in (False, True):
                    self.assertEqual(hash_file(path, context, snapshot=snapshot,
                        use_mmap=use_mmap), expected)
        self.assertEqual(hash_reader(io.BytesIO(b'abc'), context, read_size=1), expected)
        with Hasher(context, max_memory_bytes=2, max_spool_bytes=16) as hasher:
            hasher.update(b'abc')
            self.assertEqual(hasher.offset, 3)
            self.assertTrue(hasher.rolled_to_disk)
            checkpoint = hasher.checkpoint()
            self.assertEqual((checkpoint.offset, checkpoint.provisional), (3, True))
            self.assertEqual(checkpoint.digest, expected)
            hasher.update(b'd')
            self.assertEqual(hasher.finalize(), hash_bytes(b'abcd', context))
            with self.assertRaises(RuntimeError):
                hasher.update(b'e')

    def test_checkpoint_cancel_preserves_prefix_and_finalize_cancel_consumes(self):
        context = Context.for_suite(Suite.WIDE, salt=b'', challenge=b'', application_context=b'')
        token = CancellationToken()
        token.cancel()
        with Hasher(context) as hasher:
            hasher.update(b'abc')
            with self.assertRaises(EvaluationCancelled):
                hasher.checkpoint(cancellation=token)
            self.assertEqual(hasher.offset, 3)
            with self.assertRaises(EvaluationCancelled):
                hasher.finalize(cancellation=token)
            with self.assertRaises(RuntimeError):
                _ = hasher.offset

    def test_wide_backend_rejection_is_deferred_to_evaluation(self):
        context = Context.for_suite(Suite.WIDE, salt=b'', challenge=b'', application_context=b'')
        with Hasher(context, backend=SerialDeepBranchBackend()) as hasher:
            hasher.update(b'x')
            with self.assertRaises(ValueError):
                hasher.checkpoint()
            self.assertEqual(hasher.offset, 1)
            with self.assertRaises(ValueError):
                hasher.finalize()
            with self.assertRaises(RuntimeError):
                _ = hasher.offset


class BackendBindingTests(unittest.TestCase):
    def test_raw_execution_retains_arbitrary_positions_and_canonical_rejects(self):
        tasks = (DeepBranchTask(7, AlgorithmId.SHA512, b'a'),
            DeepBranchTask(7, AlgorithmId.SHA3_512, b'b'),
            DeepBranchTask(3, AlgorithmId.SHA512, b'c'))
        serial, parallel = SerialDeepBranchBackend(), ThreadDeepBranchBackend(2)
        self.assertEqual(serial.execute(()), ())
        self.assertEqual(parallel.execute(()), ())
        self.assertEqual(parallel.execute(tasks), serial.execute(tasks))
        self.assertEqual(tuple(result.position for result in parallel.execute(tasks)), (7, 7, 3))
        with self.assertRaises(ValueError):
            execute_deep_tasks(parallel, tasks)

    def test_external_results_are_checked_and_original_cause_is_retained(self):
        tasks = (DeepBranchTask(0, AlgorithmId.SHA512, b'a'),
            DeepBranchTask(1, AlgorithmId.SHA3_512, b'b'))
        expected = SerialDeepBranchBackend().execute(tasks)

        class Reversed(DeepBranchBackend):
            name = 'serial'
            def execute(self, tasks):
                return expected[::-1]

        class Wrong(DeepBranchBackend):
            name = 'thread'
            def execute(self, tasks):
                return tuple(DeepBranchResult(task.position, b'x' * 64) for task in tasks)

        failure = OSError('external backend sentinel')

        class Failed(DeepBranchBackend):
            name = 'external'
            def execute(self, tasks):
                raise failure

        self.assertEqual(execute_deep_tasks(Reversed(), tasks), tuple(item.value for item in expected))
        with self.assertRaises(DeepBranchExecutionError):
            execute_deep_tasks(Wrong(), tasks)
        with self.assertRaises(DeepBranchExecutionError) as caught:
            execute_deep_tasks(Failed(), tasks)
        self.assertIs(caught.exception.__cause__, failure)


if __name__ == '__main__':
    unittest.main()
