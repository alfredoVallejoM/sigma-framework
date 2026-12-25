"""Installed saved-trace audits, including copies with no native result owner."""

from dataclasses import fields, replace
import unittest

from sigma.rounds.evaluate import evaluate
from sigma.rounds.trajectory import _validate_common
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.ids import Suite
from sigma.binding import TrajectoryWindow
from sigma import _values
from sigma.instrumentation import count_primitives, capture_oracle_inputs


def copy_trace(value, **changes):
    copied = object.__new__(type(value))
    for field in fields(value):
        object.__setattr__(copied, field.name, changes.get(field.name, getattr(value, field.name)))
    return copied


class TraceSnapshots(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.traces = tuple(evaluate(Context.for_suite(suite, salt=b"installed external trace"),
            BytesSource(b"saved trace without retained message")) for suite in Suite)

    def test_valid_public_field_copy_can_be_audited_but_factories_remain_closed(self):
        for trace in self.traces:
            with self.subTest(suite=trace.context.suite_id):
                copied = copy_trace(trace)
                self.assertEqual(set(copied.__dict__), {field.name for field in fields(trace)})
                copied._validate()
                with self.assertRaises(TypeError):
                    type(trace)()
                with self.assertRaises(TypeError):
                    replace(trace)

    def test_common_metadata_audit_does_not_repeat_transition_audit(self):
        for trace in self.traces:
            self.assertGreaterEqual(trace.parameters.target_round, 2)
            state = trace.states[1]
            changed = bytes([state[0] ^ 1]) + state[1:]
            copied = copy_trace(trace, states=(trace.states[0], changed, *trace.states[2:]))
            _validate_common(copied)
            with self.assertRaisesRegex(ValueError, "state transition does not match"):
                copied._validate()

    def test_saved_metadata_failures_keep_their_distinct_causes_and_type_errors(self):
        for trace in self.traces:
            for name, value, reason in (
                ("states", trace.states[:-1], "trace does not cover"),
                ("histories", trace.histories[:-1], "one causal history required"),
                ("round_layouts", trace.round_layouts[:-1], "one history layout required"),
            ):
                with self.subTest(suite=trace.context.suite_id, field=name):
                    with self.assertRaisesRegex(ValueError, reason):
                        copy_trace(trace, **{name: value})._validate()
            with self.assertRaisesRegex(TypeError, "context must be Context"):
                copy_trace(trace, context=object())._validate()
            with self.assertRaisesRegex(TypeError, "prepared must be PreparedBinding"):
                copy_trace(trace, prepared=object())._validate()

    def test_audit_uses_visible_fields_even_when_their_old_wire_was_cached(self):
        for trace in self.traces:
            context = Context.from_bytes(trace.context.to_bytes())
            old_wire = context.to_bytes()
            object.__setattr__(context, "salt", b"mutated-cached-context")
            self.assertEqual(context.to_bytes(), old_wire)
            with self.assertRaises(ValueError):
                copy_trace(trace, context=context)._validate()

            window = TrajectoryWindow.from_bytes(trace.window.to_bytes())
            state = window.states[0]
            changed = bytes([state[0] ^ 1]) + state[1:]
            object.__setattr__(window, "states", (changed, *window.states[1:]))
            with self.assertRaisesRegex(ValueError, "window does not match"):
                copy_trace(trace, window=window)._validate()

    def test_fresh_metadata_encoding_ignores_cache_without_primitive_work(self):
        trace = self.traces[0]
        metadata = (trace.context, trace.prepared.binding, trace.parameters,
            trace.init_layout, trace.header, trace.window, *trace.histories, *trace.round_layouts)
        with count_primitives() as counters, capture_oracle_inputs() as captured:
            for value in metadata:
                self.assertEqual(_values.fresh_encode(value), value.to_bytes())
        self.assertEqual(counters.counts, ())
        self.assertEqual(counters.physical_counts, ())
        self.assertEqual(captured, [])


if __name__ == "__main__":
    unittest.main()
