"""Read-only paper analysis and rendering. Never imports an acquisition executor.

Records and the expected block/seed/source manifest are supplied by the runner.
All derived observations retain their independent block identity. Missing data
remain missing; a complete report artifact is not a successful acquisition gate.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
from array import array
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, is_dataclass
from pathlib import Path
from statistics import fmean
from typing import Any

from .reduced import class_summary
from .seeds import SeedStream, canonical_json
from .statistics import (
    BOOTSTRAP_REPLICATES,
    PRIMARY_IDS,
    adjust_primary_family,
    binomial_contrast,
    cluster_mean_intervals,
    kaplan_meier,
    km_q50,
    km_rmst,
    paired_bootstrap_ratio_interval,
    tost_contrast,
)
from .windows import finite_second_preimage_survival

SUITES = ("Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector")
COLORS = dict(zip(SUITES, ("#2166ac", "#238b45", "#762a83"), strict=True))
CONTROL_COLOR = "#666666"
MARKERS = dict(
    zip(
        (
            *SUITES,
            "HashChain",
            "BindingOnly",
            "HistoryFeedback",
            "HiddenState",
            "AnchorOnly",
            "DirectXOF",
            "ScalarFold",
            "WideFold",
            "VectorOutput",
            "ComponentOnly",
            "VectorCoupled",
            "Fixed",
            "ValuesOnly",
            "Adaptive",
            "SHA-512",
            "SHAKE256-512",
        ),
        (
            "o",
            "s",
            "^",
            "D",
            "v",
            "P",
            "X",
            ">",
            "<",
            "*",
            "h",
            "+",
            "x",
            "1",
            "2",
            "3",
            "4",
            "d",
            "p",
        ),
        strict=True,
    )
)
SCHEMA = "sigma-paper-report-v1"
TERMINAL_DATA = {"completed", "no-match", "censored"}


def _synthetic_window(count: int, variation: int) -> dict[str, Any]:
    """Arithmetic categorical arrays: no reduced-model or Sigma evaluations."""
    prepared: dict[str, Any] = {
        "candidates": tuple(range(count)),
        "anchors": array("H", (i % 16 for i in range(count))),
        "derived_bindings": array("H", (((i % 16) << 12) | (i % 4096) for i in range(count))),
        "xof16": array("H", ((i * (17 + 2 * variation)) % 65536 for i in range(count))),
        "fixed_binding": 7,
    }
    tables = {}
    for binding, n, ks in (
        ("fixed", 4, (1, 2, 3, 4)),
        ("fixed", 8, (1, 2)),
        ("fixed", 16, (1,)),
        ("derived", 4, (1, 2, 3, 4)),
        ("derived", 8, (1, 2)),
    ):
        for construction in ("BindingOnly", "HistoryFeedback", "HiddenState"):
            indices = 2 + max(ks)
            modulus = 2 + variation % 7 + (construction != "BindingOnly")
            states = array(
                "H", ((i % modulus + j) % (1 << n) for i in range(count) for j in range(indices))
            )
            histories = array(
                "H",
                (
                    0 if construction == "BindingOnly" else (i // modulus + j) % (1 << n)
                    for i in range(count)
                    for j in range(indices)
                ),
            )
            tables[f"{binding}/{n}/{construction}"] = {
                "widths": {"n": n, "h": n, "pbits": 16},
                "construction": construction,
                "binding": binding,
                "t": 2,
                "k_values": ks,
                "indices": indices,
                "states": states,
                "histories": histories,
            }
    series = {}
    for n, k in ((4, 4), (8, 2)):
        for construction in ("BindingOnly", "HistoryFeedback", "HiddenState"):
            series[f"fixed/{n}/{k}/{construction}"] = array(
                "H", _window_values(tables[f"fixed/{n}/{construction}"], count, k)
            )
        series[f"XOF16/for-{n}x{k}"] = prepared["xof16"]
    for construction in ("BindingOnly", "HistoryFeedback", "HiddenState"):
        series[f"derived/anchor+4x3/{construction}"] = array(
            "H", _window_values(tables[f"derived/4/{construction}"], count, 3, prepared["anchors"])
        )
    series["anchor-only"] = prepared["anchors"]
    series["anchor+XOF12"] = array(
        "H",
        ((a << 12) | (x >> 4) for a, x in zip(prepared["anchors"], prepared["xof16"], strict=True)),
    )
    searches = []
    for permutation in range(16):
        for name in series:
            # A static synthetic event schedule exercises maximum event-grid
            # geometry; it is deliberately not a measurement from these arrays.
            event = 2 + ((variation * 16 + permutation) % max(1, count - 1))
            searches.append(
                {
                    "series": name,
                    "permutation_index": permutation,
                    "status": "completed",
                    "evaluated_candidates": min(count, event),
                }
            )
    return {"prepared": prepared, "tables": tables, "search_series": series, "searches": searches}


def make_fixture(
    contexts: int = 40,
    candidates: int = 4096,
    primary_pairs: int = 400,
    *,
    blocks: Sequence[Mapping[str, Any]] | None = None,
    support: str = "staggered",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Synthetic geometry for a separately budgeted pilot, never observations.

    Pass the runner's complete expanded blocks for all C/A/P conditions. Without
    those blocks only sixteen representative case types are generated and the
    manifest explicitly disallows a complete-report cost projection.
    """
    if not 1 <= contexts <= 40 or not 2 <= candidates <= 4096 or not 1 <= primary_pairs <= 400:
        raise ValueError("synthetic geometry must stay within the frozen design")
    if support not in {"staggered", "full"}:
        raise ValueError("synthetic D2 support must be staggered or full")
    plan = json.loads(Path(__file__).with_name("plan.json").read_text())
    plan_hash = hashlib.sha256(canonical_json(plan)).hexdigest()
    if blocks is None:
        templates: list[tuple[str, str, dict[str, Any]]] = [
            ("C", "C3-negative", {"suite": "Sigma-Wide"}),
            ("T", "T1", {}),
            ("T", "T2", {}),
            ("W", "shared-tables", {}),
            ("D", "D1-D2", {"size": 128, "corpus": "uniform"}),
            ("D", "D3", {}),
            ("D", "D4", {}),
            ("A", "A1", {"suite": "Sigma-Wide"}),
            ("A", "A2", {"suite": "Sigma-Wide"}),
            ("A", "A3", {"size": 1}),
            ("P", "P1", {"suite": "Sigma-Wide", "size": 128}),
            ("P", "P5", {"suite": "Sigma-Wide", "size": 128}),
            ("P", "P8", {"suite": "Sigma-Deep", "size": 128, "backends": "serial"}),
            ("P", "P8", {"suite": "Sigma-Deep", "size": 128, "backends": "thread-2"}),
            ("P", "P4", {"suite": "Sigma-Wide", "size": 8192, "conditions": {"t": 4, "k": 2}}),
            ("P", "instrumentation", {"suite": "Sigma-Wide", "size": 128}),
        ]
        blocks = [
            {
                "block_id": f"synthetic-{kind}-{index}",
                "battery": battery,
                "parameters": {"section": section, **parameters},
                "block": index,
            }
            for kind, (battery, section, parameters) in enumerate(templates)
            for index in range(primary_pairs if section == "D1-D2" else contexts)
        ]
        complete_geometry = False
    else:
        complete_geometry = contexts == 40 and candidates == 4096 and primary_pairs == 400
    d1_cells: dict[str, list[str]] = defaultdict(list)
    for raw in blocks:
        block = _dict(raw)
        if block["parameters"]["section"] == "D1-D2":
            d1_cells[_condition(block["parameters"])].append(_identity(block, plan_hash))
    records, expected = [], []
    for raw in blocks:
        block = _dict(raw)
        p, index = block["parameters"], block["block"]
        section = p["section"]
        data: dict[str, Any] = {}
        if section == "shared-tables":
            data = _synthetic_window(candidates, index)
        elif section == "T1":
            cells = []
            for h in (6, 8, 10):
                treatment = {}
                for name in ("BindingOnly", "HistoryFeedback", "HiddenState"):
                    values = [
                        0 if name == "BindingOnly" else value % (2 + index % 20)
                        for value in range(1 << h)
                    ]
                    treatment[name] = {
                        "visible_classes": class_summary(values),
                        "dynamic_pair_classes": class_summary(
                            [(value, offset) for offset, value in enumerate(values)]
                        ),
                    }
                cells.append({"n": 8, "h": h, "histories": 1 << h, "treatments": treatment})
            data = {"cells": cells}
        elif section == "T2":
            data = {
                "pbits": 8,
                "treatments": {
                    name: {
                        "visible_classes": class_summary(
                            [0 if name == "HashChain" else i % (2 + index % 20) for i in range(256)]
                        )
                    }
                    for name in ("HashChain", "BindingOnly", "HistoryFeedback")
                },
            }
        elif section == "D1-D2":
            cell_ids = d1_cells[_condition(p)]
            rank = cell_ids.index(_identity(block, plan_hash))
            cell_size = len(cell_ids)
            levels = min(35, cell_size - 1)
            pairs = {}
            for suite_index, name in enumerate((*SUITES, "SHA-512", "SHAKE256-512")):
                changed = (
                    256 + index % 9 - 4 + ((index + suite_index) % 5 - 2 if name in SUITES else 0)
                )
                pair: dict[str, Any] = {"projection": {"changed_bits": changed}}
                if name in SUITES:
                    state_indices = [0]
                    for i in range(1, 36):
                        code = suite_index * levels + (i - 1) % max(1, levels)
                        excluded = {code % cell_size}
                        if code >= cell_size:
                            excluded.add((code % cell_size + 1 + code // cell_size) % cell_size)
                        if support == "full" or not levels or rank not in excluded:
                            state_indices.append(i)
                    pair["derived_D2"] = {
                        "state_by_absolute_index": [
                            {"index": i, "normalized": (256 + index % 7 - 3) / 512}
                            for i in state_indices
                        ],
                        "history_by_absolute_index": [
                            {
                                "index": i,
                                "changed_bits": 256 + index % 7 - 3,
                                "bits": 512,
                                "normalized": (256 + index % 7 - 3) / 512,
                            }
                            for i in state_indices
                        ],
                        "branch_by_absolute_index": [
                            {
                                "index": i,
                                "distances": [
                                    {
                                        "changed_bits": 256 + (index + branch) % 7 - 3,
                                        "bits": 512,
                                        "normalized": (256 + (index + branch) % 7 - 3) / 512,
                                    }
                                    for branch in range(4)
                                ],
                            }
                            for i in state_indices
                        ],
                        "public_by_position": [
                            {
                                "position": i,
                                "left_absolute_index": 32 + i,
                                "right_absolute_index": 32 + i,
                                "changed_bits": 256 + index % 7 - 3,
                                "bits": 512,
                                "normalized": (256 + index % 7 - 3) / 512,
                            }
                            for i in range(4)
                        ],
                        "coverage": {
                            "left_states": 36,
                            "right_states": len(state_indices),
                            "matched_states": len(state_indices),
                            "left_only_indices": sorted(set(range(36)) - set(state_indices)),
                            "right_only_indices": [],
                        },
                        "target_round_left": 32,
                        "target_round_right": 32,
                        "state_count_left": 4,
                        "state_count_right": 4,
                    }
                pairs[name] = pair
            data = {"pairs": pairs}
        elif section == "D3":
            treatments = {}
            for name in ("VectorCoupled", "ComponentOnly"):
                matrix = [
                    [
                        256 + (index + i + j) % 9 - 4 if name == "VectorCoupled" or i == j else 0
                        for j in range(4)
                    ]
                    for i in range(4)
                ]
                treatments[name] = {
                    "changed_bits_matrix": matrix,
                    "off_diagonal_changed_bits_sum": sum(
                        matrix[i][j] for i in range(4) for j in range(4) if i != j
                    ),
                }
            data = {"treatments": treatments}
        elif section == "D4":
            data = {
                "frames": candidates,
                "summaries": {
                    name: {
                        "VectorOutput": {"collision_pairs": index + 1},
                        "WideFold": {"collision_pairs": index + 2},
                        "ScalarFold": {"collision_pairs": index + 10},
                        "fold_additional_collision_pairs": 1,
                    }
                    for name in ("Healthy", "ConstantBranch", "CorrelatedBranches")
                },
            }
        elif section == "A1":
            preparations = [
                {"r": 3 + (index + i) % 31, "t": 2 + (index + i) % 31, "k": 2} for i in range(40)
            ]
            data = {
                "preparations": preparations,
                "joint_counts": {
                    f"{t}/{k}": sum(row["t"] == t and row["k"] == k for row in preparations)
                    for t in range(2, 33)
                    for k in range(2, 5)
                },
                "low_r_count": sum(row["r"] <= 6 for row in preparations),
                "high_r_count": sum(row["r"] >= 32 for row in preparations),
            }
        elif section == "A2":
            data = {
                "status": "completed",
                "selected_over_unscreened_wall_ratio": 1 + index / 40,
                "examined_candidates": 1 + index % 40,
            }
        elif section == "A3":
            count = p.get("histories", 256)
            data = {
                "arrays": {
                    name + "_frame_sha256": {
                        "shape": [count, 32],
                        "data": b"".join(
                            bytes([0 if name == "Fixed" else (i + index) % 256]) * 32
                            for i in range(count)
                        ),
                    }
                    for name in ("Fixed", "ValuesOnly", "Adaptive")
                }
            }
        elif block["battery"] == "P":
            wall = 100 + index * 3
            if p.get("backends") == "thread-2":
                wall /= 2
            metrics = {
                "wall_time_ns": wall,
                "rss_peak_bytes": 1024 + index,
                "throughput_mib_s": 12 + index,
                "output_bytes": 64,
                "input_sha256": f"synthetic-input-{index}-{p.get('size')}",
                "context_hex": f"synthetic-context-{index}-{p.get('suite')}",
                "output_sha256": "synthetic-output",
                "spool_highwater_bytes": p.get("size"),
            }
            if section == "instrumentation":
                metrics = {
                    "phase_exclusive_instrumented_wall_ns": {
                        phase: index + 10
                        for phase in (
                            "anchor",
                            "joint-and-length",
                            "parameters",
                            "init",
                            "history",
                            "layout",
                            "branches",
                            "fold",
                            "serialization",
                        )
                    },
                    "primitive_counts": [
                        {
                            "phase": "anchor",
                            "algorithm": "SHA512",
                            "domain": "ANCHOR",
                            "calls": index + 4,
                        }
                    ],
                }
            data = {"metrics": metrics}
        elif section == "C1-C2":
            data = {"reference_vectors": 1, "routes": [{"status": "completed"}] * 11}
        elif section == "C3-mutation":
            data = {"trials": [{"satisfied": True}] * 256}
        else:
            data = {"cases": [{"satisfied": True}] * 16}
        key = _identity(block, plan_hash)
        records.append(
            {
                "block_id": key,
                "battery": block["battery"],
                "parameters": dict(p),
                "status": "completed",
                "data": data,
            }
        )
        expected.append({**block, "block_id": key})
    support_sets: dict[tuple[str, str, int], list[str]] = defaultdict(list)
    for record in records:
        if record["parameters"]["section"] == "D1-D2":
            cell = _condition(record["parameters"])
            for suite in SUITES:
                for row in record["data"]["pairs"][suite]["derived_D2"]["state_by_absolute_index"]:
                    support_sets[cell, suite, row["index"]].append(record["block_id"])
    distinct_sets = {tuple(sorted(ids)) for ids in support_sets.values()}
    manifest = {
        "phase": "fixture",
        "plan_hash": plan_hash,
        "master_seed_hex": bytes(range(32)).hex(),
        "source_hash": "synthetic-source-not-observations",
        "blocks": expected,
        "synthetic_geometry": {
            "contexts": contexts,
            "candidates": candidates,
            "primary_pairs": primary_pairs,
            "complete_expanded_blocks_supplied": complete_geometry,
            "D2_support": support,
            "D2_support_levels_per_suite_cell": "min(35, independent_pairs-1); round0 has full support",
            "D2_support_semantics": "synthetic cost envelope; staggered single/two exclusions keep nearly full but distinct ID sets; not physical reachable/prefix traces",
            "D2_support_counts": [
                {"condition": cell, "suite": suite, "round": index, "units": len(ids)}
                for (cell, suite, index), ids in sorted(support_sets.items())
            ],
            "D2_distinct_unit_sets": len(distinct_sets),
            "D2_nonconstant_resampling_draw_upper_bound": BOOTSTRAP_REPLICATES
            * sum(map(len, distinct_sets)),
            "cost_projection_sufficient": False,
            "reason": "geometry alone is not a measured cost bound; compare instrumented phase costs and all data-dependent paths",
        },
    }
    return records, manifest


def report_cost_bound(plan: Mapping[str, Any]) -> dict[str, Any]:
    """Deterministic operation counts, deliberately not an unmeasured time gate."""
    w, d = plan["batteries"]["W"], plan["batteries"]["D"]
    contexts, candidates = w["contexts"], w["candidates"]
    histories = 3 * sum(w["t"] + max(row["k"]) for row in w["rows"])
    next_indices = 3 * sum(w["t"] + max(row["k"]) - 1 for row in w["rows"])
    pairs = sum(row["pairs"] for row in d["D1"]["rows"])
    return {
        "bootstrap_resamples": BOOTSTRAP_REPLICATES,
        "W_reconstructed_window_state_visits": contexts
        * candidates
        * 3
        * sum(sum(row["k"]) for row in w["rows"]),
        "W_crossing_counter_row_visits": contexts * candidates * (2 * histories + 4 * next_indices),
        "W_finite_survival_queries": contexts * 13 * 5,
        "W_KM_bootstrap_shared_context_draws": BOOTSTRAP_REPLICATES * contexts,
        "W_KM_distinct_support_context_draw_upper_bound": 13 * BOOTSTRAP_REPLICATES * contexts,
        "W_KM_bootstrap_event_rows": 13
        * BOOTSTRAP_REPLICATES
        * contexts
        * w["permutations_per_context"],
        "D2_full_shared_support_bootstrap_draws": pairs * BOOTSTRAP_REPLICATES,
        "D2_variable_support_resampling_draw_upper_bound": 3 * 36 * pairs * BOOTSTRAP_REPLICATES,
        "ordinary_bootstrap_method": "one SHAKE resampling counts matrix per exact independent ID set and seed; vectorized metric columns; constants short-circuit; variable support creates separate matrices",
        "report_cpu_cap_minutes": 35,
        "pilot_cpu_cap_minutes": 20,
        "time_projection_available": False,
        "gate": "BLOCKED until measured bounded full geometry includes array recount, nonconstant bootstrap/KM, rendering, I/O and serialization; operation counts are not a CPU/wall estimate",
    }


def _dict(value: Any) -> dict[str, Any]:
    return asdict(value) if is_dataclass(value) and not isinstance(value, type) else dict(value)


def _condition(parameters: Mapping[str, Any], **extra: Any) -> str:
    return canonical_json({**parameters, **extra}).decode()


def _identity(block: Mapping[str, Any], plan_hash: str) -> str:
    if isinstance(block.get("block_id"), str):
        return block["block_id"]
    return hashlib.sha256(
        canonical_json((plan_hash, block["battery"], block["cell"], block["block"]))
    ).hexdigest()


def coverage(
    records: Iterable[Mapping[str, Any]], manifest: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Exact identity sets, with duplicates/parameter drift excluded from analysis."""
    expected: dict[str, dict[str, Any]] = {}
    for raw in manifest["blocks"]:
        block = _dict(raw)
        key = _identity(block, manifest["plan_hash"])
        if not key or key in expected:
            raise ValueError("manifest expected blocks must be distinct")
        expected[key] = block
    observed: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for raw in records:
        record = dict(raw)
        if "block" in record:
            block = _dict(record["block"])
            record.setdefault("battery", block["battery"])
            record.setdefault("parameters", block["parameters"])
        candidate_key = record.get("block_id")
        key = candidate_key if isinstance(candidate_key, str) else ""
        if not isinstance(key, str) or not key:
            raise ValueError("every record requires its frozen block_id")
        observed[key].append(record)
    duplicate = sorted(key for key, rows in observed.items() if len(rows) != 1)
    unexpected = sorted(observed.keys() - expected.keys())
    invalid, valid = {}, []
    for key in sorted(observed.keys() & expected.keys()):
        if key in duplicate:
            invalid[key] = "duplicate independent block"
            continue
        record, block = observed[key][0], expected[key]
        if (
            record.get("battery") != block["battery"]
            or record.get("parameters") != block["parameters"]
        ):
            invalid[key] = "battery or parameters differ from frozen manifest"
        elif record.get("status") not in TERMINAL_DATA:
            invalid[key] = f"terminal status {record.get('status')!r} supplies no valid observation"
        elif not isinstance(record.get("data"), Mapping):
            invalid[key] = "missing decoded data mapping"
        elif record["data"].get("status", record["status"]) not in TERMINAL_DATA:
            invalid[key] = "payload status is not scientifically complete"
        else:
            valid.append(record)
    groups: dict[str, Any] = {}
    for key, block in expected.items():
        name = f"{block['battery']}/{block['parameters']['section']}"
        group = groups.setdefault(name, {"expected": [], "valid": [], "missing": [], "invalid": []})
        group["expected"].append(key)
        group[
            "valid"
            if any(row["block_id"] == key for row in valid)
            else "invalid"
            if key in observed
            else "missing"
        ].append(key)
    result = {
        "expected_count": len(expected),
        "observed_unique_count": len(observed),
        "valid_count": len(valid),
        "missing": sorted(expected.keys() - observed.keys()),
        "unexpected": unexpected,
        "duplicates": duplicate,
        "invalid": invalid,
        "status_counts": dict(Counter(row["status"] for rows in observed.values() for row in rows)),
        "groups": groups,
        "exact_complete": len(valid) == len(expected) and not unexpected and not duplicate,
        "acquisition_pass_claimed": False,
    }
    return result, valid, expected


def _point(
    points: list[dict[str, Any]],
    record: Mapping[str, Any],
    figure: str,
    panel: str,
    metric: str,
    value: float | int | None,
    units: str,
    *,
    series: str | None = None,
    x: float = 0,
    x_units: str = "condition",
    **dimensions: Any,
) -> None:
    if value is not None and (isinstance(value, bool) or not math.isfinite(value)):
        raise ValueError("derived observations must be finite or explicitly unavailable")
    points.append(
        {
            "figure": figure,
            "panel": panel,
            "metric": metric,
            "value": value,
            "units": units,
            "series": series or record["parameters"].get("suite", record["battery"]),
            "x": x,
            "x_units": x_units,
            "block_id": record["block_id"],
            "condition": _condition(record["parameters"], **dimensions),
            "dimensions": {**record["parameters"], **dimensions},
            "sampling_unit": {
                "C": "input/context",
                "T": "context",
                "W": "context",
                "D": "message pair/base state/context",
                "A": "context",
                "P": "benchmark block",
            }[record["battery"]],
        }
    )


def _pairs(values: Sequence[Any]) -> int:
    return sum(size * (size - 1) // 2 for size in Counter(values).values())


def _window_values(
    table: Mapping[str, Any], count: int, k: int, anchors: Sequence[int] | None = None
) -> list[int]:
    n, indices, start = table["widths"]["n"], table["indices"], table["t"]
    if (
        k not in table["k_values"]
        or len(table["states"]) != count * indices
        or len(table["histories"]) != count * indices
    ):
        raise ValueError("retained W shape/window mismatch")
    values = []
    for position in range(count):
        value = anchors[position] if anchors is not None else 0
        for index in range(start, start + k):
            value = (value << n) | table["states"][position * indices + index]
        values.append(value)
    return values


def _window(record: dict[str, Any], points: list[dict[str, Any]]) -> dict[str, Any]:
    data = record["data"]
    prepared = _dict(data["prepared"])
    count = len(prepared["candidates"])
    if count < 2 or len(set(prepared["candidates"])) != count:
        raise ValueError("retained W candidates must be distinct")
    for field in ("anchors", "derived_bindings", "xof16"):
        if len(prepared[field]) != count:
            raise ValueError("retained W prepared-array mismatch")
    for field, upper in (
        ("candidates", 4096),
        ("anchors", 16),
        ("derived_bindings", 65536),
        ("xof16", 65536),
    ):
        if any(type(value) is not int or not 0 <= value < upper for value in prepared[field]):
            raise ValueError("retained W prepared value exceeds its declared width")
    if (
        type(prepared["fixed_binding"]) is not int
        or not 0 <= prepared["fixed_binding"] < 65536
        or any(
            p >> 12 != a
            for p, a in zip(prepared["derived_bindings"], prepared["anchors"], strict=True)
        )
    ):
        raise ValueError("retained W public binding/anchor mismatch")
    denominator = count * (count - 1) // 2
    tables = {name: _dict(value) for name, value in data["tables"].items()}
    expected_names = {
        f"{binding}/{n}/{construction}"
        for binding, n in (
            ("fixed", 4),
            ("fixed", 8),
            ("fixed", 16),
            ("derived", 4),
            ("derived", 8),
        )
        for construction in ("BindingOnly", "HistoryFeedback", "HiddenState")
    }
    if set(tables) != expected_names:
        raise ValueError("retained W block must contain the fifteen planned tables")
    expected_series: dict[str, Sequence[int]] = {
        "anchor-only": prepared["anchors"],
        "anchor+XOF12": [
            (a << 12) | (x >> 4)
            for a, x in zip(prepared["anchors"], prepared["xof16"], strict=True)
        ],
        "XOF16/for-4x4": prepared["xof16"],
        "XOF16/for-8x2": prepared["xof16"],
    }
    summaries, crossings = {}, []
    for name, table in tables.items():
        table["widths"] = _dict(table["widths"])
        n, construction, binding = table["widths"]["n"], table["construction"], table["binding"]
        key_binding, key_n, key_construction = name.split("/")
        ks = (1, 2, 3, 4) if int(key_n) == 4 else (1, 2) if int(key_n) == 8 else (1,)
        if (
            binding != key_binding
            or n != int(key_n)
            or construction != key_construction
            or table["widths"] != {"n": int(key_n), "h": int(key_n), "pbits": 16}
            or table["t"] != 2
            or tuple(table["k_values"]) != ks
            or any(type(k) is not int for k in table["k_values"])
            or table["indices"] != 2 + max(ks)
        ):
            raise ValueError("retained W table geometry/metadata differs from its frozen key")
        if any(
            type(value) is not int or not 0 <= value < (1 << n)
            for field in ("states", "histories")
            for value in table[field]
        ):
            raise ValueError("retained W state exceeds its declared width")
        for k in table["k_values"]:
            values = _window_values(table, count, k)
            if binding == "fixed" and (n, k) in ((4, 4), (8, 2)):
                expected_series[f"fixed/{n}/{k}/{construction}"] = values
            summary: dict[str, Any] = class_summary(values)
            summaries[f"{name}/{k}"] = summary
            dims = {"binding": binding, "n": n, "k": k, "construction": construction}
            _point(
                points,
                record,
                "F3",
                "refinement",
                "collision_probability",
                summary["collision_pairs"] / denominator,
                "probability",
                series=construction,
                x=k,
                x_units="states k",
                **dims,
            )
            if binding == "fixed" and n * k in (8, 16):
                _point(
                    points,
                    record,
                    "F3",
                    "equal width",
                    "collision_probability",
                    summary["collision_pairs"] / denominator,
                    "probability",
                    series=construction,
                    x=n * k,
                    x_units="output bits",
                    **dims,
                )
            if binding == "derived" and (n, k) in ((4, 1), (4, 2), (4, 3), (8, 1)):
                anchored_values = _window_values(table, count, k, prepared["anchors"])
                anchored: dict[str, Any] = class_summary(anchored_values)
                if (n, k) == (4, 3):
                    expected_series[f"derived/anchor+4x3/{construction}"] = anchored_values
                summaries[f"{name}/{k}/anchor"] = anchored
                _point(
                    points,
                    record,
                    "F3",
                    "anchor comparison",
                    "collision_probability",
                    anchored["collision_pairs"] / denominator,
                    "probability",
                    series=construction,
                    x=4 + n * k,
                    x_units="output bits",
                    representation="A+W",
                    **dims,
                )
            if binding == "fixed":
                # This window's online logical cost, independent of memoization
                # and the maximal trace retained for other k values.
                calls = (table["t"] + k - 1) * (2 if construction == "HistoryFeedback" else 1)
                _point(
                    points,
                    record,
                    "F7",
                    "reduced work/discrimination",
                    "collision_probability",
                    summary["collision_pairs"] / denominator,
                    "probability",
                    series=construction,
                    x=calls,
                    x_units="logical transition calls/candidate",
                    **dims,
                )
        for k in table["k_values"]:
            previous = summaries[f"{name}/{k}"]["collision_pairs"]
            following = summaries.get(f"{name}/{k + 1}", {}).get("collision_pairs")
            if following is not None:
                if following > previous:
                    raise ValueError("a longer retained window increased collision pairs")
                _point(
                    points,
                    record,
                    "F3",
                    "refinement",
                    "resolvable_log2_collision_gain",
                    math.log2(previous / following) if previous and following else None,
                    "log2 collision-count ratio (no pseudocount)",
                    series=construction,
                    x=k,
                    x_units="states k to k+1",
                    binding=binding,
                    n=n,
                    k=k,
                )
        for index in range(table["indices"]):
            tuples = []
            for position in range(count):
                offset = position * table["indices"] + index
                p = (
                    prepared["fixed_binding"]
                    if binding == "fixed"
                    else prepared["derived_bindings"][position]
                )
                tuples.append((p, table["states"][offset], table["histories"][offset], offset))
            visible = _pairs([(p, s) for p, s, _h, _o in tuples])
            full = _pairs([(p, s, h) for p, s, h, _o in tuples])
            distinct = visible - full
            row = {
                "table": name,
                "index": index,
                "visible_same_binding_pairs": visible,
                "full_same_binding_pairs": full,
                "distinct_history_crossing_pairs": distinct,
            }
            if index + 1 < table["indices"]:
                for label, fields in (("next_visible", ("s",)), ("next_full", ("h", "s"))):
                    nxt = [
                        (
                            p,
                            s,
                            *((table["histories"][o + 1],) if "h" in fields else ()),
                            table["states"][o + 1],
                        )
                        for p, s, _h, o in tuples
                    ]
                    refined = [
                        (
                            p,
                            s,
                            h,
                            *((table["histories"][o + 1],) if "h" in fields else ()),
                            table["states"][o + 1],
                        )
                        for p, s, h, o in tuples
                    ]
                    matches = _pairs(nxt) - _pairs(refined)
                    row[label + "_matches"] = matches
                    _point(
                        points,
                        record,
                        "F2",
                        "coalescence" if label == "next_full" else "visible persistence",
                        label + "_given_distinct_history_crossing",
                        matches / distinct if distinct else None,
                        "conditional probability",
                        series=construction,
                        x=index,
                        x_units="absolute round index",
                        binding=binding,
                        n=n,
                    )
            crossings.append(row)
    if set(data["search_series"]) != set(expected_series) or len(expected_series) != 13:
        raise ValueError("retained W requires exactly the thirteen planned search series")
    for name, values in data["search_series"].items():
        if len(values) != count or list(values) != list(expected_series[name]):
            raise ValueError("retained W search series differs from its persisted projection")
    expected_searches = {(name, index) for name in expected_series for index in range(16)}
    seen_searches = set()
    for search in data["searches"]:
        identity = (search["series"], search["permutation_index"])
        if (
            type(search["permutation_index"]) is not int
            or identity not in expected_searches
            or identity in seen_searches
            or search["status"] not in ("completed", "no-match")
            or type(search["evaluated_candidates"]) is not int
            or not 2 <= search["evaluated_candidates"] <= count
            or (search["status"] == "no-match" and search["evaluated_candidates"] != count)
        ):
            raise ValueError("retained W search identity/terminal/candidate count is invalid")
        seen_searches.add(identity)
    if seen_searches != expected_searches:
        raise ValueError("retained W requires all 208 unique series/permutation pairs")
    anchors = prepared["anchors"]
    anchor_pairs = _pairs(anchors)
    _point(
        points,
        record,
        "F3",
        "anchor comparison",
        "collision_probability",
        anchor_pairs / denominator,
        "probability",
        series="AnchorOnly",
        x=4,
        x_units="output bits",
        representation="A",
    )
    for bits in (4, 8, 12, 16):
        values = [value >> (16 - bits) for value in prepared["xof16"]]
        if bits in (8, 16):
            _point(
                points,
                record,
                "F3",
                "equal width",
                "collision_probability",
                _pairs(values) / denominator,
                "probability",
                series="DirectXOF",
                x=bits,
                x_units="output bits",
                bits=bits,
            )
        if bits in (4, 8, 12):
            joined = [(a << bits) | value for a, value in zip(anchors, values, strict=True)]
            _point(
                points,
                record,
                "F3",
                "anchor comparison",
                "collision_probability",
                _pairs(joined) / denominator,
                "probability",
                series="DirectXOF",
                x=4 + bits,
                x_units="output bits",
                representation="A+XOF",
                bits=bits,
            )
    # Exact finite second-preimage probabilities at declared queries, not a
    # simulated attack and not an interpolated full-width security curve.
    finite = []
    queries = sorted({0, min(1, count - 1), min(16, count - 1), min(256, count - 1), count - 1})
    for name, values in data.get("search_series", {}).items():
        for q in queries:
            probability = finite_second_preimage_survival(values, q)
            finite.append(
                {
                    "series": name,
                    "q": q,
                    "numerator": probability.numerator,
                    "denominator": probability.denominator,
                }
            )
    return {
        "candidate_count": count,
        "summaries": summaries,
        "crossings": crossings,
        "finite_second_preimage": finite,
        "anchor_pairs": anchor_pairs,
    }


def _trajectory(record: dict[str, Any], points: list[dict[str, Any]]) -> None:
    data = record["data"]
    if record["parameters"]["section"] == "T1":
        for cell in data["cells"]:
            for construction, treatment in cell["treatments"].items():
                for key, panel in (
                    ("visible_classes", "visible persistence"),
                    ("dynamic_pair_classes", "matched hidden state"),
                ):
                    _point(
                        points,
                        record,
                        "F2",
                        panel,
                        "collision_probability",
                        treatment[key]["collision_probability"],
                        "probability",
                        series=construction,
                        x=cell["h"],
                        x_units="history bits",
                        n=cell["n"],
                        h=cell["h"],
                        interpretation="intervened states; not reachable trajectories",
                    )
    else:
        for construction, treatment in data["treatments"].items():
            _point(
                points,
                record,
                "F2",
                "binding",
                "collision_probability",
                treatment["visible_classes"]["collision_probability"],
                "probability",
                series=construction,
                pbits=data["pbits"],
                interpretation="different P is not full-state coalescence",
            )


def _dependency(record: dict[str, Any], points: list[dict[str, Any]]) -> None:
    data, section = record["data"], record["parameters"]["section"]
    if section == "D1-D2":
        for name, pair in data["pairs"].items():
            _point(
                points,
                record,
                "F4",
                "Hamming",
                "changed_bits",
                pair["projection"]["changed_bits"],
                "changed bits / 512-bit projection",
                series=name,
            )
            if name in SUITES:
                reference = data["pairs"]["SHAKE256-512"]["projection"]["changed_bits"]
                _point(
                    points,
                    record,
                    "F4",
                    "Hamming",
                    "paired_difference_from_xof",
                    pair["projection"]["changed_bits"] - reference,
                    "changed-bit difference from paired XOF",
                    series=name,
                )
            derived = pair.get("derived_D2")
            if derived:
                for row in derived["state_by_absolute_index"]:
                    _point(
                        points,
                        record,
                        "F4",
                        "rounds",
                        "native_normalized_hamming",
                        row["normalized"],
                        "fraction native bits",
                        series=name,
                        x=row["index"],
                        x_units="matched absolute round index",
                    )
    elif section == "D3":
        for name, treatment in data["treatments"].items():
            for i, row in enumerate(treatment["changed_bits_matrix"]):
                for j, value in enumerate(row):
                    _point(
                        points,
                        record,
                        "F4",
                        "intervention matrix",
                        "changed_bits",
                        value,
                        "changed bits / 512",
                        series=name,
                        x=i * 4 + j,
                        x_units="input component x output branch",
                        input_component=i,
                        output_branch=j,
                    )
    elif section == "D4":
        for scenario, summaries in data["summaries"].items():
            denominator = data["frames"] * (data["frames"] - 1) // 2
            for representation in ("VectorOutput", "WideFold", "ScalarFold"):
                value = (
                    summaries[representation]["collision_pairs"] / denominator
                    if denominator
                    else None
                )
                _point(
                    points,
                    record,
                    "F4",
                    "degradation",
                    "collision_probability",
                    value,
                    "probability",
                    series=representation,
                    scenario=scenario,
                )
            _point(
                points,
                record,
                "F4",
                "fold",
                "additional_collision_pairs",
                summaries["fold_additional_collision_pairs"],
                "pairs (WideFold minus VectorOutput)",
                series="WideFold",
                scenario=scenario,
            )


def _adaptivity(record: dict[str, Any], points: list[dict[str, Any]]) -> None:
    data, section = record["data"], record["parameters"]["section"]
    if section == "A1":
        for index, row in enumerate(data["preparations"]):
            _point(
                points,
                record,
                "F6",
                "parameter selection",
                "depth_r",
                row["r"],
                "transitions r=t+k-1",
                candidate=index,
            )
        for stratum, field in (("low r<=6", "low_r_count"), ("high r>=32", "high_r_count")):
            _point(
                points,
                record,
                "F6",
                "parameter selection",
                "stratum_fraction",
                data[field] / len(data["preparations"]),
                "fraction candidates",
                stratum=stratum,
            )
    elif section == "A2":
        _point(
            points,
            record,
            "F6",
            "parameter selection",
            "selected_over_unscreened_wall_ratio",
            data["selected_over_unscreened_wall_ratio"],
            "ratio including screening; successful blocks only",
            censored=data["status"] == "censored",
        )
        _point(
            points,
            record,
            "F6",
            "parameter selection",
            "examined_candidates",
            data["examined_candidates"],
            "candidates (censored if no cheap candidate)",
            censored=data["status"] == "censored",
        )
    elif section == "A3":
        arrays = data["arrays"]
        for name in ("Fixed", "ValuesOnly", "Adaptive"):
            values = arrays[name + "_frame_sha256"]
            count, width = values["shape"]
            hashes = values["data"]
            if len(hashes) != count * width or width != 32:
                raise ValueError("retained A3 hash shape mismatch")
            image = len({hashes[i : i + 32] for i in range(0, len(hashes), 32)})
            _point(
                points,
                record,
                "F6",
                "history/layout",
                "frame_hash_image_size",
                image,
                "distinct SHA-256 frame fingerprints (not collision proof)",
                series=name,
                histories=count,
            )


def _performance(record: dict[str, Any], points: list[dict[str, Any]]) -> None:
    data, parameters = record["data"], record["parameters"]
    metrics, section = data["metrics"], parameters["section"]
    if section == "instrumentation":
        for phase, value in metrics.get("phase_exclusive_instrumented_wall_ns", {}).items():
            _point(
                points,
                record,
                "F6",
                "decomposition",
                "instrumented_phase_wall_ns",
                value,
                "ns (observer overhead included)",
                phase=phase,
            )
        for row in metrics.get("primitive_counts", []):
            _point(
                points,
                record,
                "F6",
                "decomposition",
                "primitive_calls",
                row["calls"],
                "calls (untimed instrumented pass)",
                phase=row["phase"],
                algorithm=row["algorithm"],
                domain=row["domain"],
            )
        return
    if section in ("P1", "P5", "P6", "P7", "P8"):
        for metric, panel, units in (
            ("wall_time_ns", "latency", "ns/operation"),
            ("throughput_mib_s", "throughput", "MiB/s"),
            ("rss_peak_bytes", "memory/spool", "bytes (fresh worker peak RSS)"),
            (
                "rss_aggregate_sample_peak_bytes",
                "memory/spool",
                "bytes (sampled aggregate RSS peak)",
            ),
            ("spool_highwater_bytes", "memory/spool", "bytes (spool highwater)"),
            ("source_read_bytes", "memory/spool", "bytes read"),
        ):
            if metrics.get(metric) is not None:
                _point(points, record, "F5", panel, metric, metrics[metric], units)
    if section in ("P2", "P3", "P4"):
        _point(
            points,
            record,
            "F6",
            "depth/window" if section == "P4" else "decomposition",
            "wall_time_ns",
            metrics["wall_time_ns"],
            "ns/operation; research mode" if section == "P4" else "ns/operation",
        )
    if section == "P1":
        for metric, panel, units in (
            ("rss_peak_bytes", "latency/RSS", "bytes peak RSS"),
            ("output_bytes", "latency/evidence bytes", "bytes serialized evidence"),
        ):
            if metrics.get(metric) is not None:
                _point(
                    points,
                    record,
                    "F7",
                    panel,
                    metric,
                    metrics[metric],
                    units,
                    x=metrics["wall_time_ns"],
                    x_units="ns/operation",
                )


def observations(
    records: Sequence[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, str]]:
    """Derive from persisted data only; malformed blocks are preserved as issues."""
    points: list[dict[str, Any]] = []
    windows, issues = {}, {}
    for record in records:
        block_points: list[dict[str, Any]] = []
        try:
            battery = record["battery"]
            if battery == "W":
                windows[record["block_id"]] = _window(record, block_points)
            elif battery == "T":
                _trajectory(record, block_points)
            elif battery == "D":
                _dependency(record, block_points)
            elif battery == "A":
                _adaptivity(record, block_points)
            elif battery == "P":
                _performance(record, block_points)
            elif battery != "C":
                raise ValueError("unknown battery")
            points.extend(block_points)
        except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError) as error:
            windows.pop(record["block_id"], None)
            issues[record["block_id"]] = f"{type(error).__name__}: {error}"
    return points, windows, issues


def aggregate(points: Sequence[dict[str, Any]], *, seed: bytes) -> list[dict[str, Any]]:
    """Equal-weight independent-block means; derived pairs/bits are not samples."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for point in points:
        # Candidate-level A1 rows stay inside their context cluster.
        dimensions = {k: v for k, v in point["dimensions"].items() if k != "candidate"}
        condition = _condition(dimensions)
        key = _condition(
            {k: point[k] for k in ("figure", "panel", "metric", "series", "units", "x_units")},
            condition=condition,
            x=point["x"] if point["figure"] != "F7" else 0,
        )
        grouped[key].append(point)
    batches: dict[str, dict[str, list[float]]] = {}
    for key, rows in sorted(grouped.items()):
        clusters: dict[str, list[float]] = defaultdict(list)
        for row in rows:
            if row["value"] is not None:
                clusters[row["block_id"]].append(row["value"])
        if clusters:
            batches["y/" + key] = clusters
        if rows[0]["figure"] == "F7":
            batches["x/" + key] = {
                key_id: [row["x"] for row in rows if row["block_id"] == key_id]
                for key_id in sorted({row["block_id"] for row in rows})
            }
    estimates = cluster_mean_intervals(batches, seed=seed, label="report/mean")
    result = []
    for key, rows in sorted(grouped.items()):
        first = rows[0]
        summary = estimates.get(
            "y/" + key,
            {
                "estimate": None,
                "interval": None,
                "clusters": 0,
                "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            },
        )
        x_summary = estimates.get("x/" + key)
        result.append(
            {
                **{
                    k: first[k]
                    for k in (
                        "figure",
                        "panel",
                        "metric",
                        "series",
                        "units",
                        "x_units",
                        "sampling_unit",
                    )
                },
                "condition": json.loads(key)["condition"],
                "x": fmean(row["x"] for row in rows),
                "x_interval": x_summary["interval"] if x_summary else None,
                **summary,
                "source_ids": sorted({row["block_id"] for row in rows}),
                "unavailable_units": len({row["block_id"] for row in rows if row["value"] is None}),
                "uncertainty": "pointwise 95% percentile bootstrap; whole independent blocks; 10000 resamples",
            }
        )
    return result


def _selected(expected: Mapping[str, dict[str, Any]], section: str, **selection: Any) -> list[str]:
    return [
        key
        for key, block in expected.items()
        if block["parameters"].get("section") == section
        and all(block["parameters"].get(name) == value for name, value in selection.items())
    ]


def primary_tests(
    records: Sequence[dict[str, Any]],
    expected: Mapping[str, dict[str, Any]],
    windows: Mapping[str, Any],
) -> list[dict[str, Any]]:
    inputs: dict[str, list[dict[str, Any]]] = {name: [] for name in PRIMARY_IDS}
    for record in records:
        key, data, section = record["block_id"], record["data"], record["parameters"]["section"]
        base = {"block_id": key, "status": record["status"]}
        try:
            if section == "T1":
                cells = [cell for cell in data["cells"] if cell["n"] == cell["h"] == 8]
                if len(cells) != 1 or cells[0]["histories"] != 256:
                    raise ValueError("primary T1 cell is incomplete")
                treatments = cells[0]["treatments"]
                metrics = {
                    "C_" + label: treatments[name]["visible_classes"]["collision_pairs"]
                    for label, name in (
                        ("binding", "BindingOnly"),
                        ("history", "HistoryFeedback"),
                        ("hidden", "HiddenState"),
                    )
                }
                for hypothesis in ("H1", "H2"):
                    inputs[hypothesis].append({**base, "metrics": metrics})
            elif record["battery"] == "W":
                window = windows[key]
                if window["candidate_count"] != 4096 or list(
                    data["prepared"]["candidates"]
                ) != list(range(4096)):
                    raise ValueError("primary W requires all 4096 candidates")
                summaries = window["summaries"]
                inputs["H3"].append(
                    {
                        **base,
                        "metrics": {
                            "C_binding": summaries["fixed/8/BindingOnly/2"]["collision_pairs"],
                            "C_history": summaries["fixed/8/HistoryFeedback/2"]["collision_pairs"],
                        },
                    }
                )
                inputs["H4"].append(
                    {
                        **base,
                        "metrics": {
                            "C_anchor": window["anchor_pairs"],
                            "C_anchor_window": summaries["derived/4/HistoryFeedback/2/anchor"][
                                "collision_pairs"
                            ],
                        },
                    }
                )
                prepared = data["prepared"]
                xof = [
                    (a << 12) | (value >> 4)
                    for a, value in zip(prepared["anchors"], prepared["xof16"], strict=True)
                ]
                inputs["H5"].append(
                    {
                        **base,
                        "metrics": {
                            "C_anchor_xof": _pairs(xof),
                            "C_anchor_window": summaries["derived/4/HistoryFeedback/3/anchor"][
                                "collision_pairs"
                            ],
                        },
                    }
                )
            elif section == "D3":
                inputs["H6"].append(
                    {
                        **base,
                        "metrics": {
                            "off_diagonal_changed_bits": data["treatments"]["VectorCoupled"][
                                "off_diagonal_changed_bits_sum"
                            ]
                        },
                    }
                )
            elif (
                section == "D1-D2"
                and record["parameters"].get("size") == 128
                and record["parameters"].get("corpus") == "uniform"
            ):
                for hypothesis, suite in zip(("H7", "H8", "H9"), SUITES, strict=True):
                    inputs[hypothesis].append(
                        {
                            **base,
                            "metrics": {
                                "sigma_changed_bits": data["pairs"][suite]["projection"][
                                    "changed_bits"
                                ],
                                "xof_changed_bits": data["pairs"]["SHAKE256-512"]["projection"][
                                    "changed_bits"
                                ],
                            },
                        }
                    )
        except (KeyError, TypeError, ValueError, IndexError):
            # Missing input remains missing; never substitute an observed negative.
            continue
    results: list[dict[str, Any]] = []
    for name in PRIMARY_IDS:
        selected = (
            _selected(expected, "T1")
            if name in ("H1", "H2")
            else _selected(expected, "shared-tables")
            if name in ("H3", "H4", "H5")
            else _selected(expected, "D3")
            if name == "H6"
            else _selected(expected, "D1-D2", size=128, corpus="uniform")
        )
        planned = 40 if name in PRIMARY_IDS[:6] else 400
        if len(selected) != planned:
            results.append(
                {
                    "hypothesis": name,
                    "status": "unavailable",
                    "reason": "manifest does not contain the full frozen primary contrast",
                    "p_value": 1.0,
                    "observed_blocks": len(inputs[name]),
                    "planned_blocks": planned,
                }
            )
        else:
            function = binomial_contrast if planned == 40 else tost_contrast
            results.append(function(name, inputs[name], expected_blocks=selected))
    return list(adjust_primary_family({row["hypothesis"]: row for row in results}).values())


def _paired_performance(records: Sequence[dict[str, Any]], *, seed: bytes) -> list[dict[str, Any]]:
    """Pair by frozen input/context index, never by order of available results."""
    grouped: dict[str, list[tuple[dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    for row in records:
        p = row["parameters"]
        if row["battery"] != "P" or p["section"] not in ("P2", "P3", "P7", "P8"):
            continue
        candidates = [
            other
            for other in records
            if other["battery"] == "P"
            and other["parameters"].get("suite") == p.get("suite")
            and other["parameters"].get("size") == p.get("size")
            and other.get("independent_index") == row.get("independent_index")
            and other["parameters"]["section"] == ("P8" if p["section"] == "P8" else "P1")
            and (p["section"] != "P8" or other["parameters"].get("backends") == "serial")
        ]
        if row.get("independent_index") is None or len(candidates) != 1:
            continue
        baseline = candidates[0]
        a, b = row["data"]["metrics"], baseline["data"]["metrics"]
        if a.get("input_sha256") != b.get("input_sha256") or a.get("context_hex") != b.get(
            "context_hex"
        ):
            continue
        if p["section"] == "P8" and a.get("output_sha256") != b.get("output_sha256"):
            continue
        grouped[_condition(p)].append((row, baseline))
    result = []
    for key, pairs in sorted(grouped.items()):
        params = json.loads(key)
        inverse = params["section"] == "P8"
        numerator = [pair[1 if inverse else 0]["data"]["metrics"]["wall_time_ns"] for pair in pairs]
        denominator = [
            pair[0 if inverse else 1]["data"]["metrics"]["wall_time_ns"] for pair in pairs
        ]
        interval = paired_bootstrap_ratio_interval(
            numerator, denominator, seed=seed, label="paired/" + key
        )
        result.append(
            {
                "figure": "F5" if inverse else "F6",
                "panel": "speedup" if inverse else "decomposition",
                "metric": "speedup" if inverse else "control_over_sigma_ratio",
                "series": params["suite"],
                "condition": key,
                "x": 0,
                "x_units": "condition",
                "estimate": sum(numerator) / sum(denominator),
                "units": "serial/backend wall ratio" if inverse else "control/Sigma wall ratio",
                "interval": asdict(interval),
                "clusters": len(pairs),
                "source_ids": sorted({item["block_id"] for pair in pairs for item in pair}),
                "sampling_unit": "paired benchmark block",
                "bootstrap_replicates": BOOTSTRAP_REPLICATES,
                "unavailable_units": 0,
                "uncertainty": "paired cluster percentile 95%; ratio of sums; 10000 resamples",
            }
        )
        if inverse:
            workers = (
                1
                if params.get("backends") == "serial"
                else int(params["backends"].rsplit("-", 1)[1])
            )
            result.append(
                {
                    **result[-1],
                    "metric": "parallel_efficiency",
                    "estimate": result[-1]["estimate"] / workers,
                    "units": "speedup / workers",
                    "interval": {
                        "lower": interval.lower / workers,
                        "upper": interval.upper / workers,
                        "level": interval.level,
                    },
                }
            )
    return result


def search_survival(records: Sequence[dict[str, Any]], *, seed: bytes) -> list[dict[str, Any]]:
    """KM/Q50/RMST, resampling contexts containing all their permutations."""
    series: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(dict)
    caps_by_id: dict[str, int] = {}
    for record in records:
        if record["battery"] == "A" and record["parameters"]["section"] == "A2":
            data = record["data"]
            name = "A2/" + record["parameters"]["suite"]
            series[name][record["block_id"]] = [
                {
                    "status": "completed" if data["status"] == "completed" else "no-match",
                    "evaluated_candidates": data["examined_candidates"],
                }
            ]
            caps_by_id[record["block_id"]] = 40
            continue
        if record["battery"] != "W":
            continue
        caps_by_id[record["block_id"]] = len(record["data"]["prepared"]["candidates"])
        for row in record["data"].get("searches") or []:
            if row["status"] not in ("completed", "no-match"):
                continue  # timeout/error is not scientific censoring/no-match
            series[row["series"]].setdefault(record["block_id"], []).append(row)
    summaries = []
    resamples: dict[tuple[str, ...], list[list[int]]] = {}
    for name, clusters in sorted(series.items()):
        ids = sorted(clusters)
        rows = [row for key in ids for row in clusters[key]]
        times = [row["evaluated_candidates"] for row in rows]
        events = [row["status"] == "completed" for row in rows]
        caps = {caps_by_id[key] for key in ids}
        if len(caps) != 1:
            raise ValueError("search survival requires a common frozen candidate cap")
        tau = next(iter(caps))
        curve = kaplan_meier(times, events)
        unit_ids = tuple(ids)
        identity = hashlib.sha256(canonical_json(unit_ids)).hexdigest()
        if unit_ids not in resamples:
            rng = SeedStream(seed, "bootstrap", ("search/units/" + identity).encode())
            resamples[unit_ids] = [
                [rng.randbelow(len(ids)) for _ in ids]
                for _ in range(1 if len(ids) == 1 else BOOTSTRAP_REPLICATES)
            ]
        draws: dict[str, list[float]] = {"q50": [], "rmst": []}
        # Context clusters, including every paired permutation, remain intact.
        for indices in resamples[unit_ids]:
            sample = [row for index in indices for row in clusters[ids[index]]]
            points = kaplan_meier(
                [row["evaluated_candidates"] for row in sample],
                [row["status"] == "completed" for row in sample],
            )
            q50 = km_q50(points)
            draws["q50"].append(float(q50) if q50 is not None else math.inf)
            try:
                draws["rmst"].append(km_rmst(points, tau=tau))
            except ValueError:
                draws["rmst"].append(math.inf)
        if len(ids) == 1:
            draws = {key: values * BOOTSTRAP_REPLICATES for key, values in draws.items()}
        bounds = {}
        for statistic, values in draws.items():
            values.sort()
            # Conservative order-statistic percentiles; infinity stays present.
            lower, upper = values[249], values[9749]
            bounds[statistic] = {
                "lower": lower if math.isfinite(lower) else None,
                "upper": upper if math.isfinite(upper) else None,
            }
            if statistic == "rmst" and not all(math.isfinite(value) for value in values):
                bounds[statistic] = {"lower": None, "upper": None}
        summaries.append(
            {
                "series": name,
                "battery": "A" if name.startswith("A2/") else "W",
                "shared_resampling_unit_set_sha256": identity,
                "source_ids": ids,
                "clusters": len(ids),
                "searches": len(rows),
                "censored": events.count(False),
                "curve": [asdict(point) for point in curve],
                "q50": km_q50(curve),
                "rmst": km_rmst(curve, tau=tau),
                "tau": tau,
                "intervals": bounds,
                "bootstrap_replicates": BOOTSTRAP_REPLICATES,
                "uncertainty": "pointwise descriptive; context bootstrap retains all permutations and nonestimable draws",
                "duplicate_reference": name.startswith("XOF16/"),
            }
        )
    return summaries


def _json(path: Path, value: Any) -> None:
    path.write_bytes(
        json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False).encode()
        + b"\n"
    )


def diagnostics(records: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Retain censoring, exposure and counting diagnostics beside estimands."""
    rows: list[dict[str, Any]] = []
    for record in records:
        data, section = record["data"], record["parameters"]["section"]
        base = {
            "block_id": record["block_id"],
            "parameters": record["parameters"],
            "status": record["status"],
        }
        if section == "D1-D2":
            rows.extend(
                {**base, "suite": suite, "D2": pair["derived_D2"]}
                for suite, pair in data["pairs"].items()
                if "derived_D2" in pair
            )
        elif section == "A1":
            rows.append(
                {
                    **base,
                    "joint_counts": data.get("joint_counts"),
                    "low_r_count": data["low_r_count"],
                    "high_r_count": data["high_r_count"],
                    "preparations": data["preparations"],
                }
            )
        elif section == "A2":
            rows.append(
                {**base, **{key: value for key, value in data.items() if key != "continuations"}}
            )
        elif section == "shared-tables":
            rows.append(
                {
                    **base,
                    **{
                        key: data.get(key)
                        for key in (
                            "logical_transitions",
                            "physical_transitions",
                            "logical_transition_primitive_calls",
                            "physical_transition_primitive_calls",
                        )
                    },
                }
            )
        elif record["battery"] == "P":
            rows.append(
                {
                    **base,
                    "metrics": {
                        key: value
                        for key, value in data["metrics"].items()
                        if not key.endswith("_hex")
                    },
                }
            )
    return rows


def _csv(
    path: Path, rows: Sequence[Mapping[str, Any]], *, metadata: Mapping[str, Any] | None = None
) -> None:
    if metadata is not None:
        rows = [{**metadata, **row} for row in rows] or [{**metadata, "status": "unavailable"}]
    columns = sorted({key for row in rows for key in row}) or ["status"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    key: json.dumps(value, ensure_ascii=False, sort_keys=True)
                    if isinstance(value, (dict, list, tuple))
                    else value
                    for key, value in row.items()
                }
            )


def _render(
    plan: Mapping[str, Any],
    summaries: Sequence[dict[str, Any]],
    searches: Sequence[dict[str, Any]],
    output: Path,
    *,
    label: str,
    cov: Mapping[str, Any],
) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    artifacts = []
    for specification in plan["figures"]:
        figure_id, panels = specification["id"], specification["panels"]
        rows = [row for row in summaries if row["figure"] == figure_id]
        facets = {
            panel: sorted({(row["metric"], row["units"]) for row in rows if row["panel"] == panel})
            or [("", "")]
            for panel in panels
        }
        height = max(map(len, facets.values()))
        fig, axes = plt.subplots(
            height, len(panels), figsize=(5 * len(panels), 3.8 * height + 1), squeeze=False
        )
        for column, panel in enumerate(panels):
            for level in range(height):
                ax = axes[level][column]
                if level >= len(facets[panel]):
                    ax.set_axis_off()
                    continue
                metric, units = facets[panel][level]
                ax.set_title(panel + ("\n" + metric if metric else ""), fontsize=9)
                selected = [
                    row
                    for row in rows
                    if row["panel"] == panel and row["metric"] == metric and row["units"] == units
                ]
                if figure_id == "F1":
                    text = {
                        "binding": "message + context\n↓\nanchor A + persistent P\n↓\nparameters and initialization",
                        "history": "(P, Hᵢ, Sᵢ, i)\n↓ history/layout/transition\n(Hᵢ₊₁, Sᵢ₊₁)\nP remains fixed",
                        "three dynamics": "Sigma-Wide: scalar history\nSigma-Deep: four branches + fold\nSigma-DeepVector: four-component state\n\nReduced causal controls are separate",
                    }[panel]
                    ax.text(0.5, 0.5, text, ha="center", va="center", transform=ax.transAxes)
                    ax.axis("off")
                elif (
                    figure_id == "F3"
                    and panel == "generic search"
                    and any(search["battery"] == "W" for search in searches)
                ):
                    for index, search in enumerate(
                        search for search in searches if search["battery"] == "W"
                    ):
                        curve = search["curve"]
                        ax.step(
                            [0] + [point["time"] for point in curve],
                            [1] + [point["survival"] for point in curve],
                            where="post",
                            color=CONTROL_COLOR,
                            linestyle=("-", "--", ":", "-.")[index % 4],
                            marker=("o", "s", "^", "D")[index % 4],
                            markersize=3,
                            label=search["series"],
                        )
                        for point in curve:
                            if point["censored"]:
                                ax.plot(
                                    point["time"],
                                    point["survival"],
                                    marker="|",
                                    color=CONTROL_COLOR,
                                    markersize=7,
                                )
                        interval = search["intervals"]["q50"]
                        if (
                            search["q50"] is not None
                            and interval["lower"] is not None
                            and interval["upper"] is not None
                        ):
                            ax.errorbar(
                                search["q50"],
                                0.5,
                                xerr=[
                                    [max(0, search["q50"] - interval["lower"])],
                                    [max(0, interval["upper"] - search["q50"])],
                                ],
                                color=CONTROL_COLOR,
                                marker=".",
                                capsize=2,
                            )
                    ax.set_xlabel("evaluated candidates (table search)")
                    ax.set_ylabel("P(no collision yet), KM")
                    ax.legend(fontsize=5)
                elif selected:
                    # Separate units/estimands categorically; no false curves through
                    # missing cells or incompatible quantities.
                    numeric_x = selected[0]["x_units"] != "condition"
                    legend_seen: dict[str, int] = {}
                    for index, row in enumerate(selected):
                        if row["estimate"] is None:
                            continue
                        interval = row.get("interval")
                        error = (
                            [
                                [max(0, row["estimate"] - interval["lower"])],
                                [max(0, interval["upper"] - row["estimate"])],
                            ]
                            if interval
                            else None
                        )
                        dimensions = json.loads(row["condition"])
                        excluded = {"section", "suite", "construction", "interpretation"}
                        if row["x_units"] == "history bits":
                            excluded.add("h")
                        if row["x_units"].startswith("states k"):
                            excluded.add("k")
                        legend_label = (
                            row["series"]
                            + " "
                            + ",".join(
                                f"{key}={value}"
                                for key, value in dimensions.items()
                                if key not in excluded
                            )
                        )
                        new_label = legend_label not in legend_seen
                        legend_seen.setdefault(legend_label, len(legend_seen))
                        ax.errorbar(
                            row["x"] if numeric_x else index,
                            row["estimate"],
                            yerr=error,
                            color=COLORS.get(row["series"], CONTROL_COLOR),
                            marker=tuple(MARKERS.values())[legend_seen[legend_label] % len(MARKERS)]
                            if numeric_x
                            else MARKERS.get(row["series"], "x"),
                            linestyle="none",
                            capsize=2,
                            label=legend_label if numeric_x and new_label else "_nolegend_",
                        )
                    labels = [
                        row["series"]
                        + " "
                        + ",".join(
                            f"{key}={value}"
                            for key, value in json.loads(row["condition"]).items()
                            if key not in ("suite", "section")
                        )
                        for row in selected
                    ]
                    if not numeric_x:
                        ax.set_xticks(range(len(selected)), labels, rotation=90, fontsize=5)
                    else:
                        ax.text(
                            0.02,
                            0.02,
                            "Marker identity/conditions: linked CSV/JSON",
                            transform=ax.transAxes,
                            fontsize=5,
                        )
                        ax.legend(fontsize=5)
                    ax.set_ylabel(units, fontsize=7)
                    ax.set_xlabel(
                        selected[0]["x_units"]
                        if numeric_x
                        else "observed conditions (full identities in CSV/JSON)",
                        fontsize=7,
                    )
                    unavailable = sum(row["estimate"] is None for row in selected)
                    if unavailable:
                        ax.text(
                            0.02,
                            0.98,
                            f"{unavailable} nonestimable condition(s); no substituted points",
                            transform=ax.transAxes,
                            va="top",
                            fontsize=6,
                        )
                    if figure_id == "F7":
                        ax.clear()
                        ax.set_title(panel, fontsize=9)
                        for row in selected:
                            if row["estimate"] is not None:
                                interval = row.get("interval")
                                error = (
                                    [
                                        [max(0, row["estimate"] - interval["lower"])],
                                        [max(0, interval["upper"] - row["estimate"])],
                                    ]
                                    if interval
                                    else None
                                )
                                ax.errorbar(
                                    row["x"],
                                    row["estimate"],
                                    yerr=error,
                                    xerr=[
                                        [max(0, row["x"] - row["x_interval"]["lower"])],
                                        [max(0, row["x_interval"]["upper"] - row["x"])],
                                    ]
                                    if row.get("x_interval")
                                    else None,
                                    color=COLORS.get(row["series"], CONTROL_COLOR),
                                    marker=MARKERS.get(row["series"], "x"),
                                    linestyle="none",
                                    capsize=2,
                                    label=row["series"] + " " + row["condition"],
                                )
                        ax.set_xlabel(selected[0]["x_units"], fontsize=7)
                        ax.set_ylabel(units, fontsize=7)
                        ax.legend(fontsize=4)
                    if figure_id == "F4" and panel == "Hamming":
                        ax.axhline(
                            256 if metric == "changed_bits" else 0,
                            linestyle="--",
                            color="black",
                            linewidth=0.8,
                            label="ideal mean (theory, dashed)",
                        )
                        ax.legend(fontsize=5)
                    elif figure_id == "F4" and panel == "rounds":
                        ax.axhline(
                            0.5,
                            linestyle="--",
                            color="black",
                            linewidth=0.8,
                            label="ideal Hamming fraction 0.5 (theory)",
                        )
                        ax.legend(fontsize=5)
                else:
                    ax.text(
                        0.5,
                        0.5,
                        "MISSING / UNAVAILABLE\nNo observed data for this panel",
                        transform=ax.transAxes,
                        ha="center",
                        va="center",
                    )
                    ax.set_axis_off()
        fig.suptitle(
            f"{figure_id} {specification['stem']} — {label}\ncoverage {cov['valid_count']}/{cov['expected_count']}; partial={not cov['exact_complete']}",
            fontsize=10,
        )
        fig.tight_layout(rect=(0, 0, 1, 0.94))
        stem = figure_id + "-" + specification["stem"]
        for extension in ("svg", "pdf", "png"):
            path = output / f"{stem}.{extension}"
            metadata = (
                {"Creator": SCHEMA, "CreationDate": None, "ModDate": None}
                if extension == "pdf"
                else {"Creator": SCHEMA, "Date": None}
                if extension == "svg"
                else {"Software": SCHEMA}
            )
            with matplotlib.rc_context({"svg.hashsalt": SCHEMA}):
                fig.savefig(path, dpi=300, metadata=metadata)
            artifacts.append(path.name)
        plt.close(fig)
    return artifacts


def report(
    records: Iterable[Mapping[str, Any]],
    manifest: Mapping[str, Any],
    output: Path | str,
    *,
    plan: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Consume verified records; write a new report directory, never acquire data."""
    if plan is None:
        plan = json.loads(Path(__file__).with_name("plan.json").read_text())
    seed = bytes.fromhex(manifest.get("bootstrap_seed_hex", manifest.get("master_seed_hex", "")))
    if len(seed) != 32:
        raise ValueError("report requires an explicit frozen 256-bit bootstrap seed")
    if hashlib.sha256(canonical_json(plan)).hexdigest() != manifest["plan_hash"]:
        raise ValueError("report plan differs from frozen manifest")
    output = Path(output)
    if output.exists():
        raise ValueError("report output must be new; preserved reports are immutable")
    cov, valid, expected = coverage(records, manifest)
    for row in valid:
        row["independent_index"] = expected[row["block_id"]].get("block")
    points, windows, issues = observations(valid)
    cov["analysis_issues"] = issues
    cov["exact_complete"] = cov["exact_complete"] and not issues
    usable = [row for row in valid if row["block_id"] not in issues]
    summaries = aggregate(points, seed=seed) + _paired_performance(usable, seed=seed)
    hypotheses = primary_tests(usable, expected, windows)
    searches = search_survival(usable, seed=seed)
    fixture = manifest.get("phase") == "fixture"
    label = (
        "SYNTHETIC DEVELOPMENT FIXTURE — NOT OBSERVATIONS"
        if fixture
        else f"{manifest['phase']} DATA — {'COMPLETE IDENTITY COVERAGE' if cov['exact_complete'] else 'PARTIAL / INCOMPLETE'}"
    )
    provenance = {
        "schema": SCHEMA,
        "label": label,
        "phase": manifest["phase"],
        "plan_hash": manifest["plan_hash"],
        "source_hash": manifest.get("source_hash"),
        "source_files": manifest.get("source_files", {}),
        "manifest_hash": manifest.get("manifest_hash"),
        "bootstrap_seed_hex": seed.hex(),
        "bootstrap_replicates": BOOTSTRAP_REPLICATES,
        "primary_family_size": 9,
        "acquisition_pass_claimed": False,
        "security_score": None,
        "synthetic_geometry": manifest.get("synthetic_geometry"),
    }
    csv_metadata = {
        "report_phase": manifest["phase"],
        "report_plan_hash": manifest["plan_hash"],
        "report_source_hash": manifest.get("source_hash"),
        "report_manifest_hash": manifest.get("manifest_hash"),
        "report_label": label,
        "coverage_file": "coverage.json",
        "coverage_exact_complete": cov["exact_complete"],
        "coverage_valid_blocks": cov["valid_count"],
        "coverage_expected_blocks": cov["expected_count"],
    }
    output.mkdir(parents=True)
    _json(output / "provenance.json", provenance)
    _json(output / "coverage.json", cov)
    _json(output / "primary-tests.json", hypotheses)
    _json(output / "descriptives.json", summaries)
    _csv(output / "descriptives.csv", summaries, metadata=csv_metadata)
    _json(output / "derived-observations.json", points)
    _csv(output / "derived-observations.csv", points, metadata=csv_metadata)
    _json(output / "secondary-diagnostics.json", diagnostics(usable))
    _json(output / "window-exact.json", windows)
    _json(output / "search-survival.json", searches)
    _csv(
        output / "search-survival.csv",
        [{key: value for key, value in row.items() if key != "curve"} for row in searches],
        metadata=csv_metadata,
    )
    for spec in plan["figures"]:
        rows = [row for row in summaries if row["figure"] == spec["id"]]
        payload = {**provenance, "figure": spec, "coverage": cov, "observations": rows}
        if spec["id"] == "F1":
            payload["specification_source_ids"] = [
                "specification/SIGMA.md",
                "experiments/REDUCED-MODEL.md",
            ]
        if spec["id"] == "F3":
            payload["search_survival"] = searches
        stem = spec["id"] + "-" + spec["stem"]
        _json(output / (stem + ".json"), payload)
        _csv(output / (stem + ".csv"), rows, metadata=csv_metadata)
    conformance = [
        {
            "block_id": row["block_id"],
            "parameters": row["parameters"],
            "status": row["status"],
            "reference_vectors": row["data"].get("reference_vectors", 0),
            "routes": len(row["data"].get("routes", [])),
            "negative_cases": len(row["data"].get("cases", [])),
            "mutation_trials": len(row["data"].get("trials", [])),
            "interpretation": "conformance only; no security certification",
        }
        for row in valid
        if row["battery"] == "C"
    ]
    table_rows = [
        conformance,
        [{"kind": "primary", **row} for row in hypotheses]
        + [
            {"kind": "secondary", **row} for row in summaries if row["figure"] in ("F2", "F3", "F4")
        ],
        [row for row in summaries if row["figure"] in ("F5", "F6", "F7")],
    ]
    for index, (name, rows) in enumerate(zip(plan["tables"], table_rows, strict=True), 1):
        stem = f"T{index}-{name}"
        _json(
            output / (stem + ".json"),
            {**provenance, "table": f"T{index}", "coverage": cov, "rows": rows},
        )
        _csv(output / (stem + ".csv"), rows, metadata=csv_metadata)
    _render(plan, summaries, searches, output, label=label, cov=cov)
    artifact_index = {
        path.name: {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size,
        }
        for path in sorted(output.iterdir())
    }
    _json(output / "evidence-index.json", {**provenance, "artifacts": artifact_index})
    return {
        "output": str(output),
        "coverage": cov,
        "hypotheses": hypotheses,
        "artifacts": artifact_index,
    }
