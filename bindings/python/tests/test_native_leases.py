"""Real ctypes calls retain exclusive owners and safe immutable sharing."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
import unittest

from sigma import Context, Suite, _native as n
from sigma.spec.ids import DomainId
from sigma.spec.transcript import TranscriptWriter


class NativeLeaseTests(unittest.TestCase):
    def blocked_writer(self, *, deferred):
        entered, release = Event(), Event()
        failures = []

        class Sink:
            block = False
            def update(self, data):
                if self.block:
                    entered.set()
                    if not release.wait(10):
                        raise AssertionError('test did not release the sink')

        sink = Sink()
        writer = TranscriptWriter(sink, DomainId.ANCHOR_BRANCH)
        sink.block = True

        def write():
            try:
                writer.write_bytes(1, b'payload')
            except BaseException as error:
                failures.append(error)

        thread = Thread(target=write)
        thread.start()
        try:
            self.assertTrue(entered.wait(10), 'native sink did not start')
            with self.assertRaisesRegex(RuntimeError, 'in use'):
                writer.finish()
            with self.assertRaisesRegex(RuntimeError, 'in use'):
                writer._owner.close()
            if deferred:
                writer._owner.close_deferred()
                self.assertTrue(writer._owner.closed)
        finally:
            release.set()
            thread.join(10)
        self.assertFalse(thread.is_alive(), 'native writer did not finish')
        self.assertEqual(failures, [])
        if deferred:
            self.assertIsNone(writer._owner._lease.pending_address)
            with self.assertRaisesRegex(RuntimeError, 'closed'):
                writer.finish()
        else:
            writer.finish()
            writer._owner.close()

    def test_concurrent_use_and_close_of_a_mutable_native_owner_are_rejected(self):
        self.blocked_writer(deferred=False)

    def test_deferred_close_retains_callback_storage_until_the_native_call_returns(self):
        self.blocked_writer(deferred=True)

    def test_one_immutable_context_supports_concurrent_native_copy_queries(self):
        context = Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        with n.native_context(context) as owner:
            with ThreadPoolExecutor(max_workers=4) as executor:
                results = list(executor.map(lambda _: n.copy_bytes('context_copy', owner), range(32)))
            self.assertEqual(results, [context.to_bytes()] * 32)


if __name__ == '__main__':
    unittest.main()
