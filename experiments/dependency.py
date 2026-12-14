"""Paired full-width dependence and concrete branch/fold interventions."""

from __future__ import annotations

import hashlib
import struct
from collections import Counter
from typing import Any

from experiments.conformity import context_from_seed
from experiments.seeds import SeedStream, frame, index_bytes, message_bytes
from sigma import Context, Suite, evaluate
from sigma.backends import SERIAL_DEEP_BRANCH_BACKEND
from sigma.binding import HistoryCommitment, PersistentBinding, PreparedBinding
from sigma.rounds.trajectory import _history_deep_transition

SUITES = {"Sigma-Wide": Suite.WIDE, "Sigma-Deep": Suite.DEEP, "Sigma-DeepVector": Suite.DEEP_VECTOR}
STANDARD = ("SHA-512", "SHAKE256-512")


def distance(left: bytes, right: bytes, *, keep_difference: bool = False) -> dict[str, Any]:
    """Extracted from final_suite._distance; widths must be positive and equal."""
    if len(left) != len(right) or not left:
        raise ValueError("distance requires equal positive native widths")
    difference = bytes(a ^ b for a, b in zip(left, right, strict=True))
    count = sum(value.bit_count() for value in difference)
    result: dict[str, Any] = {
        "changed_bits": count,
        "bits": len(difference) * 8,
        "normalized": count / (len(difference) * 8),
    }
    if keep_difference:
        result["difference_hex"] = difference.hex()
    return result


def _trace(value: Any) -> dict[str, Any]:
    """Retain absolute indices and bytes sufficient to recompute every distance."""
    return {
        "context_hex": value.context.to_bytes().hex(),
        "binding_hex": value.prepared.binding.to_bytes().hex(),
        "source_sha256": value.prepared.source_sha256.hex(),
        "target_round": value.parameters.target_round,
        "state_count": value.parameters.state_count,
        "states": [{"index": i, "hex": state.hex()} for i, state in enumerate(value.states)],
        "histories": [{"index": h.round_index, "hex": h.to_bytes().hex()} for h in value.histories],
        "branches": [
            {"index": i, "hex": [branch.hex() for branch in branches]}
            for i, branches in enumerate(getattr(value, "branch_outputs", ()))
        ],
    }


def _index_rows(rows: list[dict[str, Any]]) -> dict[int, Any]:
    indexed = {}
    for row in rows:
        index = row["index"]
        if type(index) is not int or index < 0 or index in indexed:
            raise ValueError("trace indices must be unique nonnegative integers")
        indexed[index] = row["hex"]
    return indexed


def d2_from_pair(pair: dict[str, Any]) -> dict[str, Any]:
    """Derive matched-index and positional diagnostics without acquiring anything."""
    left, right = pair["left_trace"], pair["right_trace"]
    a = {i: bytes.fromhex(value) for i, value in _index_rows(left["states"]).items()}
    b = {i: bytes.fromhex(value) for i, value in _index_rows(right["states"]).items()}
    ha = {i: bytes.fromhex(value) for i, value in _index_rows(left["histories"]).items()}
    hb = {i: bytes.fromhex(value) for i, value in _index_rows(right["histories"]).items()}
    ba = _index_rows(left["branches"])
    bb = _index_rows(right["branches"])
    matched = sorted(a.keys() & b.keys())
    branch_indices = sorted(ba.keys() & bb.keys())
    # Compare H digest bytes, not its index/framing bytes, at a common absolute index.
    histories = [
        {
            "index": i,
            **distance(
                HistoryCommitment.from_bytes(ha[i]).digest,
                HistoryCommitment.from_bytes(hb[i]).digest,
            ),
        }
        for i in sorted(ha.keys() & hb.keys())
    ]
    return {
        "status": "completed",
        "state_by_absolute_index": [{"index": i, **distance(a[i], b[i])} for i in matched],
        "history_by_absolute_index": histories,
        "branch_by_absolute_index": [
            {
                "index": i,
                "distances": [
                    distance(bytes.fromhex(x), bytes.fromhex(y))
                    for x, y in zip(ba[i], bb[i], strict=True)
                ],
            }
            for i in branch_indices
        ],
        "coverage": {
            "left_states": len(a),
            "right_states": len(b),
            "matched_states": len(matched),
            "left_only_indices": sorted(a.keys() - b.keys()),
            "right_only_indices": sorted(b.keys() - a.keys()),
        },
        "target_round_left": left["target_round"],
        "target_round_right": right["target_round"],
        "state_count_left": left["state_count"],
        "state_count_right": right["state_count"],
        "public_by_position": [
            {
                "position": i,
                "left_absolute_index": left["target_round"] + i,
                "right_absolute_index": right["target_round"] + i,
                **distance(a[left["target_round"] + i], b[right["target_round"] + i]),
            }
            for i in range(min(left["state_count"], right["state_count"]))
        ],
    }


