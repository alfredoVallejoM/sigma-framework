"""Frame binding lifecycle and observation contracts against the packaged engine."""

import unittest
from unittest.mock import patch

from sigma import Context, Suite, evaluate
from sigma.binding import RoundBinding, prepare_input
from sigma.layout import derive_layout
from sigma.rounds.framing import (DeepBranchFrame, InitFrame, RoundFrame, VectorRoundFrame)
from sigma.sources import BytesSource, CanonicalSource
from sigma.spec.ids import LayoutKind
from sigma.instrumentation import count_primitives


class CountingSource(CanonicalSource):
    def __init__(self, value):
        self.value, self.reads = value, 0

    @property
    def byte_length(self):
        return len(self.value)

    def iter_chunks(self, chunk_size):
        self.reads += 1
        size = min(2, chunk_size)
        for offset in range(0, len(self.value), size):
            yield self.value[offset:offset + size]


class Sink:
    def __init__(self):
        self.chunks = []

    def update(self, value):
        self.chunks.append(value)


class FrameBindingTests(unittest.TestCase):
    def init_frame(self):
        context = Context.for_suite(Suite.WIDE, salt=b'', challenge=b'', application_context=b'')
        source = CountingSource(b'frame-message')
        prepared = prepare_input(context, source)
        layout = derive_layout(context, prepared.binding, kind=LayoutKind.INIT,
            round_index=0, base_length=source.byte_length)
        source.reads = 0
        return InitFrame(context, prepared, layout, source), source

    def test_init_queries_do_not_read_and_each_write_consumes_one_replay(self):
        frame, source = self.init_frame()
        self.assertEqual(source.reads, 0)
        with count_primitives() as counters:
            length = frame.encoded_length
            self.assertEqual(frame.encoded_length, length)
            self.assertEqual(source.reads, 0)
            expected = frame.to_bytes()
            self.assertEqual(source.reads, 1)
            sink = Sink()
            frame.write_to(sink)
            self.assertEqual(source.reads, 2)
        self.assertEqual(counters.counts, ())
        self.assertEqual(b''.join(sink.chunks), expected)
        self.assertEqual(len(expected), length)
        with patch('sigma.rounds.framing.MAX_MATERIALIZED_FRAME', length - 1):
            with self.assertRaisesRegex(ValueError, 'too large to materialize'):
                frame.to_bytes()
            self.assertEqual(source.reads, 2)
            frame.write_to(Sink())
        self.assertEqual(source.reads, 3)

    def test_init_identity_mismatch_and_sink_exception_keep_the_original_contract(self):
        frame, source = self.init_frame()
        failure = OSError('frame sink sentinel')

        class Failed:
            def update(self, value):
                raise failure

        with self.assertRaises(OSError) as caught:
            frame.write_to(Failed())
        self.assertIs(caught.exception, failure)
        self.assertEqual(source.reads, 0)
        expected = frame.to_bytes()
        self.assertEqual(len(expected), frame.encoded_length)
        source.value = b'Frame-message'
        with self.assertRaisesRegex(ValueError, 'content does not match prepared binding'):
            frame.to_bytes()

    def test_branch_uses_validated_state_metadata_without_repeating_constructor_hashes(self):
        for suite, frame_type in ((Suite.DEEP, RoundFrame), (Suite.DEEP_VECTOR, VectorRoundFrame)):
            context = Context.for_suite(suite, salt=b'', challenge=b'', application_context=b'')
            evaluation = evaluate(b'24', context)
            binding = RoundBinding(evaluation.prepared.binding, evaluation.histories[0])
            frame = frame_type(context, binding, evaluation.round_layouts[0], 0, evaluation.states[0])
            with count_primitives() as counters:
                branch = DeepBranchFrame(context, 0, 0, context.joint_algorithms[0], frame)
                first = branch.to_bytes()
                self.assertEqual(branch.to_bytes(), first)
                self.assertTrue(frame.to_bytes())
            self.assertEqual(counters.counts, ())
            self.assertTrue(first)


if __name__ == '__main__':
    unittest.main()
