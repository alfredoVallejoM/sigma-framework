"""Installed native value contracts; run this file with the isolated wheel Python."""
import dataclasses
import gzip
import hashlib
import json
from pathlib import Path
import unittest
from unittest import mock

import sigma
from sigma import _native
from sigma.binding.history import HistoryCommitment, RoundBinding, history_seed, history_step
from sigma.binding.types import (Anchor, CardinalityDescriptor, JointSignature, LengthSignature,
    PersistentBinding, PublicTrajectoryHeader, TrajectoryParameters, TrajectoryWindow)
from sigma.layout.history import HistoryLayoutPlan, derive_history_layout
from sigma.layout.types import LayoutPlan
from sigma.outputs.digest import Digest, ExplicitAuditEvidence
from sigma.instrumentation import capture_oracle_inputs, count_primitives
from sigma.spec.context import Context
from sigma.spec.ids import DomainId, Suite

FIXTURES = Path(__file__).resolve().parents[3] / "conformance" / "fixtures"


def reference(suite):
    path = f"expected/kat/{int(suite):04x}.json.gz"
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    files = manifest["files"]
    data = (FIXTURES / path).read_bytes()
    assert hashlib.sha256(data).hexdigest() == files[path]["sha256"]
    return json.loads(gzip.decompress(data))


def raw(value):
    return bytes.fromhex(value["hex"])


class ValueContracts(unittest.TestCase):
    def test_native_loader_and_frozen_value_records(self):
        self.assertTrue(hasattr(sigma, "_native"))
        self.assertEqual(_native.fn("sigma_py_v1_abi")(), 1 << 16)
        for suite in Suite:
            expected = reference(suite)
            values = [(Context, expected["context"]), (Anchor, expected["anchor"]),
                (CardinalityDescriptor, expected["cardinality"]), (JointSignature, expected["joint"]),
                (LengthSignature, expected["length_signature"]), (PersistentBinding, expected["binding"]),
                (TrajectoryParameters, expected["parameters"]), (PublicTrajectoryHeader, expected["header"]),
                (TrajectoryWindow, expected["window"]), (LayoutPlan, expected["init_layout"]),
                (HistoryCommitment, expected["histories"][0]), (RoundBinding, expected["round_bindings"][0]),
                (HistoryLayoutPlan, expected["round_layouts"][0]), (Digest, expected["digest"])]
            for cls, record in values:
                wire = raw(record)
                with self.subTest(suite=suite, value=cls.__name__):
                    value = cls.from_bytes(wire)
                    self.assertEqual(value.to_bytes(), wire)
                    self.assertEqual(cls.from_bytes(wire), value)
                    self.assertEqual(hash(cls.from_bytes(wire)), hash(value))

    def test_projection_and_repeated_copies_do_not_repeat_constructors(self):
        with mock.patch.object(_native, "private_call", wraps=_native.private_call) as calls:
            context = Context.for_suite(Suite.DEEP, salt=b"cache\0", challenge=b"", application_context=b"")
            wire = context.to_bytes()
            self.assertEqual(context.to_bytes(), wire)
            self.assertEqual(sum(call.args[0] == 101 for call in calls.call_args_list), 1)
            calls.reset_mock()
            parsed = Context.from_bytes(wire)
            self.assertEqual(parsed, context)
            self.assertFalse(any(call.args[0] == 101 for call in calls.call_args_list))
            calls.reset_mock()
            self.assertEqual(parsed.to_bytes(), wire)
            self.assertEqual(parsed.to_bytes(), wire)
            self.assertEqual(calls.call_count, 0)
            changed = dataclasses.replace(parsed, salt=b"other")
            self.assertNotEqual(changed, parsed)
            self.assertNotEqual(changed.to_bytes(), wire)
            self.assertEqual(sum(call.args[0] == 101 for call in calls.call_args_list), 1)
            with self.assertRaises(dataclasses.FrozenInstanceError):
                parsed.salt = b"mutation"

    def test_python_types_and_generic_value_limits_remain_separate(self):
        for constructor in (lambda: CardinalityDescriptor(True), lambda: TrajectoryParameters(True, 2),
                lambda: TrajectoryParameters(2, False)):
            with self.assertRaises(TypeError):
                constructor()
        with self.assertRaises(ValueError):
            TrajectoryParameters(1_000_001, 2)
        parameters = TrajectoryParameters(1_000_000, 64)
        window = TrajectoryWindow(parameters, (b"x" * 4096,) * 64)
        self.assertEqual(TrajectoryWindow.from_bytes(window.to_bytes()), window)
        with self.assertRaises(ValueError):
            TrajectoryWindow(parameters, (b"x" * 4097,) * 64)
        with self.assertRaises(TypeError):
            Context.from_bytes(bytearray(b"not immutable"))

    def test_history_and_layout_derivations_match_frozen_records(self):
        for suite in Suite:
            expected = reference(suite)
            context = Context.from_bytes(raw(expected["context"]))
            binding = PersistentBinding.from_bytes(raw(expected["binding"]))
            history = history_seed(context, binding)
            self.assertEqual(history.to_bytes(), raw(expected["histories"][0]))
            successor = history_step(context, binding, history, 0, raw(expected["states"][0]))
            self.assertEqual(successor.to_bytes(), raw(expected["histories"][1]))
            plan = derive_history_layout(context, RoundBinding(binding, history), round_index=0,
                base_length=len(raw(expected["states"][0])))
            self.assertEqual(plan.to_bytes(), raw(expected["round_layouts"][0]))

    def test_derivation_and_evidence_count_canonical_validation_once(self):
        def calls(counts, domain):
            return sum(value.calls for value in counts if value.domain == domain)

        for suite in Suite:
            expected = reference(suite)
            context = Context.from_bytes(raw(expected["context"]))
            binding = PersistentBinding.from_bytes(raw(expected["binding"]))
            digest = Digest.from_bytes(raw(expected["digest"]))
            history = HistoryCommitment.from_bytes(raw(expected["histories"][0]))
            round_binding = RoundBinding(binding, history)
            with count_primitives() as counters, capture_oracle_inputs() as captured:
                derive_history_layout(context, round_binding, round_index=0,
                    base_length=context.state_size)
            self.assertEqual(calls(counters.counts, DomainId.LENGTH_SIGNATURE), 1)
            self.assertEqual(sum(value.calls for value in counters.counts), len(captured))

            with count_primitives() as counters, capture_oracle_inputs() as captured:
                evidence = ExplicitAuditEvidence(digest, binding)
                wire = evidence.to_bytes()
                self.assertEqual(evidence.to_bytes(), wire)
            self.assertEqual(calls(counters.counts, DomainId.LENGTH_SIGNATURE), 0)
            self.assertEqual(calls(counters.physical_counts, DomainId.LENGTH_SIGNATURE), 1)
            self.assertEqual(calls(counters.counts, DomainId.PARAMETER_DERIVATION), 1)
            self.assertEqual(len(captured), 1)
            with count_primitives() as counters, capture_oracle_inputs() as captured:
                parsed = ExplicitAuditEvidence.from_bytes(wire)
                self.assertEqual(parsed, evidence)
                self.assertEqual(parsed.to_bytes(), wire)
            self.assertEqual(calls(counters.counts, DomainId.LENGTH_SIGNATURE), 1)
            self.assertEqual(calls(counters.counts, DomainId.PARAMETER_DERIVATION), 1)
            self.assertEqual(len(captured), 2)


if __name__ == "__main__":
    unittest.main()
