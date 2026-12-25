"""Functional layout/frame vectors from the unchanged, anchored Python tree."""

from __future__ import annotations

import hashlib
from pathlib import Path
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
BASE = "db8d3848a1e0c43d69837d2d9385464c481193df"
subprocess.run(["git", "diff", "--quiet", BASE, "--", "sigma"], cwd=ROOT, check=True)
sys.path.insert(0, str(ROOT))

from sigma.binding import prepare_input
from sigma.binding.history import HistoryCommitment, RoundBinding, history_seed, history_step
from sigma.layout.history import HistoryLayoutPlacement, HistoryLayoutPlan, derive_history_layout, place_round_binding
from sigma.layout.schedule import derive_layout, place_binding
from sigma.layout.types import LayoutPlacement, LayoutPlan
from sigma.rounds.framing import DeepBranchFrame, DeepFoldFrame, InitFrame, RoundFrame, VectorRoundFrame
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.ids import BindingFieldId, LayoutKind, RoundBindingFieldId, Suite

rows = [f"# base={BASE}; generated only by Python; no Rust outputs"]
parser_seeds = None
for suite in Suite:
    context = Context.for_suite(suite, salt=b"layout\0\xff", challenge=b"fixed", application_context=b"rust/functional/layout")
    for length in (0, 1, 3, 17, 137, 4097):
        message = bytes(index % 251 for index in range(length))
        prepared = prepare_input(context, BytesSource(message))
        binding = prepared.binding
        initial = derive_layout(context, binding, kind=LayoutKind.INIT, round_index=0, base_length=length)
        frame = InitFrame(context, prepared, initial, BytesSource(message))
        seed = history_seed(context, binding)
        for index in (0, 2):
            history = seed
            for prior in range(index):
                history = history_step(context, binding, history, prior, bytes([prior + 1]) * context.state_size)
            state = bytes((position * 7 + index) % 256 for position in range(context.state_size))
            effective = RoundBinding(binding, history)
            plan = derive_history_layout(context, effective, round_index=index, base_length=len(state))
            state_frame = VectorRoundFrame(context, effective, plan, index, state) if suite is Suite.DEEP_VECTOR else RoundFrame(context, effective, plan, index, state)
            branches = [] if suite is Suite.WIDE else [DeepBranchFrame(context, index, position, algorithm, state_frame).to_bytes() for position, algorithm in enumerate(context.joint_algorithms)]
            branch_values = tuple(bytes([position + 3]) * 64 for position in range(4))
            fold = DeepFoldFrame(context, index, branch_values).to_bytes() if suite is Suite.DEEP else b""
            values = ["frame", f"{int(suite):04x}/{length}/{index}", context.to_bytes().hex(), binding.to_bytes().hex(), prepared.source_sha256.hex(), message.hex(), state.hex(), initial.to_bytes().hex(), frame.to_bytes().hex(), seed.to_bytes().hex(), str(index), history.to_bytes().hex(), effective.to_bytes().hex(), plan.to_bytes().hex(), state_frame.to_bytes().hex(), history_step(context, binding, history, index, state).to_bytes().hex(), ";".join(value.hex() for value in branches), fold.hex()]
            rows.append("\t".join(values))
        if length == 3:
            for index in (0, 1):
                plan = derive_layout(context, binding, kind=LayoutKind.ROUND, round_index=index, base_length=length)
                rows.append("\t".join(("canonical", context.to_bytes().hex(), binding.to_bytes().hex(), message.hex(), str(index), plan.to_bytes().hex(), place_binding(message, binding, plan).hex())))
            for slot in (0, 1, length):
                plan = LayoutPlan(LayoutKind.INIT, 0, length, tuple(LayoutPlacement(field, slot) for field in BindingFieldId))
                effective = RoundBinding(binding, seed)
                hplan = HistoryLayoutPlan(0, length, tuple(HistoryLayoutPlacement(field, slot) for field in RoundBindingFieldId))
                rows.append("\t".join(("placement", str(int(suite)), binding.to_bytes().hex(), message.hex(), plan.to_bytes().hex(), place_binding(message, binding, plan).hex(), effective.to_bytes().hex(), hplan.to_bytes().hex(), place_round_binding(message, effective, hplan).hex())))
                if parser_seeds is None:
                    parser_seeds = [(HistoryCommitment, seed), (RoundBinding, effective), (LayoutPlacement, plan.placements[0]), (LayoutPlan, plan), (HistoryLayoutPlacement, hplan.placements[0]), (HistoryLayoutPlan, hplan)]
    empty_prepared = prepare_input(context, BytesSource(b""))
    empty_plan = derive_layout(context, empty_prepared.binding, kind=LayoutKind.INIT, round_index=0, base_length=0)
    overhead = InitFrame(context, empty_prepared, empty_plan, BytesSource(b"")).encoded_length
    for delta in (-1, 0, 1):
        length = (1 << 20) - overhead + delta
        message = bytes(range(256)) * (length // 256) + bytes(range(length % 256))
        prepared = prepare_input(context, BytesSource(message))
        plan = derive_layout(context, prepared.binding, kind=LayoutKind.INIT, round_index=0, base_length=length)
        frame = InitFrame(context, prepared, plan, BytesSource(message))
        class Sink:
            def __init__(self):
                self.digest = hashlib.sha256()
            def update(self, data):
                self.digest.update(data)
        sink = Sink()
        frame.write_to(sink)
        rows.append("\t".join(("large", str(int(suite)), context.to_bytes().hex(), prepared.binding.to_bytes().hex(), prepared.source_sha256.hex(), str(length), plan.to_bytes().hex(), str(frame.encoded_length), sink.digest.hexdigest())))

target = Path(__file__).with_name("fixtures") / "layout-base.tsv"
target.write_text("\n".join(rows) + "\n", encoding="ascii")

parser_bytes = bytearray()
parser_count = accepted = 0
for kind, (cls, value) in enumerate(parser_seeds):
    wire = value.to_bytes()
    cases = [wire, wire + b"\x00", wire + b"\xff"]
    cases.extend(wire[:length] for length in range(len(wire)))
    for position in range(len(wire)):
        changed = bytearray(wire)
        changed[position] ^= 0xFF
        cases.append(bytes(changed))
    for case in cases:
        try:
            canonical = cls.from_bytes(case).to_bytes()
        except (TypeError, ValueError, KeyError):
            canonical = None
        parser_bytes.extend(struct.pack(">BBI", kind, canonical is not None, len(case)))
        parser_bytes.extend(case)
        parser_bytes.extend(struct.pack(">I", len(canonical) if canonical is not None else 0))
        parser_bytes.extend(canonical or b"")
        parser_count += 1
        accepted += canonical is not None
parser_target = target.with_name("layout-parser-cases.bin")
parser_target.write_bytes(parser_bytes)
print(f"functional_rows={len(rows)-1}; parser_cases={parser_count}; accepted={accepted}")
for path in (target, parser_target):
    print(f"{path.name}: sha256={hashlib.sha256(path.read_bytes()).hexdigest()}; bytes={path.stat().st_size}")
