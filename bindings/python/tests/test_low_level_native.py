"""Functional native helpers checked against the sealed original corpus."""
import gzip
import hashlib
import json
from pathlib import Path
import unittest

import sigma
from sigma.backends.branches import SERIAL_DEEP_BRANCH_BACKEND
from sigma.binding import prepare_input, sample_uniform
from sigma.binding.prepare import _write_message_transcript
from sigma.rounds.trajectory import (_base_setup, _initial_state, _history_deep_tasks,
    _history_deep_transition, _history_wide_transition, _header_window)
from sigma.sources import BytesSource, CanonicalSource
from sigma.spec.ids import DomainId, Suite
from sigma.spec.transcript import TranscriptWriter

FIXTURES = Path(__file__).resolve().parents[3] / 'conformance/fixtures'


class SequenceReader:
    def __init__(self, data):
        self.data, self.offset = data, 0

    def read(self, length):
        value = self.data[self.offset:self.offset + length]
        self.offset += length
        return value


class NativeLowLevel(unittest.TestCase):
    def test_functional_trajectory_entry_points_match_complete_original_kats(self):
        manifest = json.loads((FIXTURES / 'manifest.json').read_text())
        rows = [json.loads(line) for line in (FIXTURES / 'cases.jsonl').read_text().splitlines()]
        for case in (row for row in rows if row['case_class'] == 'original-kat'):
            path = case['expected_file']
            raw = (FIXTURES / path).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), manifest['files'][path]['sha256'])
            expected = json.loads(gzip.decompress(raw))
            wire = lambda value: bytes.fromhex(value['hex'])
            context = sigma.Context.from_bytes(bytes.fromhex(case['input']['context_hex']))
            message = bytes.fromhex(case['input']['message']['hex'])
            source = BytesSource(message)
            with self.subTest(suite=context.suite_id):
                prepared, parameters, layout, state, history = _base_setup(context, source, None)
                self.assertEqual(prepared.binding.to_bytes(), wire(expected['binding']))
                self.assertEqual(prepared.source_sha256, hashlib.sha256(message).digest())
                self.assertEqual(parameters.to_bytes(), wire(expected['parameters']))
                self.assertEqual(layout.to_bytes(), wire(expected['init_layout']))
                self.assertEqual(state, wire(expected['states'][0]))
                self.assertEqual(history.to_bytes(), wire(expected['histories'][0]))
                self.assertEqual(_initial_state(context, prepared, layout, source), state)
                if context.suite_id is Suite.WIDE:
                    next_layout, next_state, next_history = _history_wide_transition(context, prepared, 0, state, history)
                else:
                    from sigma.binding import RoundBinding
                    from sigma.layout.history import HistoryLayoutPlan
                    plan = HistoryLayoutPlan.from_bytes(wire(expected['round_layouts'][0]))
                    tasks = _history_deep_tasks(context, RoundBinding(prepared.binding, history), 0, state, plan)
                    self.assertEqual(tuple(task.frame for task in tasks), tuple(wire(frame) for frame in expected['branch_frames'][0]))
                    next_layout, branches, next_state, next_history = _history_deep_transition(context, prepared, 0, state, history, SERIAL_DEEP_BRANCH_BACKEND)
                    self.assertEqual(branches, tuple(wire(value) for value in expected['branch_outputs'][0]))
                self.assertEqual(next_layout.to_bytes(), wire(expected['round_layouts'][0]))
                self.assertEqual(next_state, wire(expected['states'][1]))
                self.assertEqual(next_history.to_bytes(), wire(expected['histories'][1]))
                states = tuple(wire(value) for value in expected['states'])
                header, window = _header_window(prepared, parameters, states)
                self.assertEqual(header.to_bytes(), wire(expected['header']))
                self.assertEqual(window.to_bytes(), wire(expected['window']))
                self.assertEqual(sigma.hash_bytes(message, context).to_bytes(), wire(expected['digest']))
            source.close()

    def test_sampling_preserves_cursor_arbitrary_width_and_rejects_bad_reader_blocks(self):
        reader = SequenceReader(bytes((255, 4, 5)))
        minimum = 1 << 100
        self.assertEqual(sample_uniform(reader, minimum, minimum + 2), minimum + 1)
        self.assertEqual(reader.offset, 2)
        self.assertEqual(sample_uniform(reader, 20, 22), 22)
        self.assertEqual(reader.offset, 3)
        reader = SequenceReader(b'\xff' * 9)
        self.assertEqual(sample_uniform(reader, 0, (1 << 72) - 1), (1 << 72) - 1)
        self.assertEqual(reader.offset, 9)
        class BadReader:
            def read(self, length): return b'xx'
        with self.assertRaisesRegex(ValueError, 'unexpected number of bytes'):
            sample_uniform(BadReader(), 0, 3)

    def test_message_writer_does_not_read_unneeded_length_and_retains_partial_failure(self):
        class Source(CanonicalSource):
            @property
            def byte_length(self): raise AssertionError('unneeded metadata read')
            def iter_chunks(self, chunk_size):
                yield b'abc'
                yield b'de'
        class Sink:
            def __init__(self): self.parts = []
            def update(self, data): self.parts.append(data)
        sink = Sink()
        writer = TranscriptWriter(sink, DomainId.ANCHOR_BRANCH)
        identity = _write_message_transcript(Source(), writer, tag=9, expected=5, chunk_size=3)
        writer.finish()
        self.assertEqual(identity, hashlib.sha256(b'abcde').digest())
        self.assertEqual(b''.join(sink.parts), b'SIGMA3TR\0\3' + int(DomainId.ANCHOR_BRANCH).to_bytes(2, 'big')
            + b'\0\11\0\0\0\0\0\0\0\5abcde')
        with self.assertRaisesRegex(RuntimeError, 'finalized'):
            writer.write_field(False, 'invalid', ())
        with self.assertRaisesRegex(RuntimeError, 'already finalized'):
            writer.finish()
        writer = TranscriptWriter(Sink(), DomainId.ANCHOR_BRANCH)
        writer.write_bytes(1, b'')
        with self.assertRaisesRegex(ValueError, 'tags'):
            writer.write_field(1, 'invalid', ())
        marker = OSError(5, 'sink stopped')
        class FailingSink:
            def update(self, data): raise marker
        with self.assertRaises(OSError) as caught:
            _write_message_transcript(Source(), writer, tag=2, expected=5, chunk_size=3, observer=FailingSink())
        self.assertIs(caught.exception, marker)
        with self.assertRaisesRegex(RuntimeError, 'invalid'):
            writer.finish()

    def test_preparation_streams_sink_only_in_second_pass(self):
        class Source(CanonicalSource):
            passes = 0
            @property
            def byte_length(self): return 3
            def iter_chunks(self, chunk_size):
                self.passes += 1
                yield b'abc'
        class Sink:
            def __init__(self): self.data = []
            def update(self, data): self.data.append(data)
        source, sink = Source(), Sink()
        context = sigma.Context.for_suite(Suite.DEEP, salt=b'', challenge=b'', application_context=b'')
        result = prepare_input(context, source, second_pass_sink=sink)
        self.assertEqual(source.passes, 2)
        self.assertEqual(sink.data, [b'abc'])
        self.assertEqual(result.source_sha256, hashlib.sha256(b'abc').digest())

    def test_message_replay_defers_chunk_validation_until_after_the_header(self):
        class Sink:
            def __init__(self, events): self.events = events
            def update(self, data): self.events.append(('sink', len(data)))
        class Empty(CanonicalSource):
            def __init__(self, events): self.events = events
            @property
            def byte_length(self): raise AssertionError('unneeded metadata read')
            def iter_chunks(self, chunk_size):
                self.events.append(('source', chunk_size))
                return iter(())
        # A custom source owns this argument contract, as in the original helper.
        for size in (0, -1, 'custom', True):
            events = []
            writer = TranscriptWriter(Sink(events), DomainId.ANCHOR_BRANCH)
            identity = _write_message_transcript(Empty(events), writer,
                tag=9, expected=0, chunk_size=size)
            writer.finish()
            self.assertEqual(identity, hashlib.sha256(b'').digest())
            self.assertEqual(events, [('sink', 10), ('sink', 2), ('sink', 10), ('source', size)])
        events = []
        writer = TranscriptWriter(Sink(events), DomainId.ANCHOR_BRANCH)
        with self.assertRaisesRegex(ValueError, 'chunk_size'):
            _write_message_transcript(BytesSource(b''), writer,
                tag=9, expected=0, chunk_size=0)
        self.assertEqual(events, [('sink', 10), ('sink', 2), ('sink', 10)])
        with self.assertRaisesRegex(RuntimeError, 'invalid'):
            writer.finish()


if __name__ == '__main__':
    unittest.main()
