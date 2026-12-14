"""Paired preparation/selection and typed placement experiments for the paper."""

from __future__ import annotations

import hashlib
import sys
import time
from array import array
from typing import Any

from experiments.construction import Preparation, continue_prepared, prepare
from experiments.seeds import SeedStream, index_bytes, message_bytes, paper_context
from sigma import Context, Suite
from sigma.binding import (
    HistoryCommitment,
    PersistentBinding,
    PreparedBinding,
    RoundBinding,
    history_seed,
)
from sigma.layout.history import derive_history_layout, place_round_binding
from sigma.sources import BytesSource


def _context(seed: bytes, suite: Suite) -> Context:
    return paper_context(suite, SeedStream(seed, "context").read(32))


def _message(seed: bytes, index: int, size: int = 128) -> bytes:
    child = SeedStream(seed, "adaptivity-message", index_bytes(index)).read(32)
    return message_bytes(child, size)


def a1_block(seed: bytes, suite: Suite, *, messages: int = 40) -> dict[str, Any]:
    """Measure each preselected preparation once; no trajectory is evaluated."""
    if type(messages) is not int or messages < 1:
        raise ValueError("positive message count required")
    context = _context(seed, suite)
    rows: list[dict[str, Any]] = []
    counts = {f"{t}/{k}": 0 for t in range(2, 33) for k in range(2, 5)}
    for index in range(messages):
        data = _message(seed, index)
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        preparation = prepare(context, BytesSource(data))
        wall_ns, cpu_ns = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
        t, k = preparation.parameters.target_round, preparation.parameters.state_count
        counts[f"{t}/{k}"] += 1
        rows.append(
            {
                "index": index,
                "message_sha256": hashlib.sha256(data).hexdigest(),
                "binding_hex": preparation.prepared.binding.to_bytes().hex(),
                "source_sha256": preparation.prepared.source_sha256.hex(),
                "t": t,
                "k": k,
                "r": t + k - 1,
                "preparation_wall_ns": wall_ns,
                "preparation_cpu_ns": cpu_ns,
            }
        )
    return {
        "schema": "sigma-paper-A1-block-v1",
        "seed_hex": seed.hex(),
        "suite": suite.name,
        "context_hex": context.to_bytes().hex(),
        "message_bytes": 128,
        "preparations": rows,
        "joint_counts": counts,
        "low_r_count": sum(row["r"] <= 6 for row in rows),
        "high_r_count": sum(row["r"] >= 32 for row in rows),
        "timing_scope": "exclusive-host preparation plus parameter derivation; input generation excluded",
    }


def _load_preparation(record: dict[str, Any], index: int) -> tuple[Preparation, bytes]:
    seed = bytes.fromhex(record["seed_hex"])
    context = _context(seed, Suite[record["suite"]])
    if context.to_bytes().hex() != record["context_hex"] or record["message_bytes"] != 128:
        raise ValueError("A1 context/recipe mismatch")
    row = record["preparations"][index]
    if row["index"] != index or any(
        type(row[key]) is not int or row[key] < 0
        for key in ("preparation_wall_ns", "preparation_cpu_ns")
    ):
        raise ValueError("invalid A1 identity or preparation cost")
    data = _message(seed, index)
    fingerprint = hashlib.sha256(data).hexdigest()
    if row["message_sha256"] != fingerprint or row["source_sha256"] != fingerprint:
        raise ValueError("A1 message fingerprint mismatch")
    binding = PersistentBinding.from_bytes(bytes.fromhex(row["binding_hex"]))
    preparation = Preparation(context, PreparedBinding(binding, bytes.fromhex(fingerprint)))
    parameters = preparation.parameters
    if (row["t"], row["k"], row["r"]) != (
        parameters.target_round,
        parameters.state_count,
        parameters.target_round + parameters.state_count - 1,
    ):
        raise ValueError("A1 parameters do not match the retained binding")
    return preparation, data


def a2_block(a1_record: dict[str, Any]) -> dict[str, Any]:
    """Continue receipt-validated A1 preparations, without repeating preparation.

    The runner validates the A1 receipt/hash before calling this consumer. The
    cost estimator uses the examined prefix; the global budget includes all A1
    preparation work once. A missing cheap candidate is retained as censored.
    """
    rows = a1_record["preparations"]
    if (
        not isinstance(rows, list)
        or not rows
        or [row["index"] for row in rows] != list(range(len(rows)))
    ):
        raise ValueError("A1 block must retain its complete ordered candidate list")
    # Validate selection/identity for every candidate, without rehashing P.
    loaded = [_load_preparation(a1_record, index) for index in range(len(rows))]
    selected = next((index for index, row in enumerate(rows) if row["r"] <= 6), None)
    indices = [0] if selected in {0, None} else [0, selected]
    stream = SeedStream(bytes.fromhex(a1_record["seed_hex"]), "timing-order")
    order = [indices[index] for index in stream.permutation(len(indices))]
    timings = {}
    for index in order:
        preparation, data = loaded[index]
        cpu, wall = time.process_time_ns(), time.perf_counter_ns()
        result = continue_prepared(preparation, BytesSource(data))
        wall_ns, cpu_ns = time.perf_counter_ns() - wall, time.process_time_ns() - cpu
        if not result["canonical"] or result["wire"] is None:
            raise AssertionError("A2 continuation must be the canonical construction")
        timings[index] = {
            "t": preparation.parameters.target_round,
            "k": preparation.parameters.state_count,
            "wall_ns": wall_ns,
            "cpu_ns": cpu_ns,
            "digest_sha256": hashlib.sha256(result["wire"]).hexdigest(),
            "wire_hex": result["wire"].hex(),
        }
    examined = len(rows) if selected is None else selected + 1
    screening_wall = sum(row["preparation_wall_ns"] for row in rows[:examined])
    screening_cpu = sum(row["preparation_cpu_ns"] for row in rows[:examined])
    baseline_wall = rows[0]["preparation_wall_ns"] + timings[0]["wall_ns"]
    baseline_cpu = rows[0]["preparation_cpu_ns"] + timings[0]["cpu_ns"]
    selected_wall = None if selected is None else screening_wall + timings[selected]["wall_ns"]
    selected_cpu = None if selected is None else screening_cpu + timings[selected]["cpu_ns"]
    return {
        "schema": "sigma-paper-A2-block-v1",
        "status": "censored" if selected is None else "completed",
        "selected_index": selected,
        "examined_candidates": examined,
        "screening_wall_ns": screening_wall,
        "screening_cpu_ns": screening_cpu,
        "baseline_index": 0,
        "baseline_total_wall_ns": baseline_wall,
        "baseline_total_cpu_ns": baseline_cpu,
        "selected_total_wall_ns": selected_wall,
        "selected_total_cpu_ns": selected_cpu,
        "selected_over_unscreened_wall_ratio": selected_wall / baseline_wall
        if selected_wall is not None and baseline_wall > 0
        else None,
        "continuation_order": order,
        "continuations": {str(key): value for key, value in timings.items()},
        "baseline_continuation_reused": selected == 0,
        "preparation_repeated": False,
        "selection": "first candidate with r<=6; no timing-based selection",
    }