def d1_block(seed: bytes, size: int, corpus: str, pair_index: int) -> dict[str, Any]:
    """One independent input pair shared by five algorithms (five paired endpoints)."""
    if type(size) is not int or size < 1:
        raise ValueError("D1 requires a positive input size")
    index_bytes(pair_index)
    left = message_bytes(seed, size, corpus=corpus, counter=pair_index)
    flip = SeedStream(seed, "flip").randbelow(len(left) * 8)
    changed = bytearray(left)
    changed[flip // 8] ^= 1 << (7 - flip % 8)
    right = bytes(changed)
    pairs = {}
    for name, suite in SUITES.items():
        context = context_from_seed(seed, suite)
        first, second = evaluate(left, context), evaluate(right, context)
        endpoint_a = first.window.states[0][:64]
        endpoint_b = second.window.states[0][:64]
        pair = {
            "projection": distance(endpoint_a, endpoint_b, keep_difference=True),
            "left_endpoint_hex": endpoint_a.hex(),
            "right_endpoint_hex": endpoint_b.hex(),
            "left_trace": _trace(first),
            "right_trace": _trace(second),
        }
        pair["derived_D2"] = d2_from_pair(pair)
        pairs[name] = pair
    for name in STANDARD:
        a = (
            hashlib.sha512(left).digest()
            if name == "SHA-512"
            else hashlib.shake_256(left).digest(64)
        )
        b = (
            hashlib.sha512(right).digest()
            if name == "SHA-512"
            else hashlib.shake_256(right).digest(64)
        )
        pairs[name] = {
            "projection": distance(a, b, keep_difference=True),
            "left_endpoint_hex": a.hex(),
            "right_endpoint_hex": b.hex(),
        }
    return {
        "status": "completed",
        "seed": seed.hex(),
        "size": size,
        "corpus": corpus,
        "pair_index": pair_index,
        "source_bit": flip,
        "left_message_sha256": hashlib.sha256(left).hexdigest(),
        "right_message_sha256": hashlib.sha256(right).hexdigest(),
        "pairs": pairs,
        "counts": {
            "input_pairs": 1,
            "algorithm_pairs": 5,
            "evaluations": 10,
            "sigma_evaluations": 6,
            "standard_evaluations": 4,
        },
    }


def _primitive(index: int, payload: bytes) -> bytes:
    if index == 0:
        return hashlib.sha512(payload).digest()
    if index == 1:
        return hashlib.sha3_512(payload).digest()
    if index == 2:
        return hashlib.blake2b(payload, digest_size=64).digest()
    if index == 3:
        return hashlib.shake_256(payload).digest(64)
    raise ValueError("invalid branch primitive")


def component_only(
    context: Context,
    binding: PersistentBinding,
    history: HistoryCommitment,
    index: int,
    vector: bytes,
) -> tuple[bytes, ...]:
    """Causal control: each primitive consumes its own component and fixed metadata."""
    if len(vector) != 256 or history.round_index != index:
        raise ValueError("D3 requires a 256-byte state and matching history index")
    return tuple(
        _primitive(
            j,
            frame(
                "sigma-paper/D3/component-only/v1",
                context.to_bytes(),
                binding.to_bytes(),
                history.to_bytes(),
                index_bytes(index),
                j.to_bytes(2, "big"),
                int(context.joint_algorithms[j]).to_bytes(2, "big"),
                vector[64 * j : 64 * (j + 1)],
            ),
        )
        for j in range(4)
    )


def d3_block(primary_pair: dict[str, Any]) -> dict[str, Any]:
    """Consume the preselected left DeepVector trace of one primary D1 block."""
    if (
        primary_pair.get("status") != "completed"
        or type(primary_pair["pair_index"]) is not int
        or primary_pair["size"] != 128
        or primary_pair["corpus"] != "uniform"
        or not 0 <= primary_pair["pair_index"] < 40
    ):
        raise ValueError("D3 consumes exactly the first 40 primary left inputs")
    trace = primary_pair["pairs"]["Sigma-DeepVector"]["left_trace"]
    context = Context.from_bytes(bytes.fromhex(trace["context_hex"]))
    if context.suite_id is not Suite.DEEP_VECTOR:
        raise ValueError("D3 requires DeepVector")
    binding = PersistentBinding.from_bytes(bytes.fromhex(trace["binding_hex"]))
    if trace["source_sha256"] != primary_pair["left_message_sha256"]:
        raise ValueError("D3 source identity differs from retained primary input")
    prepared = PreparedBinding(binding, bytes.fromhex(trace["source_sha256"]))
    state = next(bytes.fromhex(row["hex"]) for row in trace["states"] if row["index"] == 2)
    history = next(
        HistoryCommitment.from_bytes(bytes.fromhex(row["hex"]))
        for row in trace["histories"]
        if row["index"] == 2
    )
    stream = SeedStream(bytes.fromhex(primary_pair["seed"]), "intervention", index_bytes(2))
    bits = tuple(stream.randbelow(512) for _ in range(4))
    inputs = [state]
    for component, bit in enumerate(bits):
        changed = bytearray(state)
        changed[64 * component + bit // 8] ^= 1 << (7 - bit % 8)
        inputs.append(bytes(changed))
    treatments = {}
    for name in ("VectorCoupled", "ComponentOnly"):
        outputs = []
        for vector in inputs:
            if name == "VectorCoupled":
                _, branches, _, _ = _history_deep_transition(
                    context, prepared, 2, vector, history, SERIAL_DEEP_BRANCH_BACKEND
                )
            else:
                branches = component_only(context, binding, history, 2, vector)
            outputs.append(branches)
        distances = [
            [distance(a, b)["changed_bits"] for a, b in zip(outputs[0], row, strict=True)]
            for row in outputs[1:]
        ]
        treatments[name] = {
            "base_hex": [x.hex() for x in outputs[0]],
            "interventions_hex": [[x.hex() for x in row] for row in outputs[1:]],
            "changed_bits_matrix": distances,
            "off_diagonal_changed_bits_sum": sum(
                distances[i][j] for i in range(4) for j in range(4) if i != j
            ),
        }
    return {
        "status": "completed",
        "source_pair_index": primary_pair["pair_index"],
        "seed": primary_pair["seed"],
        "context_hex": trace["context_hex"],
        "binding_hex": trace["binding_hex"],
        "history_hex": history.to_bytes().hex(),
        "absolute_index": 2,
        "state_hex": state.hex(),
        "component_flip_bits": bits,
        "treatments": treatments,
        "transitions": 10,
    }


def collision_classes(values: list[int]) -> dict[str, Any]:
    counts = Counter(values)
    return {
        "image_size": len(counts),
        "collision_pairs": sum(size * (size - 1) // 2 for size in counts.values()),
        "multiplicities": dict(sorted(Counter(counts.values()).items())),
    }


def _vector_number(branches: list[int]) -> int:
    return sum(value << (4 * (3 - index)) for index, value in enumerate(branches))


def d4_block(seed: bytes, *, frames: int = 4096) -> dict[str, Any]:
    """One context: retain shared base branches and three 16-bit fold arrays."""
    if type(frames) is not int or not 1 <= frames <= 4096:
        raise ValueError("invalid D4 frame count")
    context = SeedStream(seed, "context").read(32)
    base, fold_bytes = (
        bytearray(),
        {name: bytearray() for name in ("Healthy", "ConstantBranch", "CorrelatedBranches")},
    )
    vectors: dict[str, list[int]] = {name: [] for name in fold_bytes}
    wide_folds: dict[str, list[int]] = {name: [] for name in fold_bytes}
    scalar_folds: dict[str, list[int]] = {name: [] for name in fold_bytes}
    primitive_calls, primitive_bytes = 0, 0
    for index in range(frames):
        branches = []
        for j in range(4):
            payload = frame(
                "sigma-paper/D4/branch/v1", context, index_bytes(index), j.to_bytes(2, "big")
            )
            branches.append(_primitive(j, payload)[0] >> 4)
            primitive_calls += 1
            primitive_bytes += len(payload)
        base.extend(branches)
        scenarios = {
            "Healthy": branches,
            "ConstantBranch": [0, *branches[1:]],
            "CorrelatedBranches": [branches[0]] * 4,
        }
        for name, vector in scenarios.items():
            # Fixed C and no frame index: equal vectors always have equal fold inputs.
            payload = frame(
                "sigma-paper/D4/fold/v1", context, (16).to_bytes(2, "big"), bytes(vector)
            )
            folded = hashlib.sha512(payload).digest()
            primitive_calls += 1
            primitive_bytes += len(payload)
            value16 = int.from_bytes(folded[:2], "big")
            fold_bytes[name].extend(folded[:2])
            wide_folds[name].append(value16)
            scalar_folds[name].append(value16 >> 12)
            vectors[name].append(_vector_number(vector))
    summaries = {}
    for name in fold_bytes:
        vector_classes, wide, scalar = (
            collision_classes(vectors[name]),
            collision_classes(wide_folds[name]),
            collision_classes(scalar_folds[name]),
        )
        additional = wide["collision_pairs"] - vector_classes["collision_pairs"]
        if additional < 0:
            raise AssertionError("a deterministic fixed-metadata fold separated equal vectors")
        summaries[name] = {
            "VectorOutput": vector_classes,
            "WideFold": wide,
            "ScalarFold": scalar,
            "fold_additional_collision_pairs": additional,
            "constant_fold_control_collision_pairs": frames * (frames - 1) // 2,
        }
    arrays: dict[str, dict[str, Any]] = {
        "base_branches": {"dtype": "u1", "shape": (frames, 4), "data": bytes(base)},
        **{
            name + "_fold16": {"dtype": ">u2", "shape": (frames,), "data": bytes(value)}
            for name, value in fold_bytes.items()
        },
    }
    for value in arrays.values():
        value["sha256"] = hashlib.sha256(value["data"]).hexdigest()
    return {
        "status": "completed",
        "seed": seed.hex(),
        "context_hex": context.hex(),
        "frames": frames,
        "arrays": arrays,
        "summaries": summaries,
        "counts": {
            "base_vectors": frames,
            "frame_scenarios": frames * 3,
            "representations": frames * 9,
            "actual_primitive_calls": primitive_calls,
            "actual_primitive_input_bytes": primitive_bytes,
        },
    }


def d4_values(record: dict[str, Any], scenario: str) -> tuple[list[int], list[int], list[int]]:
    """Reconstruct all three representations from retained compact bytes."""
    if type(record["frames"]) is not int or record["frames"] < 1:
        raise ValueError("invalid retained D4 shape")
    for name in (
        "base_branches",
        "Healthy_fold16",
        "ConstantBranch_fold16",
        "CorrelatedBranches_fold16",
    ):
        retained = record["arrays"][name]
        expected_shape = (record["frames"], 4) if name == "base_branches" else (record["frames"],)
        expected_dtype = "u1" if name == "base_branches" else ">u2"
        expected_bytes = record["frames"] * (4 if name == "base_branches" else 2)
        if (
            tuple(retained["shape"]) != expected_shape
            or retained["dtype"] != expected_dtype
            or not isinstance(retained["data"], bytes)
            or len(retained["data"]) != expected_bytes
            or hashlib.sha256(retained["data"]).hexdigest() != retained["sha256"]
        ):
            raise ValueError("retained D4 array shape/dtype/bytes/hash mismatch")
    base = record["arrays"]["base_branches"]["data"]
    if any(value > 15 for value in base):
        raise ValueError("D4 branch value exceeds four bits")
    branches = [list(base[i : i + 4]) for i in range(0, len(base), 4)]
    if scenario == "ConstantBranch":
        branches = [[0, *row[1:]] for row in branches]
    elif scenario == "CorrelatedBranches":
        branches = [[row[0]] * 4 for row in branches]
    elif scenario != "Healthy":
        raise ValueError("unknown D4 scenario")
    folds = [
        value[0]
        for value in struct.iter_unpack(">H", record["arrays"][scenario + "_fold16"]["data"])
    ]
    return [_vector_number(row) for row in branches], [x >> 12 for x in folds], folds
