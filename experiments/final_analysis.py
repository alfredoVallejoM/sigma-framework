"""Locked SIGMA-FINAL estimators and evidence-bound scientific presentation."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import statistics
import subprocess
from collections import Counter, defaultdict
from dataclasses import asdict, fields, replace
from pathlib import Path
from typing import Any

from .common import canonical_json, derived_random, sha256_file
from .r14_analysis import FIGURES_V3 as HISTORICAL_FIGURES_V3
from .r14_analysis import TABLES_V3
from .r15_data import LEDGER_GENESIS, RunKeyV3
from .r15_estimators import (
    BOOTSTRAP_REPLICATES,
    IntervalV3,
    ScalingCellV3,
    bootstrap_mean_interval_v3,
    bootstrap_survival_statistic_v3,
    clopper_pearson_interval_v3,
    holm_adjust_v3,
    kaplan_meier_v3,
    km_q50_v3,
    km_rmst_v3,
    paired_bootstrap_ratio_interval_v3,
    pareto_frontier_v3,
    scaling_slope_v3,
    simultaneous_mean_band_v3,
    zero_event_upper_bound_v3,
)
from .r15_estimators import (
    _bootstrap_rng as _r15_bootstrap_rng,
)
from .r15_estimators import (
    _percentile as _r15_bootstrap_percentile,
)
from .r15_estimators import (
    bootstrap_scaling_slope_interval_v3 as bootstrap_scaling_slope_interval_v3,
)
from .r15_final_closure import (
    ENGINEERING_ATTACKS,
    _config_cells,
    _expected_runkeys,
    _load_verified_record,
)
from .r141_schema import ConfirmatoryRecordR141, config_from_dict_r141

SCIENTIFIC_STATUSES = {"success", "no-success", "censored"}

# Historical declarations remain intact; final captions describe the intervals actually computed.
_FIGURE_METADATA: dict[str, dict[str, Any]] = {
    "F02": {
        "uncertainty": "pointwise 95% replicate-bootstrap rates; exact CP only for the separate binary replicate endpoint; Holm not applied",
    },
    "F07": {
        "title": "Derived-parameter deviations and grinding",
        "transform": "pointwise means of saved maximum deviations and within-replicate work ratios; paired ratio of total costs reported separately",
        "uncertainty": "plotted pointwise 95%; simultaneous grinding mean bands and paired ratio-of-sums interval in adjacent analysis; joint multinomial band unavailable",
    },
    "F09": {
        "title": "Reduced fault controls and full-width diffusion",
        "fields": ("collision_pairs", "affected_branches", "normalized_hamming_mean"),
        "uncertainty": "plotted pointwise 95%; simultaneous reduced mean bands in adjacent analysis when complete; D1 Holm-adjusted p-values are separate",
    },
    "F14": {
        "fields": ("raw_stream_anomaly_rate",),
        "transform": "raw stream anomaly proportions; descriptive, without calibrated battery-family p-values",
        "uncertainty": "descriptive stream-level Clopper-Pearson 95%",
    },
    "F15": {
        "title": "Local conformance and terminal coverage",
        "attack_ids": (),
        "transform": "terminal status counts from the supplemental local acquisition",
    },
}
FIGURES_V3 = tuple(
    replace(spec, **_FIGURE_METADATA.get(spec.figure_id, {})) for spec in HISTORICAL_FIGURES_V3
)


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("scientific metric must be a number, excluding bool")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("scientific metric must be finite")
    return result


def _mean_interval(values: list[float], label: str) -> dict[str, float] | None:
    if not values:
        return None
    if min(values) == max(values):
        return asdict(IntervalV3(values[0], values[0], 0.95))
    return asdict(bootstrap_mean_interval_v3(values, label=label))


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    left = int(position)
    right = min(left + 1, len(ordered) - 1)
    return ordered[left] + (ordered[right] - ordered[left]) * (position - left)


def _quantile_interval(values: list[float], probability: float, label: str) -> dict[str, float]:
    if min(values) == max(values):
        return asdict(IntervalV3(values[0], values[0], 0.95))
    rng = derived_random(label, "quantile-bootstrap")
    estimates = [
        _percentile(rng.choices(values, k=len(values)), probability)
        for _ in range(BOOTSTRAP_REPLICATES)
    ]
    return asdict(IntervalV3(_percentile(estimates, 0.025), _percentile(estimates, 0.975), 0.95))


def _sign_flip_pvalue(values: list[float], label: str) -> float:
    """Two-sided paired-label randomization, conditional on exchangeability."""
    if not values or not any(values):
        return 1.0
    observed = abs(math.fsum(values))
    rng = derived_random(label, "paired-sign-flip")
    extreme = sum(
        abs(math.fsum(value if rng.getrandbits(1) else -value for value in values))
        >= observed - 1e-14
        for _ in range(BOOTSTRAP_REPLICATES)
    )
    return (extreme + 1) / (BOOTSTRAP_REPLICATES + 1)


def _d1_values(records: list[dict[str, Any]]) -> dict[str, float]:
    result = {}
    for record in records:
        if record["status"] != "success":
            continue
        metrics = record["raw_metrics"]
        difference = bytes.fromhex(metrics["projection_difference_hex"])
        if (
            len(difference) != 32
            or type(metrics["projection_bits"]) is not int
            or metrics["projection_bits"] != 256
        ):
            raise ValueError("D1 requires exactly 256 raw output bits")
        changed = sum(byte.bit_count() for byte in difference)
        value = _number(metrics["normalized_hamming"])
        if (
            type(metrics["projection_changed_bits"]) is not int
            or changed != metrics["projection_changed_bits"]
            or value != changed / 256
        ):
            raise ValueError("D1 distance does not match the retained raw-bit difference")
        if record["message_id"] in result:
            raise ValueError("duplicate message_id within a D1 construction/cell")
        result[record["message_id"]] = value
    return result


def _native_summary(metrics: dict[str, Any]) -> dict[str, float]:
    """Reduce each trace to message-level observations, never independent branches."""
    result = {}
    positions = metrics.get("native_by_position", [])
    if positions:
        bits = sum(_number(item["bits"]) for item in positions)
        if bits:
            result["native_normalized_hamming"] = (
                sum(_number(item["changed_bits"]) for item in positions) / bits
            )
    trace = metrics.get("matched_trace", [])
    if trace:
        result["matched_trace_mean_hamming"] = statistics.fmean(
            _number(item["normalized"]) for item in trace
        )
    branches = [item for row in metrics.get("branch_distances", []) for item in row]
    if branches:
        result["matched_branch_mean_hamming"] = statistics.fmean(
            _number(item["normalized"]) for item in branches
        )
    for name in (
        "target_round_left",
        "target_round_right",
        "state_count_left",
        "state_count_right",
        "output_bytes_left",
        "output_bytes_right",
        "first_trace_divergence",
    ):
        if metrics.get(name) is not None:
            result[name] = _number(metrics[name])
    return result


def differential_analysis(records: list[dict[str, Any]], config: dict[str, Any]) -> dict[str, Any]:
    """Bootstrap independent message pairs; bits never increase the sample size."""
    from scipy.stats import fisher_exact

    groups: dict[tuple[str, int, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        if record["phase"] == "D1":
            factors = record["case_factors"]
            groups[(factors["suite"], factors["bytes"], factors["corpus"])].append(record)
    samples = {key: _d1_values(items) for key, items in groups.items()}
    cells, dependencies, contrasts = [], [], []
    namespace = config["namespace"]
    for (suite, size, corpus), items in sorted(groups.items()):
        label = f"{namespace}/analysis/D1/{suite}/{size}/{corpus}"
        values = list(samples[(suite, size, corpus)].values())
        histogram = Counter(round(value * 256) for value in values)
        successful = [item for item in items if item["status"] == "success"]
        secondary_samples: dict[str, list[float]] = defaultdict(list)
        for item in successful:
            metrics = item["raw_metrics"]
            summary = metrics.get("message_level_secondary", _native_summary(metrics))
            for name, value in summary.items():
                secondary_samples[name].append(value)
                if name == "native_normalized_hamming" and metrics.get(
                    "native_position_same_index"
                ):
                    secondary_samples["native_same_window_normalized_hamming"].append(value)
        anchors = [
            item["raw_metrics"]["anchor_changed"]
            for item in successful
            if isinstance(item["raw_metrics"].get("anchor_changed"), bool)
        ]
        cells.append(
            {
                "suite": suite,
                "bytes": size,
                "corpus": corpus,
                "records": len(items),
                "statuses": dict(Counter(item["status"] for item in items)),
                "independent_pairs": len(values),
                "normalized_hamming_mean": statistics.fmean(values) if values else None,
                "ci95": _mean_interval(values, label),
                "changed_bit_histogram": dict(sorted(histogram.items())),
                "same_native_window_pairs": sum(
                    item["raw_metrics"].get("native_position_same_index") is True
                    for item in successful
                ),
                "native_position_only_pairs": sum(
                    item["raw_metrics"].get("native_position_same_index") is not True
                    for item in successful
                ),
                "secondary_message_metrics": {
                    name: {
                        "messages": len(observations),
                        "mean": statistics.fmean(observations),
                        "ci95": _mean_interval(observations, label + "/" + name),
                    }
                    for name, observations in sorted(secondary_samples.items())
                },
                "anchor_change": {
                    "messages": len(anchors),
                    "changed": sum(anchors),
                    "ci95": asdict(clopper_pearson_interval_v3(sum(anchors), len(anchors)))
                    if anchors
                    else None,
                    "zero_event_upper99": zero_event_upper_bound_v3(len(anchors))
                    if anchors and not any(anchors)
                    else None,
                },
                "secondary_interpretation": "one summary per message pair; positional native distances may compare different round windows; per-pair native, trace and branch distances and trace coverage remain in source records",
                "trace_coverage": [
                    item["raw_metrics"]["matched_trace_coverage"]
                    for item in successful
                    if "matched_trace_coverage" in item["raw_metrics"]
                ],
                "ideal_reference": {
                    "mean": 0.5,
                    "variance": 0.25 / 256,
                    "assumption": "ideal independent output bits; reference model, not an empirical independence claim",
                },
            }
        )
        for first, second in config["analysis"]["dependency_pairs"]:
            table = [[0, 0], [0, 0]]
            for item in successful:
                difference = bytes.fromhex(item["raw_metrics"]["projection_difference_hex"])
                x = (difference[first // 8] >> (7 - first % 8)) & 1
                y = (difference[second // 8] >> (7 - second % 8)) & 1
                table[x][y] += 1
            n = sum(map(sum, table))
            dependencies.append(
                {
                    "suite": suite,
                    "bytes": size,
                    "corpus": corpus,
                    "positions": [first, second],
                    "messages": n,
                    "table": table,
                    "joint_one_rate": table[1][1] / n if n else None,
                    "joint_one_ci95": asdict(clopper_pearson_interval_v3(table[1][1], n))
                    if n
                    else None,
                    "p_value": float(fisher_exact(table).pvalue) if n else None,
                    "unit": "message pair, not bit",
                }
            )
    for family, pairs in config["analysis"]["contrast_families"].items():
        if not family.startswith("D1-") or not isinstance(pairs, list):
            continue
        for size in config["differential"]["input_bytes"]:
            for corpus in config["differential"]["corpora"]:
                for left, right in pairs:
                    a = samples.get((left, size, corpus), {})
                    b = samples.get((right, size, corpus), {})
                    matched = sorted(a.keys() & b.keys())
                    differences = [a[key] - b[key] for key in matched]
                    label = f"{namespace}/analysis/{family}/{size}/{corpus}/{left}/{right}"
                    contrasts.append(
                        {
                            "family": family,
                            "bytes": size,
                            "corpus": corpus,
                            "left": left,
                            "right": right,
                            "paired_messages": len(matched),
                            "unpaired_left": len(a) - len(matched),
                            "unpaired_right": len(b) - len(matched),
                            "mean_difference": statistics.fmean(differences)
                            if differences
                            else None,
                            "ci95": _mean_interval(differences, label),
                            "p_value": _sign_flip_pvalue(differences, label)
                            if differences
                            else None,
                            "test_assumption": "exchangeable construction labels within matched input pair",
                        }
                    )
    for collection, family_fields in (
        (contrasts, ("family", "bytes", "corpus")),
        (dependencies, ("suite", "bytes", "corpus")),
    ):
        families: dict[tuple[Any, ...], list[dict[str, Any]]] = defaultdict(list)
        for row in collection:
            if row["p_value"] is not None:
                families[tuple(row[field] for field in family_fields)].append(row)
        for rows in families.values():
            adjusted = holm_adjust_v3([row["p_value"] for row in rows])
            for row, value in zip(rows, adjusted, strict=True):
                row["p_holm"] = value
    return {"cells": cells, "paired_contrasts": contrasts, "dependencies": dependencies}


def performance_analysis(records: list[dict[str, Any]], namespace: str) -> dict[str, Any]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        if record["phase"].startswith("B") or record["phase"] == "CONTROL":
            groups[(record["phase"], canonical_json(record["case_factors"]).decode())].append(
                record
            )
    cells = []
    for (phase, factors_json), items in sorted(groups.items()):
        factors = json.loads(factors_json)
        successful = [item for item in items if item["status"] == "success"]
        metrics = {}
        for name in (
            "wall_time_ns",
            "cpu_time_ns",
            "worker_cpu_time_ns",
            "child_cpu_time_ns",
            "throughput_bytes_s",
            "output_bytes",
            "envelope_bytes",
            "python_peak_bytes",
            "rss_peak_bytes",
            "rss_aggregate_peak_bytes",
            "spool_peak_bytes",
            "update_time_ns",
            "eof_time_ns",
            "finalize_time_ns",
            "selection_time_ns",
            "selection_candidates",
            "checkpoint_time_ns",
            "explicit_audit_time_ns",
            "control_wall_time_ns",
            "control_cpu_time_ns",
            "control_iterations",
            "control_primitive_calls",
            "control_primitive_bytes",
            "call_difference",
        ):
            values = [
                _number(item["raw_metrics"][name])
                for item in successful
                if item["raw_metrics"].get(name) is not None
            ]
            if not values:
                continue
            label = f"{namespace}/analysis/{phase}/{factors_json}/{name}"
            metrics[name] = {
                "n": len(values),
                "mean": statistics.fmean(values),
                "mean_ci95": _mean_interval(values, label),
                "p50": statistics.median(values),
                "p95": _percentile(values, 0.95),
                "p50_ci95": _quantile_interval(values, 0.5, label + "/p50")
                if len(values) >= 2
                else None,
                "p95_ci95": _quantile_interval(values, 0.95, label + "/p95")
                if len(values) >= 10
                else None,
                "p95_interpretation": "descriptive only"
                if len(values) < 10
                else "bootstrap sampling uncertainty",
            }
        cells.append(
            {
                "phase": phase,
                "factors": factors,
                "records": len(items),
                "statuses": dict(Counter(item["status"] for item in items)),
                "na_reasons": dict(
                    Counter(
                        item.get("reason") for item in items if item["status"] == "not-applicable"
                    )
                ),
                "metrics": metrics,
                "primitive_coverage": dict(
                    Counter(
                        item["raw_metrics"].get(
                            "primitive_count_reason",
                            item["raw_metrics"].get("primitive_count_method", "unavailable"),
                        )
                        for item in successful
                    )
                ),
                "timing_interpretation": "instrumented memory run; no comparison with unprofiled timing"
                if phase == "B7"
                else "unprofiled timed operation; preparation and record output excluded",
                "sampling_interpretation": "conditional parameter stratum; selection cost separate, not population cost"
                if phase == "B8"
                else "frozen input/corpus cell",
            }
        )
        primitive_metrics = {}
        for field in ("primitive_calls", "primitive_bytes", "primitive_output_bytes"):
            measured = [
                item["raw_metrics"][field]
                for item in successful
                if isinstance(item["raw_metrics"].get(field), dict)
            ]
            primitive_metrics[field] = {
                "measured_messages": len(measured),
                "unmeasured_successful_messages": len(successful) - len(measured),
                "algorithms": {
                    algorithm: {
                        "mean": statistics.fmean(observations),
                        "ci95": _mean_interval(
                            observations,
                            f"{namespace}/analysis/{phase}/{factors_json}/{field}/{algorithm}",
                        ),
                    }
                    for algorithm in sorted({key for sample in measured for key in sample})
                    for observations in [[_number(sample.get(algorithm, 0)) for sample in measured]]
                },
            }
        cells[-1]["primitive_metrics"] = primitive_metrics
    speedups = []
    parallel: dict[tuple[str, int], dict[str, dict[str, float]]] = defaultdict(
        lambda: defaultdict(dict)
    )
    for record in records:
        if record["phase"] == "B6" and record["status"] == "success":
            f = record["case_factors"]
            samples = parallel[(f["suite"], f["bytes"])][f["backend"]]
            if record["message_id"] in samples:
                raise ValueError("duplicate B6 message within backend")
            samples[record["message_id"]] = _number(record["raw_metrics"]["wall_time_ns"])
    for (suite, size), backends in sorted(parallel.items()):
        serial = backends.get("serial", {})
        for backend, samples in sorted(backends.items()):
            if backend == "serial":
                continue
            matched = sorted(serial.keys() & samples.keys())
            if not matched:
                continue
            numerator, denominator = [serial[k] for k in matched], [samples[k] for k in matched]
            if any(value <= 0 for value in numerator + denominator):
                raise ValueError("B6 wall durations must be positive")
            speedup = statistics.fmean(numerator) / statistics.fmean(denominator)
            workers = int(backend.rsplit("-", 1)[1])
            speedups.append(
                {
                    "suite": suite,
                    "bytes": size,
                    "backend": backend,
                    "paired_messages": len(matched),
                    "speedup": speedup,
                    "efficiency": speedup / workers,
                    "ci95": asdict(
                        paired_bootstrap_ratio_interval_v3(
                            numerator,
                            denominator,
                            label=f"{namespace}/analysis/B6/{suite}/{size}/{backend}",
                        )
                    ),
                    "pool_scope": "implementation executor startup included; persistent hot pool unavailable",
                }
            )
    controls, depth = [], []
    for (phase, factors_json), items in sorted(groups.items()):
        successful = [item for item in items if item["status"] == "success"]
        factors = json.loads(factors_json)
        label = f"{namespace}/analysis/{phase}/{factors_json}"
        if phase == "CONTROL" and successful:
            a = [_number(item["raw_metrics"]["wall_time_ns"]) for item in successful]
            b = [_number(item["raw_metrics"]["control_wall_time_ns"]) for item in successful]
            if any(value <= 0 for value in a + b):
                raise ValueError("cost-control durations must be positive")
            controls.append(
                {
                    "factors": factors,
                    "paired_messages": len(a),
                    "sigma_over_control_ratio": statistics.fmean(a) / statistics.fmean(b),
                    "ci95": asdict(paired_bootstrap_ratio_interval_v3(a, b, label=label)),
                    "interpretation": "measured ratio; approximate primitive-call or pilot wall-budget matching does not equate bytes, outputs or security",
                }
            )
        if phase == "B8" and successful:
            observations: dict[str, list[float]] = defaultdict(list)
            for item in successful:
                metrics = item["raw_metrics"]
                t, k = _number(metrics["target_round"]), _number(metrics["state_count"])
                if t <= 0 or k <= 0:
                    raise ValueError("B8 requires positive actual depth and window")
                observations["wall_ns_per_round"].append(_number(metrics["wall_time_ns"]) / t)
                observations["wall_ns_per_output_state"].append(
                    _number(metrics["wall_time_ns"]) / k
                )
                observations["actual_target_round"].append(t)
                observations["actual_state_count"].append(k)
            depth.append(
                {
                    "factors": factors,
                    "messages": len(successful),
                    "metrics": {
                        name: {
                            "mean": statistics.fmean(values),
                            "ci95": _mean_interval(values, label + "/" + name),
                        }
                        for name, values in observations.items()
                    },
                    "interpretation": "conditional per-message ratios; not marginal cost of a round/state or population cost",
                }
            )
    return {
        "cells": cells,
        "backend_speedups": speedups,
        "cost_controls": controls,
        "depth_window_cost": depth,
    }


def supplemental_analysis(
    workspace: Path, config_path: Path, manifest_path: Path
) -> dict[str, Any]:
    from .final_suite import audit_suite, iter_cases, load_config
    from .r15_data import RunKeyV3, record_path_v3

    config = load_config(config_path)
    manifest = json.loads(manifest_path.read_text())
    summary = audit_suite(workspace, config, manifest, require_complete=False)
    selected = []
    conformance: dict[str, Counter[str]] = defaultdict(Counter)
    checks: dict[str, Counter[str]] = defaultdict(Counter)
    for case in iter_cases(config):
        path = record_path_v3(
            workspace,
            RunKeyV3(config["namespace"], case["phase"], case["case_id"], case["replicate_id"]),
        )
        if not path.is_file():
            continue
        record = json.loads(path.read_text())
        phase = record["phase"]
        if phase in {"C1", "C2"}:
            key = phase + "/" + record["case_factors"]["suite"]
            conformance[key][record["status"]] += 1
            if record["status"] == "success":
                metrics = record["raw_metrics"]
                for name, value in metrics.get("checks", metrics).items():
                    checks[key][
                        name
                        + (
                            "/true"
                            if value is True
                            else "/false"
                            if value is False
                            else "/" + str(value)
                        )
                    ] += 1
            continue
        if phase == "D1" and record["status"] == "success":
            metrics = record["raw_metrics"]
            # Per-position distances stay on disk; inference uses one summary per message pair.
            record["raw_metrics"] = {
                name: metrics[name]
                for name in (
                    "projection_bits",
                    "projection_changed_bits",
                    "normalized_hamming",
                    "projection_difference_hex",
                    "native_position_same_index",
                    "anchor_changed",
                    "matched_trace_coverage",
                )
                if name in metrics
            }
            record["raw_metrics"]["message_level_secondary"] = _native_summary(metrics)
        selected.append(
            {
                name: record[name]
                for name in ("phase", "status", "message_id", "case_factors", "raw_metrics")
            }
            | {"reason": record.get("reason")}
        )
    return {
        "schema": "sigma-final-supplemental-analysis-v1",
        "bindings": {
            "workspace": str(workspace.resolve()),
            "config_path": str(config_path.resolve()),
            "config_file_sha256": sha256_file(config_path),
            "config_sha256": hashlib.sha256(canonical_json(config)).hexdigest(),
            "manifest_path": str(manifest_path.resolve()),
            "manifest_file_sha256": sha256_file(manifest_path),
            "manifest_sha256": hashlib.sha256(canonical_json(manifest)).hexdigest(),
            "source_commit": manifest["source_commit"],
            "wheel_sha256": manifest.get("artifact_sha256"),
            "ledger_root": summary["ledger_root"],
            "environment_sha256": sha256_file(workspace / "environment.json"),
        },
        "coverage": summary,
        "conformance": [
            {"cell": key, "statuses": dict(counts), "checks": dict(checks[key])}
            for key, counts in sorted(conformance.items())
        ],
        "differential": differential_analysis(selected, config),
        "performance": performance_analysis(selected, config["namespace"]),
        "analysis_configuration": config["analysis"],
    }


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json(value) + b"\n")


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = sorted({key for row in rows for key in row})
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(
            {
                key: json.dumps(value, sort_keys=True, separators=(",", ":"))
                if isinstance(value, (dict, list, tuple))
                else value
                for key, value in row.items()
            }
            for row in rows
        )


CLAIM_LIMITS = {
    "C01": "Canonical encoding and parsing establish conformance, not collision resistance.",
    "C02": "Causality requires the strictly earlier history and the specified frame.",
    "C03": "Frame separation does not prove that instantiated hash functions have no collisions.",
    "C04": "Separate natural and conditioned crossings; no additive security bits.",
    "C05": "Future coalescence requires equal context, persistent binding and index; HIST-02 tests only (H,S) collisions.",
    "C06": "Reduced search measurements concern the stated RO/freshness assumptions and candidate-count conventions.",
    "C07": "Internal API/backend parity on one host is not independent external reproduction.",
    "C08": "Layout selection is conditioned on its frame; it adds no independent entropy bits.",
    "C09": "Fixed and values-only variants retain unique-plan summaries, not complete collision-rate observations.",
    "C10": "Fault profiles use reduced 8-bit models and do not establish full-width strength.",
    "C11": "Vector dependence and affected branches do not establish cryptographic independence.",
    "C12": "Diffusion and statistical batteries do not justify adding branch security strengths.",
    "C13": "Ideal XOF uniformity differs from finite instantiation evidence; 93 joint counts were not retained.",
    "C14": "Uniformity and grinding are separate questions; selected parameter strata are conditional.",
    "C15": "Memory hardness belongs to Argon2id; Sigma supplies no additional memory-hardness claim.",
    "C16": "PARAM-04/06 application exploration is outside mandatory internal confirmatory evidence.",
    "C17": "PARAM-05/06 does not confirm uniform proof-of-work costs.",
    "C18": "Ed25519 authenticates the signed digest; attestation differs from full message verification.",
    "C19": "No constant-time claim is made for this Python implementation.",
    "C20": "No ASIC/GPU resistance, VDF or proof-of-sequential-work claim is made.",
}


def claim_ledger(
    r15: dict[str, Any], supplemental: dict[str, Any] | None, source_root: Path | None = None
) -> list[dict[str, Any]]:
    from .r14_protocol import CLAIMS

    result = []
    source = (source_root or Path.cwd()) / "specification/security-analysis-v3-r13.md"
    if not source.is_file():
        raise ValueError("claim ledger requires the actual formal source document")
    source_commit = subprocess.run(
        ["git", "-C", str(source.parent.parent), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    for claim in CLAIMS:
        cells = [cell for cell in r15.get("cells", []) if cell["attack_id"] in claim.attacks]
        boundary = claim.claim_id in {"C15", "C16", "C17", "C19", "C20"}
        formal = claim.claim_id in {"C01", "C02", "C03", "C18"}
        result.append(
            {
                "claim_id": claim.claim_id,
                "rationale": claim.rationale,
                "status": "out-of-scope"
                if boundary
                else "conditional"
                if formal
                else "empirical"
                if any(cell["records"] for cell in cells)
                else "inconclusive",
                "status_meaning": "evidence classification, not a proof or an acceptance of the security claim",
                "formal_source": "specification/security-analysis-v3-r13.md",
                "formal_source_sha256": sha256_file(source),
                "formal_source_commit": source_commit,
                "attacks": list(claim.attacks),
                "dataset_bindings": r15.get("dataset_bindings", []),
                "estimates": cells,
                "supplemental_references": ["supplemental/differential", "supplemental/performance"]
                if supplemental and claim.claim_id in {"C07", "C10", "C11", "C12", "C13", "C14"}
                else [],
                "coverage": {
                    "observed_cells": len(cells),
                    "r15": r15.get("coverage", {}),
                    "supplemental": supplemental["coverage"] if supplemental else "not supplied",
                },
                "limitation": CLAIM_LIMITS[claim.claim_id],
            }
        )
    return result


def _figure_series(
    figure_id: str, r15: dict[str, Any], supplemental: dict[str, Any] | None
) -> list[dict[str, Any]]:
    fields = {
        "F02": ("next_state_match_rate",),
        "F03": ("q50", "full_collision_pairs"),
        "F04": ("q50",),
        "F05": ("rmst",),
        "F07": ("max_deviation", "net_work_ratio"),
        "F08": ("plan_collision_rate",),
        "F09": ("collision_pairs", "affected_branches"),
        "F14": ("adjusted_anomaly_rate",),
    }
    spec = next(item for item in FIGURES_V3 if item.figure_id == figure_id)
    result = []
    for cell in r15.get("cells", []):
        if cell["attack_id"] not in spec.attack_ids:
            continue
        for field in fields.get(figure_id, ()):
            survival = cell.get("survival") or {}
            metric = (
                survival if field in {"q50", "rmst"} else cell.get("metrics", {}).get(field, {})
            )
            estimate = metric.get(field) if field in {"q50", "rmst"} else metric.get("mean")
            interval = (
                metric.get(field + "_ci95") if field in {"q50", "rmst"} else metric.get("ci95")
            )
            if estimate is not None:
                result.append(
                    {
                        "series": field,
                        "cell": cell["attack_id"] + "/" + cell["cell_id"],
                        "estimate": estimate,
                        "ci95": interval,
                        "factors": cell["factors"],
                        "region": cell.get("region"),
                        "tau": survival.get("tau"),
                    }
                )
        if figure_id == "F14" and cell.get("statistical_controls"):
            probability = cell["statistical_controls"]["raw_anomaly_probability"]
            if probability.get("rate") is not None:
                result.append(
                    {
                        "series": "raw stream anomaly proportion (descriptive; not globally calibrated)",
                        "cell": cell["attack_id"] + "/" + cell["cell_id"],
                        "estimate": probability["rate"],
                        "ci95": probability.get("ci95"),
                        "factors": cell["factors"],
                        "replicates": probability["replicates"],
                    }
                )
    if supplemental and figure_id == "F09":
        for cell in supplemental["differential"]["cells"]:
            if cell["normalized_hamming_mean"] is not None:
                result.append(
                    {
                        "series": "full-width D1 normalized Hamming (256-bit projection)",
                        "cell": f"{cell['suite']}/{cell['bytes']}/{cell['corpus']}",
                        "estimate": cell["normalized_hamming_mean"],
                        "ci95": cell["ci95"],
                        "independent_pairs": cell["independent_pairs"],
                    }
                )
    return result


def render_figures(
    output: Path, r15: dict[str, Any], supplemental: dict[str, Any] | None
) -> list[dict[str, Any]]:
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib import pyplot as plt

    plt.style.use("default")
    matplotlib.rcParams["svg.hashsalt"] = "sigma-final-20261212-v1"

    rendered = []
    for spec in FIGURES_V3:
        rows = _figure_series(spec.figure_id, r15, supplemental)
        series_names = sorted({row["series"] for row in rows})
        panels = max(1, len(series_names))
        figure, axes = plt.subplots(panels, 1, figsize=(12, max(3.2, panels * 3.2)), squeeze=False)
        if spec.figure_id == "F01":
            axis = axes[0, 0]
            axis.set_axis_off()
            for x, label in (
                (0.15, "message + context"),
                (0.50, "anchor + persistent binding"),
                (0.85, "causal rounds + window"),
            ):
                axis.text(
                    x,
                    0.6,
                    label,
                    ha="center",
                    va="center",
                    transform=axis.transAxes,
                    bbox={"boxstyle": "round", "facecolor": "#e7edf5"},
                )
            for start, end in ((0.27, 0.36), (0.66, 0.76)):
                axis.annotate(
                    "",
                    xy=(end, 0.6),
                    xytext=(start, 0.6),
                    xycoords="axes fraction",
                    arrowprops={"arrowstyle": "->"},
                )
            axis.text(
                0.5,
                0.25,
                "Schematic of the specified construction; no measured security strength",
                ha="center",
                transform=axis.transAxes,
            )
        elif spec.figure_id in {"F06", "F11"} and r15.get("tmto_groups"):
            plt.close(figure)
            groups = r15["tmto_groups"]
            columns = min(3, len(groups))
            figure, axes = plt.subplots(
                math.ceil(len(groups) / columns),
                columns,
                figsize=(columns * 4.5, math.ceil(len(groups) / columns) * 3.2),
                squeeze=False,
            )
            x_coordinate = 0 if spec.figure_id == "F06" else 2
            x_name = "offline_queries" if x_coordinate == 0 else "memory_entries"
            for axis, group in zip(axes.flat, groups, strict=False):
                factors = group["factors"]
                for point in group["points"]:
                    if point["cost_means"] is None:
                        continue
                    x, y = point["cost_means"][x_coordinate], point["cost_means"][1]
                    intervals = point.get("cost_ci95", {})
                    if intervals.get(x_name):
                        ci = intervals[x_name]
                        axis.hlines(y, ci["lower"], ci["upper"], color="#777", linewidth=0.7)
                    if intervals.get("online_queries"):
                        ci = intervals["online_queries"]
                        axis.vlines(x, ci["lower"], ci["upper"], color="#777", linewidth=0.7)
                    frontier = point["cell_id"] in group["frontier"]
                    axis.scatter(
                        x,
                        y,
                        marker="*" if frontier else "o",
                        s=45 if frontier else 18,
                        label=point["construction"]
                        + (" (partial)" if not point["complete"] else ""),
                    )
                    rows.append({"group": factors, **point, "on_frontier": frontier})
                axis.set_title(
                    f"{factors['attack_id']} / n={factors['state_bits']} / {factors['strategy']}",
                    fontsize=8,
                )
                axis.set_xlabel(
                    "mean offline queries" if x_coordinate == 0 else "mean memory entries"
                )
                axis.set_ylabel("mean online queries")
                axis.legend(fontsize=5)
                axis.grid(alpha=0.2)
            for axis in list(axes.flat)[len(groups) :]:
                axis.set_axis_off()
            figure.supxlabel(
                "Fixed width, strategy and budget per panel.\nStar: exact three-cost Pareto membership.\nHistory queries remain separate.",
                fontsize=8,
            )
        elif not rows:
            axis = axes[0, 0]
            axis.set_axis_off()
            reason = (
                "Exploratory application evidence absent; outside mandatory R15"
                if spec.figure_id in {"F10", "F12", "F13"}
                else "No observed records for this panel; no estimated result"
            )
            if spec.figure_id in {"F06", "F11"}:
                reason = "Exact Pareto groups are supplied in the adjacent JSON; no cross-group dominance is defined"
            if spec.figure_id == "F15" and supplemental:
                rows = supplemental["conformance"]
                names = [row["cell"] for row in rows]
                axis.set_axis_on()
                bottom = [0] * len(rows)
                for status in ("success", "not-applicable", "timeout", "error", "cancelled"):
                    values = [row["statuses"].get(status, 0) for row in rows]
                    axis.bar(range(len(rows)), values, bottom=bottom, label=status)
                    bottom = [a + b for a, b in zip(bottom, values, strict=True)]
                axis.set_xticks(range(len(rows)), names, rotation=90, fontsize=6)
                axis.set_ylabel("terminal cases (API checks are not independent samples)")
                axis.legend(fontsize=7)
            else:
                axis.text(
                    0.5, 0.5, reason, ha="center", va="center", wrap=True, transform=axis.transAxes
                )
        else:
            for axis, name in zip(axes[:, 0], series_names, strict=True):
                selected = [row for row in rows if row["series"] == name]
                for index, row in enumerate(selected):
                    ci = row.get("ci95")
                    estimate = row["estimate"]
                    factors = row.get("factors", {})
                    width = factors.get("state_bits", factors.get("history_bits"))
                    x = width if width is not None else index
                    log_work = spec.figure_id in {"F03", "F04"} and name == "q50"
                    if log_work:
                        if estimate <= 0:
                            continue
                        estimate = math.log2(estimate)
                        ci = (
                            {"lower": math.log2(ci["lower"]), "upper": math.log2(ci["upper"])}
                            if ci and ci["lower"] > 0
                            else None
                        )
                    if ci:
                        axis.vlines(x, ci["lower"], ci["upper"], color="#1e6395", linewidth=0.8)
                    axis.scatter(
                        x,
                        estimate,
                        s=12,
                        color="#9d5132" if row.get("region") == "stress" else "#1e6395",
                        marker="x" if row.get("region") == "stress" else "o",
                    )
                axis.set_title(name, fontsize=9)
                axis.set_ylabel(
                    "log2(KM Q50 candidates)"
                    if spec.figure_id in {"F03", "F04"} and name == "q50"
                    else name
                )
                has_width = any(
                    "state_bits" in row.get("factors", {})
                    or "history_bits" in row.get("factors", {})
                    for row in selected
                )
                axis.set_xlabel(
                    "frozen width (bits); stress cells marked x, excluded from primary slopes"
                    if has_width
                    else "categorical cell index (identities and units in adjacent CSV)"
                )
                axis.grid(axis="y", alpha=0.2)
        figure.suptitle(f"{spec.figure_id} — {spec.title}", fontsize=12)
        figure.tight_layout()
        stem = output / "figures" / spec.figure_id
        stem.parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(stem.with_suffix(".svg"), metadata={"Date": None})
        figure.savefig(stem.with_suffix(".png"), dpi=140)
        plt.close(figure)
        payload = {
            "figure_id": spec.figure_id,
            "title": spec.title,
            "attack_ids": list(spec.attack_ids),
            "fields": list(spec.fields),
            "transform": spec.transform,
            "uncertainty": spec.uncertainty,
            "status": "schematic"
            if spec.figure_id == "F01"
            else "observed"
            if rows
            else "not-estimable-or-not-acquired",
            "rows": rows,
            "analysis_ref": "../r15-analysis.json",
            "supplemental_ref": "../supplemental-analysis.json" if supplemental else None,
        }
        if spec.figure_id in {"F06", "F11"}:
            payload["comparable_pareto_groups"] = r15.get("tmto_groups", [])
        _write_json(stem.with_suffix(".json"), payload)
        _write_csv(stem.with_suffix(".csv"), rows)
        rendered.append(
            {
                "figure_id": spec.figure_id,
                "status": payload["status"],
                "files": [
                    str(stem.with_suffix(suffix).relative_to(output))
                    for suffix in (".svg", ".png", ".json", ".csv")
                ],
            }
        )
    return rendered


def write_tables(
    output: Path,
    r15: dict[str, Any],
    supplemental: dict[str, Any] | None,
    claims: list[dict[str, Any]],
) -> None:
    cells = r15.get("cells", [])
    tables: dict[str, list[dict[str, Any]]] = {
        "suite-domain-registry": [
            {
                "suite": suite,
                "domain": "v2.2 historical"
                if suite.endswith("-v2-2")
                else "v3 suite-bound context",
            }
            for suite in sorted({row["suite"] for row in supplemental["differential"]["cells"]})
        ]
        if supplemental
        else [],
        "claims-evidence": claims,
        "theorem-assumption-status": [
            {
                "claim_id": row["claim_id"],
                "status": row["status"],
                "conditions": row["limitation"],
                "source": row["formal_source"],
            }
            for row in claims
        ],
        "attacker-budgets": [
            {
                key: cell.get(key)
                for key in (
                    "attack_id",
                    "cell_id",
                    "factors",
                    "budget",
                    "expected_replicates",
                    "records",
                    "region",
                )
            }
            for cell in cells
        ],
        "kat-corpus": supplemental["conformance"] if supplemental else [],
        "negative-results": [
            {
                "attack_id": cell["attack_id"],
                "cell_id": cell["cell_id"],
                "statuses": cell["statuses"],
                "missing_replicates": cell.get("missing_replicates"),
            }
            for cell in cells
            if cell["statuses"].get("success", 0) != cell["records"]
            or cell.get("missing_replicates")
        ],
        "performance": supplemental["performance"]["cells"] if supplemental else [],
        "host-reproduction": r15.get("dataset_bindings", [])
        + ([supplemental["bindings"]] if supplemental else []),
        "limitations": [{"limitation": value} for value in r15.get("limitations", [])]
        + [{"claim_id": row["claim_id"], "limitation": row["limitation"]} for row in claims],
    }
    if set(tables) != set(TABLES_V3):
        raise ValueError("frozen nine-table surface mismatch")
    for name, rows in tables.items():
        _write_json(output / "tables" / (name + ".json"), rows)
        _write_csv(output / "tables" / (name + ".csv"), rows)


def analysis_bindings(
    configs: Path, suite_config: Path | None, source_root: Path
) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[1]
    files = [
        Path(__file__),
        root / "experiments/r15_estimators.py",
        root / "experiments/r15_final_closure.py",
        root / "experiments/r14_analysis.py",
        root / "experiments/r14_protocol.py",
        root / "experiments/common.py",
    ]
    files += sorted(configs.glob("*.json"))
    files += [
        source_root / "specification/security-analysis-v3-r13.md",
        source_root / "experiments/preregistration-v3-r141.md",
        source_root / "experiments/r15-stat-tooling-amendment.json",
        source_root / "docs/final-experiments/FINAL-EXPERIMENT-CAMPAIGN.md",
        source_root / "docs/final-experiments/final-analysis-methods.md",
    ]
    if suite_config:
        files += [suite_config, root / "experiments/final_suite.py"]
    return {
        "files": {str(path.resolve()): sha256_file(path) for path in files},
        "bootstrap_replicates": BOOTSTRAP_REPLICATES,
        "level": 0.95,
        "rare_event_upper_level": 0.99,
        "sampling_unit": "R15 independent replicate; supplemental message_id pair",
        "rmst_horizon": "post-protocol design-derived common horizon; no historical numeric tau was frozen",
        "randomness": "deterministic labels recorded in cell estimators and supplemental analysis configuration",
    }


def write_report(
    output: Path,
    r15: dict[str, Any],
    supplemental: dict[str, Any] | None,
    figures: list[dict[str, Any]],
) -> None:
    coverage = r15.get("coverage", {})
    lines = [
        "# SIGMA-FINAL scientific results",
        "",
        "This report separates dataset integrity, completion and scientific conclusions. It does not certify cryptographic security.",
        "",
        "## Evidence and coverage",
        "",
        "```json",
        json.dumps(coverage, indent=2, sort_keys=True),
        "```",
        "",
        "The original v2.2 manuscript and historical experiments retain their own versions and namespaces.",
        "",
        "## Questions and estimands",
        "",
        "| Question | Results | Interpretation |",
        "|---|---|---|",
        "| Q1: crossings and history | F02, F03; R15 cell intervals | Natural and conditioned events differ; equal (H,S) does not fix persistent binding. |",
        "| Q2: search and windows | F04, F05; scaling_curves | Candidate counts are not all RO calls. Stress points never enter primary slopes. |",
        "| Q3: layout and branches | F08, F09; HIST/LAYOUT/BRANCH cells and D1 paired contrasts | Values-only and adaptive layouts differ; diffusion does not establish independent branches. |",
        "| Q4: parameters and work reuse | F06, F07, F11; PARAM cells, tmto_groups and B8 | Uniformity and grinding differ. Missing joint counts cannot be reconstructed. Pareto comparison remains within width, strategy and budget; history work is separate. |",
        "| Q5: statistical anomalies | F14; STAT-01 and separate D1 screening | Raw anomaly proportions are descriptive and not globally calibrated; statistical tests do not establish security. |",
        "| Q6: implementation cost | F15; performance table | Single-host measurements, explicit instrumentation and API capabilities. |",
        "",
        "Every numerical estimate, interval, denominator and effective budget is in [r15-analysis.json](r15-analysis.json), the figure CSV/JSON files and the nine tables.",
        "",
        "## Limitations",
        "",
    ]
    lines += ["- " + value for value in r15.get("limitations", [])]
    lines += ["- " + value for value in CLAIM_LIMITS.values()]
    if supplemental:
        lines += [
            "",
            "## Supplemental coverage",
            "",
            "```json",
            json.dumps(supplemental["coverage"], indent=2, sort_keys=True),
            "```",
            "",
            "Full-width differential and benchmark effects are in [supplemental-analysis.json](supplemental-analysis.json). Native windows with different t or k are positional comparisons; conditional B8 strata are not population costs.",
        ]
    else:
        lines += [
            "",
            "Supplemental data were not supplied to this analysis. No F3 completion is claimed.",
        ]
    lines += [
        "",
        "## Profile decisions",
        "",
        "Retain the historical profiles as reproducible baselines. R12 and R12.5 remain research constructions under their documented assumptions; these measurements alone do not authorize deployment or discarding a construction on security grounds. Evaluate implementation costs within the measured property and comparable budgets; there is no global security ranking.",
        "",
        "## Reproduction",
        "",
        "The evidence index binds input ledgers, source/wheel/config identities, analysis code and every output file. CSV rows preserve categorical cell identities; missing intervals remain missing. Application panels F10/F12/F13 stay exploratory and absent when no matching evidence exists.",
        "",
        "## Review status",
        "",
        "This is an automatically generated analysis report. A separate reviewer must record sample verification and regenerated figures in the final review record. R16 external cryptographic review remains open.",
        "",
        "## Figure index",
        "",
    ]
    lines += [
        f"- [{row['figure_id']}](figures/{row['figure_id']}.svg): {row['status']}"
        for row in figures
    ]
    (output / "scientific-report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _r15_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"R15 JSON must be an object: {path}")
    return value


def _r15_number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("R15 metric must be numeric, excluding bool")
    if not math.isfinite(value):
        raise ValueError("R15 metric must be finite")
    return float(value)


def _r15_integer(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("R15 count must be a non-negative integer, excluding bool")
    return value


def _r15_interval(values: list[float], label: str) -> dict[str, float] | None:
    if not values:
        return None
    if min(values) == max(values):
        return {"lower": values[0], "upper": values[0], "level": 0.95}
    return asdict(bootstrap_mean_interval_v3(values, label=label))


def _r15_binomial(events: int, replicates: int) -> dict[str, Any]:
    return {
        "unit": "independent confirmatory replicate",
        "events": events,
        "replicates": replicates,
        "rate": events / replicates if replicates else None,
        "ci95": asdict(clopper_pearson_interval_v3(events, replicates)) if replicates else None,
        "zero_event_upper99": zero_event_upper_bound_v3(replicates)
        if replicates and events == 0
        else None,
    }


def _r15_load(
    datasets: list[Path],
    configs: Path,
) -> tuple[dict[tuple[str, str], list[dict[str, Any]]], list[dict[str, Any]], dict[str, Any]]:
    cells = _config_cells(configs)
    expected = {key.stable_id: key for key in _expected_runkeys(configs)}
    config_bindings: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in sorted(configs.glob("*.json")):
        config = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(config, dict) or "attack_id" not in config:
            continue
        if config["attack_id"] in ENGINEERING_ATTACKS:
            continue
        config_from_dict_r141(config)
        attack = config["attack_id"]
        if attack in config_bindings:
            raise ValueError(f"duplicate R15 attack config: {attack}")
        config_bindings[attack] = (sha256_file(path), config)
    records: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    bindings: list[dict[str, Any]] = []
    seen: set[str] = set()
    if len({root.resolve() for root in datasets}) != len(datasets):
        raise ValueError("duplicate R15 dataset root")
    for root in datasets:
        ledgers = sorted(root.glob("*ledger.json"))
        if len(ledgers) != 1:
            raise ValueError(f"R15 dataset requires exactly one ledger: {root}")
        ledger = _r15_object(ledgers[0])
        if (
            ledger.get("schema") != "sigma-v3-r15-ledger-v1"
            or ledger.get("genesis_sha256") != LEDGER_GENESIS
        ):
            raise ValueError("R15 ledger schema/genesis mismatch")
        entries = ledger.get("entries")
        if not isinstance(entries, list) or not entries:
            raise ValueError("R15 ledger entries must be a nonempty array")
        chain = LEDGER_GENESIS
        previous: RunKeyV3 | None = None
        paths: set[Path] = set()
        provenance: dict[str, set[str]] = defaultdict(set)
        for entry in entries:
            if not isinstance(entry, dict) or set(entry) != {
                "run_key",
                "record_sha256",
                "chain_sha256",
            }:
                raise ValueError("R15 ledger entry fields mismatch")
            stable_id = entry["run_key"]
            if stable_id not in expected or stable_id in seen:
                raise ValueError(f"unexpected or duplicate R15 RunKey: {stable_id}")
            key = expected[stable_id]
            if previous is not None and key <= previous:
                raise ValueError("R15 ledger is not in canonical RunKey order")
            previous = key
            relative = Path(key.attack_id) / key.cell_id / f"{key.replicate_id:08d}.json"
            path = root / "raw" / relative
            receipt = _r15_object(root / "receipts" / relative)
            record, actual_key = _load_verified_record(path)
            if (
                set(record) != {field.name for field in fields(ConfirmatoryRecordR141)}
                or actual_key != key
                or type(record["replicate_id"]) is not int
            ):
                raise ValueError("R15 record identity/type differs from ledger")
            if (
                set(receipt) != {"schema", "run_key", "record_path", "record_sha256"}
                or receipt["schema"] != "sigma-v3-r15-run-receipt-v1"
                or receipt["record_path"] != (Path("raw") / relative).as_posix()
                or receipt["record_sha256"] != entry["record_sha256"]
            ):
                raise ValueError("R15 receipt path/schema/ledger digest mismatch")
            chain = hashlib.sha256(
                bytes.fromhex(chain)
                + stable_id.encode("utf-8")
                + bytes.fromhex(entry["record_sha256"])
            ).hexdigest()
            if chain != entry["chain_sha256"]:
                raise ValueError("R15 ledger chain mismatch")
            digest, config = config_bindings[key.attack_id]
            cell = cells[(key.attack_id, key.cell_id)]
            if (
                record["config_sha256"] != digest
                or record["declared"] != cell["budget"]
                or record["claim_ids"] != config["claims"]
            ):
                raise ValueError("R15 record config/budget/claims binding mismatch")
            if (
                "construction" in cell["factors"]
                and record["construction"] != cell["factors"]["construction"]
            ):
                raise ValueError("R15 construction differs from frozen cell")
            for name in (
                "code_commit",
                "artifact_sha256",
                "execution_manifest_sha256",
                "preregistration_sha256",
                "dependency_lock_sha256",
                "config_sha256",
            ):
                provenance[name].add(record[name])
            for value in record["metrics"].values():
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    _r15_number(value)
                elif not isinstance(value, (str, bool, type(None))):
                    raise ValueError("R15 metric is not a scalar")
            records[(key.attack_id, key.cell_id)].append(
                {
                    "replicate_id": key.replicate_id,
                    "status": record["status"],
                    "metrics": record["metrics"],
                }
            )
            seen.add(stable_id)
            paths.add(path)
        if chain != ledger.get("root_sha256"):
            raise ValueError("R15 ledger root mismatch")
        if paths != set(root.glob("raw/**/*.json")):
            raise ValueError("R15 raw files and ledger entries differ")
        expected_receipts = {root / "receipts" / p.relative_to(root / "raw") for p in paths}
        if expected_receipts != set(root.glob("receipts/**/*.json")):
            raise ValueError("R15 receipt files and ledger entries differ")
        bindings.append(
            {
                "dataset": str(root),
                "ledger_path": str(ledgers[0]),
                "ledger_sha256": sha256_file(ledgers[0]),
                "ledger_root": chain,
                "records": len(paths),
                "provenance": {name: sorted(values) for name, values in sorted(provenance.items())},
                "verification_scope": "seed/internal hash, bytes/receipt, ledger and frozen config verified; source/wheel authenticity belongs to the original F1 audit",
            }
        )
    observed_attacks = sorted({key[0] for key, rows in records.items() if rows})
    coverage = {
        "expected_runkeys": len(expected),
        "observed_runkeys": len(seen),
        "missing_runkeys": len(expected) - len(seen),
        "runkeys_complete": len(seen) == len(expected),
        "expected_datasets": 5,
        "observed_datasets": len(datasets),
        "expected_attacks": len({key.attack_id for key in expected.values()}),
        "observed_attacks": observed_attacks,
        "stat_records": sum(
            len(rows) for (attack, _), rows in records.items() if attack == "STAT-01"
        ),
        "complete": len(seen) == len(expected) and len(datasets) == 5,
        "config_sha256": {attack: value[0] for attack, value in sorted(config_bindings.items())},
        "missing_cells": [
            {
                "attack_id": a,
                "cell_id": c,
                "missing_replicates": cell["replicates"] - len(records.get((a, c), [])),
            }
            for (a, c), cell in sorted(cells.items())
            if len(records.get((a, c), [])) != cell["replicates"]
        ],
    }
    for rows in records.values():
        rows.sort(key=lambda row: row["replicate_id"])
    return records, bindings, coverage


def _r15_cap(attack: str, cell: dict[str, Any]) -> int | None:
    if attack == "HIST-02":
        return _r15_integer(cell["factors"]["candidate_budget"])
    if attack in {"RED-02", "RED-03", "RED-04", "RED-05"}:
        return _r15_integer(cell["factors"]["max_candidates"])
    return None


def _r15_q50_pointwise_interval(times: list[int], events: list[bool], label: str) -> dict[str, Any]:
    """Keep every historical-seed bootstrap draw, including unidentified medians."""
    if len(times) != len(events) or not times:
        raise ValueError("Q50 bootstrap requires equal, non-empty time/event observations")
    n = len(times)
    if not any(events):
        estimates = [math.inf] * BOOTSTRAP_REPLICATES
    elif all(events) and min(times) == max(times):
        estimates = [float(times[0])] * BOOTSTRAP_REPLICATES
    else:
        rng = _r15_bootstrap_rng(label)
        estimates = []
        for _ in range(BOOTSTRAP_REPLICATES):
            indices = [rng.randrange(n) for _ in range(n)]
            draw = km_q50_v3(
                kaplan_meier_v3(
                    [times[index] for index in indices],
                    [events[index] for index in indices],
                )
            )
            estimates.append(float(draw) if draw is not None else math.inf)
    finite_count = sum(math.isfinite(value) for value in estimates)
    bounds = {
        name: _r15_bootstrap_percentile(estimates, probability)
        if finite_count > math.ceil(probability * (BOOTSTRAP_REPLICATES - 1))
        else None
        for name, probability in (("lower", 0.025), ("upper", 0.975))
    }
    interval = {**bounds, "level": 0.95}
    result: dict[str, Any] = {
        "q50_ci95": interval if all(value is not None for value in bounds.values()) else None,
        "q50_interval_bootstrap": {
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "finite_draws": finite_count,
            "non_estimable_draws": BOOTSTRAP_REPLICATES - finite_count,
            "bounds": interval,
            "label": label,
            "rng": "experiments.r15_estimators._bootstrap_rng",
            "non_estimable_policy": "positive infinity retained in the full percentile distribution",
        },
    }
    if result["q50_ci95"] is None:
        result["q50_interval_unavailable"] = (
            "an unconditional Q50 bootstrap quantile is non-finite; nullable bounds and every draw are retained"
        )
    return result


def _r15_survival(
    attack: str,
    cell: dict[str, Any],
    rows: list[dict[str, Any]],
    tau: int,
    label: str,
) -> dict[str, Any]:
    metric = cell["analysis"]["primary_metric"]
    cap = _r15_cap(attack, cell)
    times, events = [], []
    for row in rows:
        if row["status"] in {"error", "timeout"}:
            continue
        if row["status"] not in {"success", "censored"}:
            raise ValueError("unexpected R15 survival terminal status")
        time = _r15_integer(row["metrics"][metric])
        if cap is None or time > cap or (row["status"] == "censored" and time != cap):
            raise ValueError("R15 survival endpoint exceeds/differs from frozen censor cap")
        if row["metrics"].get("censored") is not (row["status"] == "censored"):
            raise ValueError("R15 scientific censor metric/status mismatch")
        times.append(time)
        events.append(row["status"] == "success")
    if not times:
        return {
            "records": 0,
            "tau": tau,
            "q50": None,
            "rmst": None,
            "event_probability": _r15_binomial(0, 0),
        }
    curve = kaplan_meier_v3(times, events)
    q50 = km_q50_v3(curve)
    result: dict[str, Any] = {
        "records": len(times),
        "unit": "evaluated candidate/trace, not primitive-oracle calls",
        "tau": tau,
        "tau_rule": "minimum frozen cap over estimable cells of this attack and k",
        "tau_predeclared": False,
        "rmst_interpretation": "post-data analysis decision using design only",
        "q50": q50,
        "rmst": km_rmst_v3(curve, tau=tau),
        "event_probability": _r15_binomial(sum(events), len(events)),
        "km": [asdict(point) for point in curve],
        "q50_ci95": None,
        "rmst_ci95": None,
    }
    result.update(_r15_q50_pointwise_interval(times, events, f"{label}/q50"))
    try:
        result["rmst_ci95"] = asdict(
            bootstrap_survival_statistic_v3(
                times,
                events,
                statistic="rmst",
                tau=tau,
                label=f"{label}/rmst",
            )
        )
    except ValueError as exc:
        result["rmst_interval_unavailable"] = str(exc)
    return result


def _r15_crossing(rows: list[dict[str, Any]], cell: dict[str, Any], label: str) -> dict[str, Any]:
    rates: dict[str, list[float]] = defaultdict(list)
    events: dict[str, int] = Counter()
    exposures, no_exposure = [], 0
    for row in rows:
        if row["status"] not in {"success", "censored"}:
            continue
        metrics = row["metrics"]
        conditional = cell["factors"]["mode"] == "conditional-crossing"
        denominator = _r15_integer(metrics["trials"] if conditional else metrics["crossings"])
        if conditional and denominator != cell["factors"]["trials_per_batch"]:
            raise ValueError("conditional HIST01 trial denominator drifted")
        if not conditional and (
            denominator > cell["factors"]["crossing_target"]
            or metrics.get("candidate_budget") != cell["factors"]["candidate_budget"]
            or metrics.get("crossing_target") != cell["factors"]["crossing_target"]
        ):
            raise ValueError("natural HIST01 denominator/budget differs from frozen cell")
        if not denominator:
            no_exposure += 1
            continue
        exposures.append(denominator)
        for metric in ("next_state_match_rate", "full_state_match_rate"):
            rate = _r15_number(metrics[metric])
            count = round(rate * denominator)
            if not 0 <= rate <= 1 or not math.isclose(rate * denominator, count, abs_tol=1e-8):
                raise ValueError("HIST01 rate/count denominator mismatch")
            count_key = "next_state_matches" if metric.startswith("next") else "full_state_matches"
            if conditional and _r15_integer(metrics[count_key]) != count:
                raise ValueError("HIST01 saved event count disagrees with rate")
            rates[metric].append(rate)
            events[metric] += int(count > 0)
    return {
        "unit": "replicate/batch; internal trials/crossings are not independent replicates",
        "exposures": exposures,
        "zero_denominator_replicates": no_exposure,
        "rates": {
            metric: {
                "mean": sum(values) / len(values),
                "ci95": _r15_interval(values, f"{label}/{metric}"),
                "replicates_with_any_event": _r15_binomial(events[metric], len(values)),
            }
            for metric, values in sorted(rates.items())
        },
    }


def _r15_scaling_pointwise_interval(cells: list[ScalingCellV3], label: str) -> dict[str, Any]:
    """Preserve the frozen draw order; an unidentified slope makes its CI unavailable."""
    if len(cells) < 2:
        raise ValueError("scaling bootstrap requires at least two cells")
    observed_x = [cell.x for cell in cells]
    if len(set(observed_x)) != len(observed_x):
        raise ValueError("scaling x coordinates must be unique")
    constant = all(all(cell.events) and min(cell.times) == max(cell.times) for cell in cells)
    if constant:
        slope = scaling_slope_v3(observed_x, [float(cell.times[0]) for cell in cells])
        slopes = [slope] * BOOTSTRAP_REPLICATES
    else:
        rng = _r15_bootstrap_rng(label)
        slopes = []
        for _ in range(BOOTSTRAP_REPLICATES):
            q50s: list[float] = []
            xs: list[float] = []
            for cell in cells:
                n = len(cell.times)
                indices = [rng.randrange(n) for _ in range(n)]
                curve = kaplan_meier_v3(
                    [cell.times[index] for index in indices],
                    [cell.events[index] for index in indices],
                )
                q50 = km_q50_v3(curve)
                if q50 is None:
                    break
                xs.append(cell.x)
                q50s.append(float(q50))
            if len(q50s) == len(cells):
                slopes.append(scaling_slope_v3(xs, q50s))
    unknown = BOOTSTRAP_REPLICATES - len(slopes)
    interval = (
        None
        if unknown
        else {
            "lower": _r15_bootstrap_percentile(slopes, 0.025),
            "upper": _r15_bootstrap_percentile(slopes, 0.975),
            "level": 0.95,
        }
    )
    result: dict[str, Any] = {
        "ci95": interval,
        "interval_bootstrap": {
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "finite_draws": len(slopes),
            "non_estimable_draws": unknown,
            "bounds": interval
            if interval is not None
            else {"lower": None, "upper": None, "level": 0.95},
            "label": label,
            "rng": "experiments.r15_estimators._bootstrap_rng",
            "non_estimable_policy": "any unidentified slope makes the unconditional percentile interval unavailable; no sign is assigned",
        },
    }
    if unknown:
        result["interval_unavailable"] = (
            "at least one bootstrap draw has a non-estimable Q50 and hence an unknown slope; no conditional interval is reported"
        )
    return result


def _r15_scaling(
    cells: dict[tuple[str, str], dict[str, Any]],
    records: dict[tuple[str, str], list[dict[str, Any]]],
    summaries: dict[tuple[str, str], dict[str, Any]],
    binding: str,
) -> list[dict[str, Any]]:
    groups: dict[tuple[str, str, int], list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for (attack, cell_id), cell in sorted(cells.items()):
        if attack in {"HIST-02", "RED-02", "RED-03", "RED-04", "RED-05"}:
            f = cell["factors"]
            construction = str(f.get("construction", "r125"))
            variant = (
                construction + "/" + str(f.get("policy", "")) + "/u=" + str(f.get("targets", 1))
            )
            groups[(attack, variant, int(f.get("state_count", 1)))].append((cell_id, cell))
    result = []
    for (attack, variant, k), items in sorted(groups.items()):
        estimable = [(cell_id, cell) for cell_id, cell in items if cell["region"] == "estimable"]
        row: dict[str, Any] = {
            "attack_id": attack,
            "variant": variant,
            "k": k,
            "estimable_cells": [cell_id for cell_id, _ in estimable],
            "stress_cells": [cell_id for cell_id, cell in items if cell["region"] == "stress"],
            "x": "state_bits; history_bits tracks state_bits",
            "y": "log2(KM Q50 evaluated candidates)",
            "eligible": False,
            "slope": None,
            "ci95": None,
        }
        if attack not in {"HIST-02", "RED-02"}:
            row["reason"] = "no primary slope declared for this endpoint/family"
        elif len(estimable) < 6:
            row["reason"] = "fewer than six frozen estimable widths"
        elif any(
            summaries.get((attack, c), {}).get("survival", {}).get("q50") is None
            or summaries[(attack, c)]["missing_replicates"]
            or summaries[(attack, c)]["excluded_execution_statuses"]
            for c, _ in estimable
        ):
            row["reason"] = "incomplete/non-estimable primary curve; no data-selected subset"
        else:
            row["eligible"] = True
            xs = [float(cell["factors"]["state_bits"]) for _, cell in estimable]
            works = [float(summaries[(attack, c)]["survival"]["q50"]) for c, _ in estimable]
            row["slope"] = scaling_slope_v3(xs, works)
            samples = [
                ScalingCellV3(
                    x,
                    tuple(
                        _r15_integer(r["metrics"][cell["analysis"]["primary_metric"]])
                        for r in records[(attack, c)]
                    ),
                    tuple(r["status"] == "success" for r in records[(attack, c)]),
                )
                for x, (c, cell) in zip(xs, estimable, strict=True)
            ]
            try:
                row.update(
                    _r15_scaling_pointwise_interval(
                        samples, f"{binding}/slope/{attack}/{variant}/{k}"
                    )
                )
            except ValueError as exc:
                row["interval_unavailable"] = str(exc)
        result.append(row)
    return result


def _r15_tmto(
    cells: list[dict[str, Any]], records: dict[tuple[str, str], list[dict[str, Any]]], binding: str
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for cell in cells:
        if cell["attack_id"] not in {"TMTO-01", "TMTO-02"}:
            continue
        factors = {name: value for name, value in cell["factors"].items() if name != "construction"}
        key = json.dumps({"attack_id": cell["attack_id"], **factors}, sort_keys=True)
        rows = [
            r for r in records[(cell["attack_id"], cell["cell_id"])] if r["status"] == "success"
        ]
        costs = []
        for name in ("offline_queries", "online_queries", "memory_entries"):
            values = [_r15_integer(r["metrics"][name]) for r in rows]
            costs.append(sum(values))
        for r in rows:
            if r["metrics"]["strategy"] != factors["strategy"]:
                raise ValueError("TMTO strategy differs from frozen factor")
            _r15_integer(r["metrics"]["history_queries"])
            if not 0 <= _r15_number(r["metrics"]["reuse_rate"]) <= 1:
                raise ValueError("TMTO reuse rate out of range")
        groups[key].append(
            {
                "cell_id": cell["cell_id"],
                "construction": cell["factors"]["construction"],
                "replicates": len(rows),
                "complete": not cell["missing_replicates"]
                and len(rows) == cell["expected_replicates"],
                "cost_sums": costs,
                "cost_means": [x / len(rows) for x in costs] if rows else None,
                "cost_ci95": {
                    name: _r15_interval(
                        [float(r["metrics"][name]) for r in rows],
                        f"{binding}/{cell['cell_id']}/{name}",
                    )
                    for name in (
                        "offline_queries",
                        "online_queries",
                        "memory_entries",
                        "history_queries",
                        "reuse_rate",
                    )
                },
                "history_queries_mean": sum(r["metrics"]["history_queries"] for r in rows)
                / len(rows)
                if rows
                else None,
                "reuse_rate_mean": sum(r["metrics"]["reuse_rate"] for r in rows) / len(rows)
                if rows
                else None,
            }
        )
    result = []
    for key, items in sorted(groups.items()):
        comparable = (
            all(item["complete"] for item in items)
            and len({item["replicates"] for item in items}) == 1
        )
        frontier = (
            pareto_frontier_v3(tuple(item["cost_sums"]) for item in items) if comparable else ()
        )
        result.append(
            {
                "factors": json.loads(key),
                "points": items,
                "cost_order": ["offline_queries", "online_queries", "memory_entries"],
                "frontier": [
                    item["cell_id"] for item in items if tuple(item["cost_sums"]) in frontier
                ],
                "pareto_available": comparable,
                "pareto_basis": "equal-replicate integer totals; same dominance as per-replicate means",
                "status_interpretation": "success is measurement completion, not attack success",
                "reuse_interpretation": "strategy-specific comparison/target/endpoint event; no cross-strategy efficacy ranking",
                "history_interpretation": "history_queries is additional work outside the predeclared three-cost frontier",
            }
        )
    return result


def _r15_mean_bands(
    groups: list[tuple[float, list[float]]], label: str, cell_refs: list[str]
) -> tuple[list[dict[str, Any]], bool]:
    constant = all(min(values) == max(values) for _, values in groups)
    points = (
        None
        if constant
        else simultaneous_mean_band_v3(
            groups, label=label, replicates=BOOTSTRAP_REPLICATES, level=0.95
        )
    )
    return [
        {
            "cell_ref": cell_refs[index],
            "replicates": len(values),
            "estimate": values[0] if points is None else points[index].estimate,
            "lower": values[0] if points is None else points[index].lower,
            "upper": values[0] if points is None else points[index].upper,
            "level": 0.95,
        }
        for index, (_, values) in enumerate(groups)
    ], constant


def _r15_simultaneous_families(
    cells: dict[tuple[str, str], dict[str, Any]],
    records: dict[tuple[str, str], list[dict[str, Any]]],
    binding: str,
) -> list[dict[str, Any]]:
    """Apply the frozen mean-band helper to complete, fixed eligible families."""
    eligible = {
        ("history-truncation", "full_collision_pairs"),
        ("layout-history", "plan_collision_rate"),
        ("deep-fold", "collision_pairs"),
        ("deep-vector", "affected_branches"),
        ("tmto", "online_queries"),
        ("parameter-grinding", "net_work_ratio"),
    }
    unavailable = {
        "history-crossing": "Holm cell-wise null hypotheses are unspecified; replicate-event exact intervals are reported separately",
        "history-step": "Holm cell-wise null hypotheses are unspecified; finite-domain events are reported separately",
        "parameter-uniformity": "the 93 joint counts required for the declared multinomial/Monte-Carlo band were not retained",
        "parameter-correlation": "Holm is applied separately in param02_permutation_tests; this is not a mean band",
        "statistical-controls": "raw stream anomaly flags do not reconstruct a calibrated battery-family summary",
    }
    families: dict[tuple[str, str], list[tuple[tuple[str, str], dict[str, Any]]]] = defaultdict(
        list
    )
    for key, cell in sorted(cells.items()):
        plan = cell["analysis"]
        families[(plan["multiplicity_family"], plan["primary_metric"])].append((key, cell))
    output = []
    for (family, metric), members in sorted(families.items()):
        label = f"{binding}/simultaneous/{family}/{metric}"
        result: dict[str, Any] = {
            "multiplicity_family": family,
            "primary_metric": metric,
            "declared_methods": sorted(
                {cell["analysis"].get("simultaneous_band", "unspecified") for _, cell in members}
            ),
            "cell_refs": [f"{attack}/{cell_id}" for (attack, cell_id), _ in members],
            "applied": False,
            "applied_method": None,
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "level": 0.95,
            "bootstrap_unit": "independent confirmatory replicate within each cell",
            "label": label,
            "bands": [],
        }
        if (family, metric) not in eligible:
            result["reason"] = (
                "Q50/RMST bands are reported separately in survival_simultaneous_families; means of raw stopped times are a different estimand"
                if any(_r15_cap(key[0], cell) is not None for key, cell in members)
                else unavailable.get(family, "no applicable frozen mean-band estimand")
            )
            output.append(result)
            continue
        groups: list[tuple[float, list[float]]] = []
        incomplete = []
        for index, (key, cell) in enumerate(members):
            rows = sorted(records.get(key, []), key=lambda row: row["replicate_id"])
            expected = cell["replicates"]
            if (
                len(rows) != expected
                or {row["replicate_id"] for row in rows} != set(range(expected))
                or any(row["status"] != "success" or metric not in row["metrics"] for row in rows)
            ):
                incomplete.append(f"{key[0]}/{key[1]}")
                continue
            groups.append((float(index), [_r15_number(row["metrics"][metric]) for row in rows]))
        if incomplete:
            result["reason"] = (
                "incomplete scientific coverage; the frozen family is not reduced to observed cells"
            )
            result["unavailable_cell_refs"] = incomplete
        elif len(groups) < 2:
            result["reason"] = (
                "the frozen simultaneous mean-band helper requires at least two cells"
            )
        else:
            result["bands"], constant = _r15_mean_bands(groups, label, result["cell_refs"])
            result["applied"] = True
            result["applied_method"] = "deterministic bootstrap maximum absolute mean deviation"
            result["degenerate_radius_zero"] = constant
            result["estimand"] = (
                "mean of within-replicate selected_work/baseline_work ratios; the separate paired_work_ratio is a ratio of sums"
                if family == "parameter-grinding"
                else "mean of the saved primary metric across independent replicates"
            )
        output.append(result)
    return output


def _r15_survival_simultaneous_families(
    cells: dict[tuple[str, str], dict[str, Any]],
    records: dict[tuple[str, str], list[dict[str, Any]]],
    summaries: dict[tuple[str, str], dict[str, Any]],
    binding: str,
) -> list[dict[str, Any]]:
    families: dict[tuple[str, str], list[tuple[tuple[str, str], dict[str, Any]]]] = defaultdict(
        list
    )
    for key, cell in sorted(cells.items()):
        if _r15_cap(key[0], cell) is not None:
            plan = cell["analysis"]
            families[(plan["multiplicity_family"], plan["primary_metric"])].append((key, cell))
    output: list[dict[str, Any]] = []
    for (family, metric), members in sorted(families.items()):
        common: dict[str, Any] = {
            "multiplicity_family": family,
            "primary_metric": metric,
            "declared_methods": sorted(
                {cell["analysis"].get("simultaneous_band", "unspecified") for _, cell in members}
            ),
            "cell_refs": [f"{attack}/{cell_id}" for (attack, cell_id), _ in members],
            "region_scope": "all frozen cells, including stress",
            "applied": False,
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "level": 0.95,
            "bootstrap_unit": "independent confirmatory replicate within each cell",
        }
        rmst: dict[str, Any] = {**common, "endpoint": "rmst", "bands": []}
        q50: dict[str, Any] = {**common, "endpoint": "q50", "bands": []}
        rmst["label"] = f"{binding}/simultaneous/{family}/{metric}/rmst"
        q50["label"] = f"{binding}/simultaneous/{family}/{metric}/q50"
        times: list[list[int]] = []
        events: list[list[bool]] = []
        taus: list[int] = []
        observed_q50: list[object] = []
        invalid: list[str] = []
        invalid_rmst: list[str] = []
        for key, cell in members:
            ref = f"{key[0]}/{key[1]}"
            rows = sorted(records.get(key, []), key=lambda row: row["replicate_id"])
            expected = cell["replicates"]
            survival = summaries.get(key, {}).get("survival")
            if (
                len(rows) != expected
                or {row["replicate_id"] for row in rows} != set(range(expected))
                or any(
                    row["status"] not in {"success", "censored"} or metric not in row["metrics"]
                    for row in rows
                )
                or not survival
            ):
                invalid.append(ref)
                continue
            cap = _r15_cap(key[0], cell)
            cell_times = [_r15_integer(row["metrics"][metric]) for row in rows]
            cell_events = [row["status"] == "success" for row in rows]
            if cap is None or any(
                time > cap
                or (not event and time != cap)
                or row["metrics"].get("censored") is not (not event)
                for time, event, row in zip(cell_times, cell_events, rows, strict=True)
            ):
                invalid.append(ref)
                continue
            tau = _r15_integer(survival["tau"])
            truncated_mean = statistics.fmean(min(time, tau) for time in cell_times)
            if cap < tau or not math.isclose(
                _r15_number(survival["rmst"]), truncated_mean, rel_tol=1e-12, abs_tol=1e-9
            ):
                invalid_rmst.append(ref)
            times.append(cell_times)
            events.append(cell_events)
            taus.append(tau)
            observed_q50.append(survival.get("q50"))
        if invalid or len(members) < 2:
            for result in (rmst, q50):
                result["reason"] = (
                    "incomplete/invalid scientific coverage or fewer than two cells; the frozen family is not reduced"
                )
                result["unavailable_cell_refs"] = invalid
            output.extend((rmst, q50))
            continue
        if invalid_rmst:
            rmst["reason"] = (
                "RMST requires tau<=cap and equality of KM RMST with the mean of min(time,tau)"
            )
            rmst["unavailable_cell_refs"] = invalid_rmst
        else:
            groups = [
                (float(index), [float(min(time, tau)) for time in cell_times])
                for index, (cell_times, tau) in enumerate(zip(times, taus, strict=True))
            ]
            rmst["bands"], rmst["degenerate_radius_zero"] = _r15_mean_bands(
                groups, rmst["label"], rmst["cell_refs"]
            )
            for point, tau in zip(rmst["bands"], taus, strict=True):
                point["tau"] = tau
            rmst["applied"] = True
            rmst["applied_method"] = (
                "deterministic bootstrap maximum absolute RMST deviation via mean(min(time,tau)) under administrative censoring"
            )
        unavailable_q50 = [
            ref
            for ref, estimate in zip(q50["cell_refs"], observed_q50, strict=True)
            if estimate is None
        ]
        if unavailable_q50:
            q50["reason"] = (
                "observed Q50 is non-estimable in the complete frozen family; no cells are removed"
            )
            q50["unavailable_cell_refs"] = unavailable_q50
        else:
            estimates = [_r15_number(estimate) for estimate in observed_q50]
            constant = all(
                all(cell_events) and min(cell_times) == max(cell_times)
                for cell_times, cell_events in zip(times, events, strict=True)
            )
            deviations = []
            if not constant:
                rng = derived_random(q50["label"], "q50-simultaneous-bootstrap")
                for _ in range(BOOTSTRAP_REPLICATES):
                    deviation = 0.0
                    for cell_times, cell_events, estimate in zip(
                        times, events, estimates, strict=True
                    ):
                        indices = [rng.randrange(len(cell_times)) for _ in cell_times]
                        draw = km_q50_v3(
                            kaplan_meier_v3(
                                [cell_times[index] for index in indices],
                                [cell_events[index] for index in indices],
                            )
                        )
                        deviation = max(
                            deviation, abs(draw - estimate) if draw is not None else math.inf
                        )
                    deviations.append(deviation)
            finite_count = sum(math.isfinite(value) for value in deviations)
            # The frozen percentile interpolates adjacent order statistics. An
            # infinite endpoint stays non-finite, never a discarded bootstrap draw.
            upper_index = math.ceil((BOOTSTRAP_REPLICATES - 1) * 0.95)
            if constant:
                radius: float | None = 0.0
            elif finite_count > upper_index:
                radius = _percentile(sorted(deviations), 0.95)
            else:
                radius = None
            q50.update(
                applied=True,
                applied_method="deterministic bootstrap maximum absolute KM Q50 deviation; non-estimable draws have infinite deviation",
                degenerate_radius_zero=constant,
                non_estimable_draws=0 if constant else BOOTSTRAP_REPLICATES - finite_count,
                finite_draws=BOOTSTRAP_REPLICATES if constant else finite_count,
                finite=radius is not None,
                radius=radius,
                bands=[
                    {
                        "cell_ref": ref,
                        "replicates": len(times[index]),
                        "estimate": estimate,
                        "lower": estimate - radius if radius is not None else None,
                        "upper": estimate + radius if radius is not None else None,
                        "level": 0.95,
                    }
                    for index, (ref, estimate) in enumerate(
                        zip(q50["cell_refs"], estimates, strict=True)
                    )
                ],
            )
            if radius is None:
                q50["reason"] = (
                    "the 95% maximum-deviation radius is non-finite; non-estimable draws remain in the bootstrap denominator"
                )
        output.extend((rmst, q50))
    return output


def _r15_stat(rows: list[dict[str, Any]]) -> dict[str, Any]:
    for row in rows:
        jointly_completed = (
            row["metrics"].get("nist_completed") is True
            and row["metrics"].get("practrand_completed") is True
        )
        if jointly_completed != (row["status"] == "success"):
            raise ValueError("STAT completion flags disagree with terminal status")
    batteries = {}
    for battery, prefix in (("NIST-STS", "nist"), ("PractRand", "practrand")):
        completed = [r for r in rows if r["metrics"].get(prefix + "_completed") is True]
        batteries[battery] = {
            "completed_replicates": len(completed),
            "uncompleted_replicates": len(rows) - len(completed),
            "flagged_lines": sum(
                _r15_integer(r["metrics"]["nist_flagged_lines"]) for r in completed
            )
            if prefix == "nist"
            else None,
            "failures": sum(_r15_integer(r["metrics"]["practrand_fail_count"]) for r in completed)
            if prefix == "practrand"
            else None,
            "suspicious": sum(
                _r15_integer(r["metrics"]["practrand_suspicious_count"]) for r in completed
            )
            if prefix == "practrand"
            else None,
        }
    complete = [
        r
        for r in rows
        if r["metrics"].get("nist_completed") is True
        and r["metrics"].get("practrand_completed") is True
    ]
    for r in complete:
        if type(r["metrics"].get("raw_anomaly_indicator")) is not bool:
            raise ValueError("STAT raw anomaly indicator must be bool")
    return {
        "batteries": batteries,
        "raw_anomaly_probability": _r15_binomial(
            sum(r["metrics"]["raw_anomaly_indicator"] for r in complete), len(complete)
        ),
        "adjusted_anomaly_rate": None,
        "interpretation": "descriptive raw flags by independently generated stream replicate; calibrated battery-family Holm endpoint unavailable from flags alone",
        "scope": "local NIST-STS/PractRand amendment; no inferred TestU01 completion",
    }


def r15_analysis(datasets: list[Path], configs: Path) -> dict[str, Any]:
    records, bindings, coverage = _r15_load(datasets, configs)
    cells = _config_cells(configs)
    binding = hashlib.sha256(
        canonical_json(
            {
                "datasets": sorted(
                    (
                        {key: item[key] for key in ("ledger_root", "records", "provenance")}
                        for item in bindings
                    ),
                    key=lambda item: item["ledger_root"],
                ),
                "configs": coverage["config_sha256"],
            }
        )
    ).hexdigest()
    tau_groups: dict[tuple[str, int], list[int]] = defaultdict(list)
    for (attack, _), cell in cells.items():
        cap = _r15_cap(attack, cell)
        if cap is not None and cell["region"] == "estimable":
            tau_groups[(attack, int(cell["factors"].get("state_count", 1)))].append(cap)
    summaries: dict[tuple[str, str], dict[str, Any]] = {}
    mi_tests: list[dict[str, Any]] = []
    for (attack, cell_id), cell in sorted(cells.items()):
        rows = records.get((attack, cell_id), [])
        scientific = [r for r in rows if r["status"] in {"success", "no-success", "censored"}]
        metric = cell["analysis"]["primary_metric"]
        label = f"{binding}/{attack}/{cell_id}"
        numbers: dict[str, list[float]] = defaultdict(list)
        for r in scientific:
            if metric not in r["metrics"] and attack != "STAT-01":
                raise ValueError("R15 scientific record lacks its frozen primary metric")
            for name, value in r["metrics"].items():
                if (
                    isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and not name.startswith("permutation_p_")
                    and not (attack == "HIST-01" and name.endswith("match_rate"))
                ):
                    numbers[name].append(_r15_number(value))
        summary: dict[str, Any] = {
            "attack_id": attack,
            "cell_id": cell_id,
            "factors": cell["factors"],
            "region": cell["region"],
            "analysis": cell["analysis"],
            "config_sha256": coverage["config_sha256"][attack],
            "budget": cell["budget"],
            "records": len(rows),
            "expected_replicates": cell["replicates"],
            "observed_replicates": len(rows),
            "missing_replicates": cell["replicates"] - len(rows),
            "statuses": dict(sorted(Counter(r["status"] for r in rows).items())),
            "excluded_execution_statuses": dict(
                sorted(
                    Counter(
                        r["status"] for r in rows if r["status"] in {"error", "timeout"}
                    ).items()
                )
            ),
            "metrics": {
                name: {"n": len(v), "mean": sum(v) / len(v), "min": min(v), "max": max(v)}
                for name, v in sorted(numbers.items())
            },
        }
        if numbers.get(metric) and _r15_cap(attack, cell) is None and attack != "HIST-01":
            summary["metrics"][metric]["ci95"] = _r15_interval(numbers[metric], label + "/primary")
        if _r15_cap(attack, cell) is not None:
            tau = min(tau_groups[(attack, int(cell["factors"].get("state_count", 1)))])
            summary["survival"] = _r15_survival(attack, cell, rows, tau, label)
        if attack in {"HIST-05", "HIST-06", "LAYOUT-04", "BRANCH-05"}:
            collision_values = [r["metrics"][metric] for r in scientific if metric in r["metrics"]]
            if attack in {"HIST-05", "BRANCH-05"}:
                collision_values = [_r15_integer(value) for value in collision_values]
            elif any(not 0 <= _r15_number(value) <= 1 for value in collision_values):
                raise ValueError("R15 collision rate must lie in [0,1]")
            summary["replicates_with_any_collision"] = {
                **_r15_binomial(
                    sum(value > 0 for value in collision_values), len(collision_values)
                ),
                "event": "at least one saved primary collision in the complete replicate budget",
                "interpretation": "later descriptive batch-level endpoint; not a per-pair probability or a security-bit bound",
            }
        if attack == "HIST-01":
            summary["crossing"] = _r15_crossing(rows, cell, label)
            for name, result in summary["crossing"]["rates"].items():
                summary["metrics"][name] = {
                    "n": result["replicates_with_any_event"]["replicates"],
                    "mean": result["mean"],
                    "ci95": result["ci95"],
                }
            summary["primary_mean_interpretation"] = (
                "use crossing.rates; zero-exposure stored rates are undefined"
            )
        elif attack == "HIST-03":
            summary["event_probability"] = _r15_binomial(
                sum(r["status"] == "success" for r in scientific), len(scientific)
            )
            summary["no_success_interpretation"] = (
                "exhaustive finite-domain absence; not scientific right-censoring"
            )
        elif attack == "PARAM-02":
            for r in scientific:
                m = r["metrics"]
                if (
                    _r15_integer(m["permutations"]) != 5000
                    or _r15_integer(m["samples"]) != cell["factors"]["samples"]
                ):
                    raise ValueError("PARAM02 permutation/sample count differs from frozen design")
                if not math.isclose(
                    _r15_number(m["mutual_information"]),
                    max(_r15_number(m["mi_candidate"]), _r15_number(m["mi_persistent"])),
                ):
                    raise ValueError("PARAM02 primary MI differs from saved endpoint maximum")
                for endpoint in ("candidate", "persistent"):
                    p = _r15_number(m[f"permutation_p_{endpoint}"])
                    if not 1 / 5001 <= p <= 1 or not math.isclose(
                        p * 5001, round(p * 5001), abs_tol=1e-8
                    ):
                        raise ValueError(
                            "PARAM02 permutation p-value is outside its frozen plus-one grid"
                        )
                    mi_tests.append(
                        {
                            "cell_id": cell_id,
                            "replicate_id": r["replicate_id"],
                            "endpoint": endpoint,
                            "mi": _r15_number(m[f"mi_{endpoint}"]),
                            "p": p,
                        }
                    )
            summary["permutation_inference"] = (
                "individual replicate tests; conservative F4 Holm operationalization over all planned replicate x candidate/persistent endpoints in parameter-correlation; config does not specify a replicate-combination global test"
            )
        elif attack == "PARAM-03" and scientific:
            numerator = [_r15_number(r["metrics"]["selected_work"]) for r in scientific]
            denominator = [
                _r15_number(r["metrics"]["full_evaluation_baseline_work"]) for r in scientific
            ]
            if any(d <= 0 for d in denominator):
                raise ValueError("PARAM03 paired baseline must be positive")
            summary["paired_work_ratio"] = {
                "estimate": sum(numerator) / sum(denominator),
                "pairs": len(numerator),
                "ci95": asdict(
                    paired_bootstrap_ratio_interval_v3(
                        numerator, denominator, label=label + "/paired-ratio"
                    )
                ),
                "unit": "within-replicate selected work versus full evaluation of the same inspected candidates",
            }
        elif attack == "BRANCH-06" and scientific:
            for name in ("hamming_distance_sum", "first_divergence_sum"):
                values = []
                for r in scientific:
                    intervention_count = _r15_integer(r["metrics"]["interventions"])
                    if intervention_count == 0:
                        raise ValueError("BRANCH06 interventions must be positive")
                    values.append(_r15_integer(r["metrics"][name]) / intervention_count)
                summary[name.removesuffix("_sum") + "_per_intervention"] = {
                    "mean": sum(values) / len(values),
                    "ci95": _r15_interval(values, label + "/" + name),
                }
        elif attack == "STAT-01":
            summary["statistical_controls"] = _r15_stat(rows)
        summaries[(attack, cell_id)] = summary
    planned_mi_tests = sum(
        cell["replicates"] * 2 for (attack, _), cell in cells.items() if attack == "PARAM-02"
    )
    adjusted = holm_adjust_v3(
        [r["p"] for r in mi_tests] + [1.0] * (planned_mi_tests - len(mi_tests))
    )
    for test, adjusted_p in zip(mi_tests, adjusted, strict=False):
        test["p_holm"] = adjusted_p
    output_cells = list(summaries.values())
    figures = {
        figure.figure_id: {
            "figure_id": figure.figure_id,
            "title": figure.title,
            "attack_ids": list(figure.attack_ids),
            "fields": list(figure.fields),
            "transform": figure.transform,
            "uncertainty": figure.uncertainty,
            "cells": [
                c
                for a, c in summaries
                if a in figure.attack_ids and summaries[(a, c)]["observed_replicates"]
            ],
            "cell_refs": [
                f"{a}/{c}"
                for a, c in summaries
                if a in figure.attack_ids and summaries[(a, c)]["observed_replicates"]
            ],
            "status": "schematic"
            if figure.figure_id == "F01"
            else "exploratory-application-outside-R15"
            if figure.figure_id in {"F10", "F12", "F13"}
            else "engineering-evidence-separate"
            if figure.figure_id == "F15"
            else "descriptive-battery-controls"
            if figure.figure_id == "F14"
            else "recovered-R15",
        }
        for figure in FIGURES_V3
    }
    return {
        "schema": "sigma-final-r15-analysis-v1",
        "analysis_binding_sha256": binding,
        "methods": {
            "bootstrap_replicates": BOOTSTRAP_REPLICATES,
            "bootstrap_unit": "confirmatory replicate",
            "primary_interval_level": 0.95,
            "zero_event_one_sided_level": 0.99,
            "rmst_tau_numerically_preregistered": False,
            "param02_holm_scope_decision": "conservative F4 family of all planned replicate x endpoint tests; missing planned tests padded with p=1, no combined global test",
        },
        "dataset_bindings": bindings,
        "coverage": coverage,
        "cells": output_cells,
        "scaling_curves": _r15_scaling(cells, records, summaries, binding),
        "tmto_groups": _r15_tmto(output_cells, records, binding),
        "simultaneous_families": _r15_simultaneous_families(cells, records, binding),
        "survival_simultaneous_families": _r15_survival_simultaneous_families(
            cells, records, summaries, binding
        ),
        "param02_permutation_tests": mi_tests,
        "param02_global_test": None,
        "param02_holm_planned_tests": planned_mi_tests,
        "param02_holm_resolution": {
            "permutations": 5000,
            "minimum_attainable_adjusted_p": min(1.0, planned_mi_tests / 5001)
            if planned_mi_tests
            else None,
            "resolution_allows_rejection_at_005": 0 < planned_mi_tests / 5001 <= 0.05,
            "interpretation": "a non-rejection cannot establish absence of association; with 256 planned tests the plus-one grid prevents any Holm rejection at 5%",
        },
        "figures": figures,
        "tables": [
            {
                "table_id": name,
                "data_refs": [
                    "dataset_bindings",
                    "coverage",
                    "cells",
                    "scaling_curves",
                    "tmto_groups",
                ],
                "interpretation": "claims and final synthesis supplied by the coordinator"
                if name in {"claims-evidence", "theorem-assumption-status", "limitations"}
                else "existing predeclared table; no new parallel table",
            }
            for name in TABLES_V3
        ],
        "limitations": [
            "RMST tau was not numerically preregistered; min frozen design cap is an explicit post-data analysis decision, not a retroactive preregistration.",
            "Timeout/error are excluded from scientific estimators and separately counted; missing data never become no-success or scientific censoring.",
            "HIST02 (H,S) collisions omit persistent binding; coalescence theorem also fixes context, binding and round index.",
            "HIST05 counts collision pairs, not first-hit work; no survival-Q50 slope is fitted to these counts; count-regression response summary was not frozen.",
            "RED endpoints count candidate traces, excluding RED03 target construction and RED05 target preparation; they are not complete primitive-query costs.",
            "Original reduced runners populate observed resource budgets with declared/scaled accounting; these fields are not independent measurements of primitive calls, CPU or wall time.",
            "RED04 skips target17 but records censor cap rather than cap-1 evaluated alternatives; original one-unit endpoint convention is preserved.",
            "TMTO completion is not attack success; reuse denominators differ by strategy; history queries are separate from the predeclared three-cost frontier.",
            "PARAM01 lacks the 93 joint counts, so exact joint GOF and simultaneous multinomial intervals cannot be reconstructed from saved summaries.",
            "PARAM02 MI is association; individual 5000-permutation p-values are preserved and Holm-adjusted, never averaged into a test.",
            "For 256 planned PARAM02 tests, the smallest attainable Holm p-value is 256/5001, above 0.05; this conservative operationalization has no resolution for rejection at 5%.",
            "HIST06/LAYOUT04 save adaptive collision metrics and only unique-plan counts for fixed/values-only; complete three-way collision endpoints are unavailable.",
            "BRANCH06 first divergence is a branch index (branch_count for no difference), not a temporal divergence round; intervention events are not independent replicates.",
            "No additive security bits, constant-time, ASIC/GPU/VDF/PoSW or cryptographic-audit verdict follows from these empirical endpoints.",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, action="append", default=[])
    parser.add_argument("--configs", type=Path, required=True)
    parser.add_argument("--source-root", type=Path, default=Path.cwd())
    parser.add_argument("--suite-workspace", type=Path)
    parser.add_argument("--suite-config", type=Path)
    parser.add_argument("--suite-manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if bool(args.suite_workspace) != bool(args.suite_config) or bool(args.suite_workspace) != bool(
        args.suite_manifest
    ):
        parser.error("supplemental analysis requires workspace, config and manifest together")
    if not args.dataset and not args.suite_workspace:
        parser.error("at least one audited dataset or supplemental workspace is required")
    output = args.output.resolve()
    inputs = args.dataset + ([args.suite_workspace] if args.suite_workspace else [])
    if any(
        output.is_relative_to(path.resolve()) or path.resolve().is_relative_to(output)
        for path in inputs
    ):
        parser.error("analysis output must be separate from input datasets")
    if output.exists() and any(output.iterdir()):
        parser.error("analysis output must be empty; prior evidence is preserved")
    output.mkdir(parents=True, exist_ok=True)
    bindings = analysis_bindings(args.configs, args.suite_config, args.source_root)
    r15 = r15_analysis(args.dataset, args.configs)
    _write_json(output / "r15-analysis.json", r15)
    supplemental = (
        supplemental_analysis(args.suite_workspace, args.suite_config, args.suite_manifest)
        if args.suite_workspace
        else None
    )
    if supplemental:
        _write_json(output / "supplemental-analysis.json", supplemental)
    claims = claim_ledger(r15, supplemental, args.source_root)
    _write_json(output / "claim-ledger.json", claims)
    figures = render_figures(output, r15, supplemental)
    write_tables(output, r15, supplemental, claims)
    write_report(output, r15, supplemental, figures)
    if analysis_bindings(args.configs, args.suite_config, args.source_root) != bindings:
        raise RuntimeError(
            "analysis code/configuration changed during computation; output retained for review"
        )
    evidence = {
        "schema": "sigma-final-evidence-index-v1",
        "analysis": bindings,
        "dataset_bindings": r15.get("dataset_bindings", []),
        "supplemental_bindings": supplemental["bindings"] if supplemental else None,
        "coverage": r15.get("coverage", {}),
        "review": "pending separate reviewer; R16 external review remains open",
        "files": {
            str(path.relative_to(output)): sha256_file(path)
            for path in sorted(output.rglob("*"))
            if path.is_file()
        },
    }
    _write_json(output / "evidence-index.json", evidence)
    print(
        json.dumps(
            {
                "output": str(output),
                "evidence_index_sha256": sha256_file(output / "evidence-index.json"),
                "coverage": r15.get("coverage", {}),
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