def a1_a2_block(seed: bytes, suite: Suite, *, messages: int = 40) -> dict[str, Any]:
    """Convenience for development; production persists A1 before dispatching A2."""
    first = a1_block(seed, suite, messages=messages)
    return {"A1": first, "A2": a2_block(first)}


def _typed_array(kind: str, values: Any, shape: tuple[int, ...]) -> dict[str, Any]:
    data = array(kind, values)
    if kind not in {"H", "B"} or data.itemsize != (2 if kind == "H" else 1):
        raise ValueError("unsupported typed array representation")
    count = 1
    for dimension in shape:
        if type(dimension) is not int or dimension < 0:
            raise ValueError("invalid typed array shape")
        count *= dimension
    if len(data) != count:
        raise ValueError("typed array shape/data mismatch")
    if sys.byteorder != "little" and data.itemsize > 1:
        data.byteswap()
    return {"dtype": "<u2" if kind == "H" else "|u1", "shape": list(shape), "data": data.tobytes()}


def a3_block(seed: bytes, base_bytes: int, histories: int) -> dict[str, Any]:
    """Compare values/positions, sharing the base/P/H arrays between treatments.

    The layout intervention uses round index 2 and a Wide context. Base length
    is a placement experiment, not an assertion that it is a canonical state.
    """
    if (
        type(base_bytes) is not int
        or base_bytes not in {1, 3, 64, 256}
        or type(histories) is not int
        or histories < 1
    ):
        raise ValueError("invalid A3 base/history design")
    context = _context(seed, Suite.WIDE)
    base = SeedStream(seed, "layout-base").read(base_bytes)
    preparation = prepare(context, BytesSource(base))
    persistent = preparation.prepared.binding
    index = 2
    constant = HistoryCommitment(index, history_seed(context, persistent).digest)
    fixed_binding = RoundBinding(persistent, constant)
    fixed_plan = derive_history_layout(
        context, fixed_binding, round_index=index, base_length=base_bytes
    )
    fields = sorted(fixed_plan.placements, key=lambda placement: int(placement.field))
    fixed_slots = [placement.slot for placement in fields]
    history_values = bytearray()
    adaptive_slots: list[int] = []
    hashes = {name: bytearray() for name in ("Fixed", "ValuesOnly", "Adaptive")}
    constant_frame = place_round_binding(base, fixed_binding, fixed_plan)
    for sample in range(histories):
        value = SeedStream(seed, "layout-history", index_bytes(sample)).read(64)
        history_values.extend(value)
        binding = RoundBinding(persistent, HistoryCommitment(index, value))
        adaptive = derive_history_layout(
            context, binding, round_index=index, base_length=base_bytes
        )
        adaptive_slots.extend(
            p.slot for p in sorted(adaptive.placements, key=lambda placement: int(placement.field))
        )
        frames = {
            "Fixed": constant_frame,
            "ValuesOnly": place_round_binding(base, binding, fixed_plan),
            "Adaptive": place_round_binding(base, binding, adaptive),
        }
        for name, framed in frames.items():
            hashes[name].extend(hashlib.sha256(framed).digest())
    arrays = {
        "histories": _typed_array("B", history_values, (histories, 64)),
        "fixed_slots": _typed_array("H", fixed_slots, (5,)),
        "adaptive_slots": _typed_array("H", adaptive_slots, (histories, 5)),
    }
    for name, values in hashes.items():
        arrays[f"{name}_frame_sha256"] = _typed_array("B", values, (histories, 32))
    return {
        "schema": "sigma-paper-A3-block-v1",
        "seed_hex": seed.hex(),
        "base_hex": base.hex(),
        "context_hex": context.to_bytes().hex(),
        "binding_hex": persistent.to_bytes().hex(),
        "history_index": index,
        "fixed_history_hex": constant.digest.hex(),
        "field_order": [int(p.field) for p in fields],
        "arrays": arrays,
        "claim": "placement/frame diversity only; layout collision is not frame collision",
    }
