"""Prospective SIGMA-FINAL cases, existing-API adapters and receipt-bound acquisition."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import itertools
import json
import math
import os
import platform
import resource
import shutil
import signal
import ssl
import statistics
import subprocess
import sys
import threading
import time
import traceback
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import replace
from pathlib import Path
from typing import Any, BinaryIO, cast
from unittest.mock import patch

from sigma.backends import MultiprocessingTreeBackend
from sigma.binding import derive_trajectory_parameters, prepare_binding_v3
from sigma.incremental import IncrementalSigmaV2
from sigma.instrumentation import capture_oracle_inputs
from sigma.outputs import SigmaDigestV2
from sigma.presets import get_preset
from sigma.rounds import TraceConfig, TracePolicy
from sigma.rounds.backends_v3 import ProcessDeepBranchBackendV3, ThreadDeepBranchBackendV3
from sigma.sources import BytesSource, SourceLimitError
from sigma.spec.ids_v3 import SuiteIdV3
from sigma.v2 import (
    _anchor_engine,
    hash_bytes,
    hash_chunks,
    hash_file,
    hash_reader,
    trace_bytes,
    verify_full,
)
from sigma.v3 import (
    CancellationTokenV3,
    EvaluationCancelledV3,
    ExplicitAuditEvidenceV3,
    IncrementalSigmaV3,
    SigmaContextV3,
    SigmaDigestV3,
    digest_file_v3,
    digest_from_evaluation_v3,
    evaluate_v3,
    verify_explicit_full_v3,
    verify_full_v3,
    verify_structure_v3,
)

from .common import (
    canonical_json,
    derived_random,
    environment_manifest,
    host_measurement_state,
    sha256_file,
)
from .exp01_canonicality import _independent_result
from .exp10_memory import _proc_rss_bytes, _rss_bytes
from .r15_data import (
    RunKeyV3,
    atomic_write_record_v3,
    build_ledger_v3,
    receipt_path_v3,
    record_path_v3,
)

RECORD_SCHEMA = "sigma-final-record-v1"
STATUSES = {"success", "not-applicable", "timeout", "error", "cancelled"}
PHASES = ("C1", "C2", "D1", "B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "CONTROL")
NOMINAL_COUNTS = {
    "C1": 1056,
    "C2": 384,
    "D1": 78336,
    "B1": 1700,
    "B2": 340,
    "B3": 360,
    "B4": 240,
    "B5": 120,
    "B6": 460,
    "B7": 108,
    "B8": 5184,
    "CONTROL": 576,
}
_VALIDATED_CONFIGS: set[str] = set()


def load_config(path: Path) -> dict[str, Any]:
    config = json.loads(path.read_text(encoding="utf-8"))
    validate_config(config)
    return config


def config_digest(config: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(config)).hexdigest()


def validate_config(config: dict[str, Any]) -> None:
    """Reject malformed or expanded designs before subprocesses or acquisition."""
    boolean_fields = {
        "independent_consumer",
        "stat_tool_dirs_isolated",
        "selection_limit_includes_preparation",
        "no_r15_seed_reuse",
        "same_input_across_suites",
    }

    def numeric_types(value: Any, field: str = "") -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                numeric_types(child, key)
        elif isinstance(value, list):
            for child in value:
                numeric_types(child, field)
        elif isinstance(value, bool):
            if field not in boolean_fields:
                raise ValueError(f"bool cannot represent numeric config field: {field}")
        elif isinstance(value, float):
            if not math.isfinite(value) or field not in {
                "level",
                "rss_sampling_seconds",
                "wall_seconds",
            }:
                raise ValueError(
                    f"config number must be finite and have the expected type: {field}"
                )
        elif isinstance(value, int) and value < 0:
            raise ValueError(f"config integer cannot be negative: {field}")

    def integer(value: Any, name: str, minimum: int, maximum: int) -> None:
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"config {name} must be an integer in [{minimum}, {maximum}]")

    numeric_types(config)
    digest = config_digest(config)
    if digest in _VALIDATED_CONFIGS:
        return
    try:
        if (
            config.get("schema") != "sigma-final-suite-config-v1"
            or config["experiment"] != "SIGMA-FINAL"
        ):
            raise ValueError("unexpected final-suite configuration")
        for field in ("namespace", "pilot_namespace"):
            value = config[field]
            if (
                not isinstance(value, str)
                or not value.startswith("sigma-final-")
                or any(not (char.isalnum() or char == "-") for char in value)
            ):
                raise ValueError("invalid supplemental namespace")
        if not config["pilot_namespace"].endswith("-pilot-v1") or (
            config["namespace"] != "sigma-final-20261212-v1"
            and not config["namespace"].endswith("-pilot-v1")
        ):
            raise ValueError("supplemental namespace must be final or separately identified pilot")
        if (
            not isinstance(config["master_seed"], str)
            or not config["master_seed"]
            or config["no_r15_seed_reuse"] is not True
        ):
            raise ValueError("supplement requires its independent seed namespace")
        limits = config["limits"]
        for field, cap in (
            ("max_input_bytes", 1 << 30),
            ("max_spool_bytes", 1 << 30),
            ("max_memory_bytes", 1 << 30),
            ("rss_bytes", (1 << 63) - 1),
            ("workers_max", 4),
            ("stream_read_bytes", 1 << 30),
            ("selection_cap", 32768),
        ):
            integer(limits[field], field, 1, cap)
        if limits["max_memory_bytes"] > limits["max_spool_bytes"]:
            raise ValueError("memory threshold exceeds spool ceiling")
        for field in ("wall_seconds", "rss_sampling_seconds"):
            value = limits[field]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value <= 0
            ):
                raise ValueError(f"config {field} must be finite and positive")
        if not 0 < config["analysis"]["level"] < 1:
            raise ValueError("confidence level must lie strictly between zero and one")
        expected = config["expected_counts"]
        if set(expected) != set(NOMINAL_COUNTS):
            raise ValueError("unexpected supplemental phases")
        for phase, maximum in NOMINAL_COUNTS.items():
            integer(expected[phase], phase, 1, maximum)
        allowed = {
            "lightweight-v2-2",
            "reference-v2-2",
            "simultaneous-v2-2",
            "paranoid-wide-v2-2",
            "paranoid-deep-v2-2",
            "paranoid-deep-vector-v2-2",
            "REFERENCE_IAP_V3",
            "DEEP_V3",
            "DEEP_VECTOR_V3",
            "REFERENCE_IAP_HISTORY_V3",
            "DEEP_HISTORY_V3",
            "DEEP_VECTOR_HISTORY_V3",
            "SHA256",
            "SHA512",
            "SHA3-512",
            "BLAKE2b-512",
            "SHAKE256-512",
        }
        suites = _sigma_suites(config) + config["suites"]["standard"]
        if len(suites) != len(set(suites)) or set(suites) != allowed:
            raise ValueError("supplemental suite registry differs from authorized scope")
        actual: Counter[str] = Counter()
        for case in iter_cases(config):
            factors = case["factors"]
            integer(factors["bytes"], "input bytes", 0, limits["max_input_bytes"])
            if factors["suite"] not in allowed or factors.get("backend", "serial") not in {
                "serial",
                "thread-2",
                "thread-4",
                "process-2",
                "process-4",
            }:
                raise ValueError("unsupported suite/backend in supplemental matrix")
            actual[case["phase"]] += 1
            if actual[case["phase"]] > expected[case["phase"]]:
                raise ValueError("expanded matrix exceeds declared counts")
        if actual != expected or len({item["id"] for item in config["performance"]}) != 8:
            raise ValueError("supplemental counts do not match matrix")
        planned = {item["id"]: item["planned"] for item in config["performance"]}
        planned.update(
            C1=config["conformance"]["expected_base"],
            C2=config["conformance"]["expected_corruption"],
            D1=config["differential"]["expected_pairs"],
            CONTROL=config["cost_controls"]["planned"],
        )
        if planned != expected or config["performance_planned"] != sum(
            expected[phase] for phase in expected if phase.startswith("B")
        ):
            raise ValueError("planned totals differ from expanded matrix")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"malformed supplemental configuration: {exc}") from exc
    _VALIDATED_CONFIGS.add(digest)


def _sigma_suites(config: dict[str, Any]) -> list[str]:
    return config["suites"]["v22"] + config["suites"]["r12"] + config["suites"]["r125"]


def _case(
    config: dict[str, Any], phase: str, factors: dict[str, Any], replicate: int
) -> dict[str, Any]:
    cell = hashlib.sha256(canonical_json(factors)).hexdigest()[:24]
    key = RunKeyV3(config["namespace"], phase, cell, replicate)
    corpus = factors.get("corpus", "uniform")
    message_id = f"{config['namespace']}/input/{corpus}/{factors['bytes']}/{replicate}"
    return {
        "run_key": key.stable_id,
        "phase": phase,
        "case_id": cell,
        "replicate_id": replicate,
        "factors": factors,
        "message_id": message_id,
    }


def iter_cases(config: dict[str, Any], phases: list[str] | None = None) -> Iterator[dict[str, Any]]:
    selected = set(phases or PHASES)
    suites = _sigma_suites(config)
    conform = config["conformance"]
    if "C1" in selected:
        for suite, size, rep in itertools.product(
            suites, conform["sizes"], range(conform["repetitions"])
        ):
            yield _case(
                config, "C1", {"suite": suite, "bytes": size, "operation": "conformance"}, rep
            )
    if "C2" in selected:
        for suite, corruption, rep in itertools.product(
            suites, conform["corruption_classes"], range(conform["corruption_repetitions"])
        ):
            yield _case(
                config,
                "C2",
                {"suite": suite, "bytes": 64, "operation": "corruption", "corruption": corruption},
                rep,
            )
    if "D1" in selected:
        design = config["differential"]
        for suite, size, corpus, rep in itertools.product(
            design["suites"],
            design["input_bytes"],
            design["corpora"],
            range(design["pairs_per_cell"]),
        ):
            yield _case(
                config,
                "D1",
                {"suite": suite, "bytes": size, "corpus": corpus, "operation": "diffusion"},
                rep,
            )
    for design in config["performance"]:
        phase = design["id"]
        if phase not in selected:
            continue
        variants: list[tuple[str, str, dict[str, Any]]]
        if phase == "B6":
            variants = [
                (s, b, {})
                for group in ("v22_tree", "v3_deep")
                for s in design[group]["suites"]
                for b in design[group]["backends"]
            ]
        elif phase == "B8":
            variants = [
                (s, "serial", {"target_round": t, "state_count": k})
                for s, t, k in itertools.product(
                    design["v22"]["suites"], design["v22"]["t"], design["v22"]["k"]
                )
            ]
            variants += [
                (s, "serial", {"t_bin": t, "state_count": k})
                for s, t, k in itertools.product(
                    design["v3"]["suites"], design["v3"]["t_bins"], design["v3"]["k"]
                )
            ]
        else:
            variants = [(s, "serial", {}) for s in design["suites"]]
        repetitions = design.get("repetitions", design.get("repetitions_per_cell"))
        for (suite, backend, extra), size, chunk, rep in itertools.product(
            variants, design["input_bytes"], design.get("chunk_bytes", [None]), range(repetitions)
        ):
            factors = {
                "suite": suite,
                "bytes": size,
                "operation": design["operation"],
                "backend": backend,
                "warmups": design.get("warmups", 0),
                **extra,
            }
            if chunk is not None:
                factors["chunk_bytes"] = chunk
            yield _case(config, phase, factors, rep)
    if "CONTROL" in selected:
        design = config["cost_controls"]
        for suite, size, condition, rep in itertools.product(
            config["suites"]["r12"] + config["suites"]["r125"],
            design["input_bytes"],
            design["conditions"],
            range(design["repetitions"]),
        ):
            yield _case(
                config,
                "CONTROL",
                {
                    "suite": suite,
                    "bytes": size,
                    "operation": "cost-matched",
                    "condition": condition,
                    "control": "concat-four" if rep % 2 == 0 else "iterated-sha512",
                },
                rep,
            )


def _key(case: dict[str, Any], config: dict[str, Any]) -> RunKeyV3:
    return RunKeyV3(config["namespace"], case["phase"], case["case_id"], case["replicate_id"])


def message_chunks(
    config: dict[str, Any],
    message_id: str,
    size: int,
    corpus: str = "uniform",
    chunk: int = 1 << 20,
) -> Iterator[bytes]:
    if not 0 <= size <= config["limits"]["max_input_bytes"] or chunk <= 0:
        raise ValueError("input/chunk size is outside frozen limits")
    seed = derived_random(config["master_seed"], message_id).randbytes(32)
    offset = 0
    cached_index = -1
    block = b""
    while offset < size:
        length = min(chunk, size - offset)
        if corpus == "uniform":
            # Each fixed block is independent of execution chunk boundaries.
            block_index, within = divmod(offset, 65536)
            if block_index != cached_index:
                block = hashlib.shake_256(seed + block_index.to_bytes(8, "big")).digest(65536)
                cached_index = block_index
            data = block[within : within + min(length, 65536 - within)]
        elif corpus == "counter":
            first = int.from_bytes(seed[:8], "big")
            start = offset // 8
            blocks = b"".join(
                ((first + index) % (1 << 64)).to_bytes(8, "big")
                for index in range(start, (offset + length + 7) // 8)
            )
            data = blocks[offset % 8 : offset % 8 + length]
        elif corpus == "alternating":
            data = bytes(
                seed[index] if index < 16 else (0xAA if index % 2 == 0 else 0x55)
                for index in range(offset, offset + length)
            )
        else:
            raise ValueError(f"unknown corpus: {corpus}")
        offset += len(data)
        yield data


def message_bytes(config: dict[str, Any], case: dict[str, Any]) -> bytes:
    factors = case["factors"]
    return b"".join(
        message_chunks(
            config, case["message_id"], factors["bytes"], factors.get("corpus", "uniform")
        )
    )


def _context(suite: str, config: dict[str, Any], factors: dict[str, Any]) -> Any:
    label = f"{config['namespace']}/context/{factors.get('corpus', 'uniform')}"
    seed = hashlib.sha256(label.encode()).digest()
    common = {"salt": seed[:16], "challenge": seed[16:], "application_context": label.encode()}
    if suite.endswith("-v2-2"):
        return get_preset(
            suite,
            target_round=factors.get("target_round", 17),
            state_count=factors.get("state_count", 3),
            **common,
        )
    return SigmaContextV3.for_suite(SuiteIdV3[suite], **common)


def _backend(name: str) -> Any:
    if name == "serial":
        return None
    kind, workers = name.split("-")
    return (ThreadDeepBranchBackendV3 if kind == "thread" else ProcessDeepBranchBackendV3)(
        int(workers)
    )


def _standard(suite: str) -> Any:
    constructors: dict[str, Any] = {
        "SHA256": hashlib.sha256,
        "SHA512": hashlib.sha512,
        "SHA3-512": hashlib.sha3_512,
        "BLAKE2b-512": hashlib.blake2b,
        "SHAKE256-512": hashlib.shake_256,
    }
    return constructors[suite]()


def _standard_digest(engine: Any, suite: str) -> bytes:
    return engine.digest(64) if suite == "SHAKE256-512" else engine.digest()


def _child_cpu_ns() -> int:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((usage.ru_utime + usage.ru_stime) * 1_000_000_000)


def _view(digest: Any) -> dict[str, Any]:
    if isinstance(digest, bytes):
        return {
            "digest": digest,
            "wire": digest,
            "states": (digest,),
            "target_round": None,
            "state_count": 1,
        }
    v2 = isinstance(digest, SigmaDigestV2)
    parameters = digest.context if v2 else digest.header.parameters
    return {
        "digest": digest,
        "wire": digest.to_bytes(),
        "states": digest.states if v2 else digest.window.states,
        "target_round": parameters.target_round,
        "state_count": parameters.state_count,
    }


def evaluate_message(
    suite: str,
    data: bytes,
    config: dict[str, Any],
    factors: dict[str, Any],
    *,
    trace: bool = False,
    backend: str = "serial",
) -> dict[str, Any]:
    if suite in config["suites"]["standard"]:
        engine = _standard(suite)
        engine.update(data)
        return _view(_standard_digest(engine, suite))
    context = _context(suite, config, factors)
    if suite.endswith("-v2-2"):
        selected = (
            MultiprocessingTreeBackend(int(backend.split("-")[1])) if backend != "serial" else None
        )
        result = _view(hash_bytes(data, context, selected))
        if trace:
            result["trace"] = trace_bytes(
                data,
                context,
                TraceConfig(
                    TracePolicy.FULL, max_entries=context.target_round + context.state_count
                ),
            )
        return result
    evaluation = evaluate_v3(context, BytesSource(data), backend=_backend(backend))
    result = _view(digest_from_evaluation_v3(evaluation))
    if trace:
        result["trace"] = evaluation
    return result


def _memory_operation(
    suite: str,
    data: bytes,
    config: dict[str, Any],
    factors: dict[str, Any],
    backend: str = "serial",
) -> Callable[[], Any]:
    """Prepare adapters before timing; serialize published outputs after timing."""
    context: Any = (
        None if suite in config["suites"]["standard"] else _context(suite, config, factors)
    )
    selected: Any = (
        MultiprocessingTreeBackend(int(backend.split("-")[1]))
        if suite.endswith("-v2-2") and backend != "serial"
        else _backend(backend)
    )

    def operation() -> Any:
        if suite in config["suites"]["standard"]:
            engine = _standard(suite)
            engine.update(data)
            return _standard_digest(engine, suite)
        if suite.endswith("-v2-2"):
            return hash_bytes(data, context, selected)
        return digest_from_evaluation_v3(evaluate_v3(context, BytesSource(data), backend=selected))

    return operation


def _distance(left: bytes, right: bytes, *, keep_difference: bool = False) -> dict[str, Any]:
    if len(left) != len(right):
        raise ValueError("distance requires equal native widths")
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


def _diffusion(case: dict[str, Any], config: dict[str, Any], data: bytes) -> dict[str, Any]:
    factors = case["factors"]
    bit = int.from_bytes(
        hashlib.sha256((case["message_id"] + "/flip").encode()).digest(), "big"
    ) % (len(data) * 8)
    changed = bytearray(data)
    changed[bit // 8] ^= 1 << (7 - bit % 8)
    left = evaluate_message(factors["suite"], data, config, factors, trace=True)
    right = evaluate_message(factors["suite"], bytes(changed), config, factors, trace=True)
    projection = _distance(left["states"][0][:32], right["states"][0][:32], keep_difference=True)
    native = [_distance(a, b) for a, b in zip(left["states"], right["states"], strict=False)]
    # Native position metrics are explicitly positional when derived t/k differ.
    result = {
        "projection_bits": 256,
        "projection_changed_bits": projection["changed_bits"],
        "normalized_hamming": projection["normalized"],
        "projection_difference_hex": projection["difference_hex"],
        "source_bit": bit,
        "target_round_left": left["target_round"],
        "target_round_right": right["target_round"],
        "state_count_left": left["state_count"],
        "state_count_right": right["state_count"],
        "output_bytes_left": sum(map(len, left["states"])),
        "output_bytes_right": sum(map(len, right["states"])),
        "native_by_position": native,
        "native_position_same_index": left["target_round"] == right["target_round"]
        and left["state_count"] == right["state_count"],
        "matched_trace": [],
        "anchor_changed": None,
        "branch_distances": [],
    }
    if "trace" in left:
        first, second = left["trace"], right["trace"]
        result["matched_trace"] = [
            {"index": i, **_distance(a, b)}
            for i, (a, b) in enumerate(zip(first.states, second.states, strict=False))
        ]
        result["first_trace_divergence"] = next(
            (
                i
                for i, (a, b) in enumerate(zip(first.states, second.states, strict=False))
                if a != b
            ),
            None,
        )
        result["matched_trace_coverage"] = {
            "left": len(first.states),
            "right": len(second.states),
            "matched": min(len(first.states), len(second.states)),
        }
        if hasattr(first, "prepared"):
            result["anchor_changed"] = (
                first.prepared.binding.anchor.to_bytes()
                != second.prepared.binding.anchor.to_bytes()
            )
        else:
            context = _context(factors["suite"], config, factors)
            anchors = []
            for message in (data, bytes(changed)):
                engine = _anchor_engine(context)
                engine.update(message)
                anchors.append(engine.finalize().to_bytes())
            result["anchor_changed"] = anchors[0] != anchors[1]
        if hasattr(first, "branch_outputs"):
            result["branch_distances"] = [
                [_distance(a, b) for a, b in zip(row_a, row_b, strict=False)]
                for row_a, row_b in zip(first.branch_outputs, second.branch_outputs, strict=False)
            ]
    return result


def _file_digest(
    suite: str, path: Path, config: dict[str, Any], factors: dict[str, Any], backend: str = "serial"
) -> Any:
    if suite in config["suites"]["standard"]:
        engine = _standard(suite)
        with path.open("rb") as handle:
            while block := handle.read(config["limits"]["stream_read_bytes"]):
                engine.update(block)
        return _standard_digest(engine, suite)
    context = _context(suite, config, factors)
    if suite.endswith("-v2-2"):
        selected = (
            MultiprocessingTreeBackend(int(backend.split("-")[1])) if backend != "serial" else None
        )
        return hash_file(path, context, selected)
    return digest_file_v3(context, path, backend=_backend(backend))


def _stream(
    suite: str, chunks: Any, config: dict[str, Any], factors: dict[str, Any]
) -> tuple[Any, dict[str, Any]]:
    context = _context(suite, config, factors)
    if suite == "simultaneous-v2-2":
        return hash_chunks(chunks, context), {
            "update_time_ns": None,
            "finalize_time_ns": None,
            "eof_time_ns": None,
            "phase_reason": "hash_chunks exposes total only; no native incremental checkpoint",
            "spool_peak_bytes": 0,
        }
    stream = (
        IncrementalSigmaV2(context)
        if suite.endswith("-v2-2")
        else IncrementalSigmaV3(
            context,
            max_memory_bytes=config["limits"]["max_memory_bytes"],
            max_spool_bytes=config["limits"]["max_spool_bytes"],
        )
    )
    update_ns = 0
    offset = 0
    try:
        for block in chunks:
            started = time.perf_counter_ns()
            stream.update(block)
            update_ns += time.perf_counter_ns() - started
            offset += len(block)
        rolled = isinstance(stream, IncrementalSigmaV3) and stream.rolled_to_disk
        started = time.perf_counter_ns()
        digest = stream.finalize()
        final_ns = time.perf_counter_ns() - started
        return digest, {
            "update_time_ns": update_ns,
            "finalize_time_ns": final_ns,
            "eof_time_ns": None,
            "eof_reason": "API exposes no separate EOF operation",
            "spool_peak_bytes": offset if rolled else 0,
            "spool_method": "monotonic logical spool length; input file excluded",
        }
    finally:
        if isinstance(stream, IncrementalSigmaV3):
            stream.close()


def _verify(data: bytes, digest: Any) -> bool:
    return (
        verify_full(data, digest)
        if isinstance(digest, SigmaDigestV2)
        else verify_full_v3(BytesSource(data), digest)
    )


def _checkpoint_probe(
    suite: str, data: bytes, config: dict[str, Any], factors: dict[str, Any]
) -> dict[str, Any]:
    if suite == "simultaneous-v2-2":
        return {
            "checkpoint_time_ns": None,
            "checkpoint_reason": "not-applicable: TreeWide has no incremental checkpoint API",
        }
    context = _context(suite, config, factors)
    stream: Any = (
        IncrementalSigmaV2(context)
        if suite.endswith("-v2-2")
        else IncrementalSigmaV3(
            context,
            max_memory_bytes=config["limits"]["max_memory_bytes"],
            max_spool_bytes=config["limits"]["max_spool_bytes"],
        )
    )
    offset = len(data) // 2
    try:
        stream.update(data[:offset])
        started = time.perf_counter_ns()
        checkpoint = stream.checkpoint()
        elapsed = time.perf_counter_ns() - started
        expected = evaluate_message(suite, data[:offset], config, factors)["wire"]
        if (
            not checkpoint.provisional
            or checkpoint.offset != offset
            or checkpoint.digest.to_bytes() != expected
        ):
            raise AssertionError("provisional checkpoint diverged from its exact prefix")
        stream.update(data[offset:])
        final = stream.finalize()
        if final.to_bytes() != evaluate_message(suite, data, config, factors)["wire"]:
            raise AssertionError("checkpoint changed final digest")
        return {
            "checkpoint_time_ns": elapsed,
            "checkpoint_offset": offset,
            "checkpoint_provisional": True,
            "checkpoint_measurement_scope": "separate pass outside stream total; checkpoint is a prefix digest, not final-message evidence",
        }
    finally:
        if isinstance(stream, IncrementalSigmaV3):
            stream.close()


def _corruption(case: dict[str, Any], config: dict[str, Any], data: bytes) -> dict[str, Any]:
    factors = case["factors"]
    value = evaluate_message(factors["suite"], data, config, factors)
    digest, wire = value["digest"], value["wire"]
    corruption = factors["corruption"]
    if corruption == "wire":
        malformed = wire[:-1] if case["replicate_id"] % 2 == 0 else wire + b"\x00"
        parser = (
            SigmaDigestV2.from_bytes
            if isinstance(digest, SigmaDigestV2)
            else SigmaDigestV3.from_bytes
        )
        try:
            parser(malformed)
        except ValueError:
            return {
                "rejected": True,
                "corruption": "truncation" if case["replicate_id"] % 2 == 0 else "trailing-bytes",
            }
        raise AssertionError("malformed envelope accepted")
    if corruption == "message":
        data = bytes((data[0] ^ 1,)) + data[1:]
    elif corruption == "domain":
        try:
            digest = replace(
                digest,
                context=replace(
                    digest.context,
                    application_context=digest.context.application_context + b"/altered",
                ),
            )
        except ValueError as exc:
            return {
                "rejected": True,
                "corruption": corruption,
                "rejection_stage": "envelope-construction",
                "rejection_reason": str(exc),
            }
    elif corruption == "state":
        states = list(value["states"])
        states[0] = bytes((states[0][0] ^ 1,)) + states[0][1:]
        digest = (
            replace(digest, states=tuple(states))
            if isinstance(digest, SigmaDigestV2)
            else replace(digest, window=replace(digest.window, states=tuple(states)))
        )
    else:
        raise ValueError("unsupported corruption class")
    accepted = _verify(data, digest)
    if accepted:
        raise AssertionError(f"full verification accepted {corruption} corruption")
    syntax_only = (
        None if isinstance(digest, SigmaDigestV2) else bool(verify_structure_v3(digest.to_bytes()))
    )
    return {
        "rejected": True,
        "corruption": corruption,
        "structure_only_accepts_syntax": syntax_only,
    }


def _conformance(
    case: dict[str, Any], config: dict[str, Any], data: bytes, scratch: Path
) -> dict[str, Any]:
    suite, factors = case["factors"]["suite"], case["factors"]
    value = evaluate_message(suite, data, config, factors)
    expected = value["wire"]
    path = scratch / "input.bin"
    path.write_bytes(data)
    checks: dict[str, Any] = {
        "memory_file": _view(_file_digest(suite, path, config, factors))["wire"] == expected,
        "full_verify": _verify(data, value["digest"]),
    }
    parser = SigmaDigestV2.from_bytes if suite.endswith("-v2-2") else SigmaDigestV3.from_bytes
    checks["canonical_parse"] = parser(expected).to_bytes() == expected
    checkpoint = _checkpoint_probe(suite, data, config, factors)
    checks["checkpoint"] = (
        True if checkpoint["checkpoint_time_ns"] is not None else checkpoint["checkpoint_reason"]
    )
    if not suite.endswith("-v2-2"):
        checks["structure_parse"] = bool(verify_structure_v3(expected))
    context = _context(suite, config, factors)
    chunks = config["conformance"]["stream_chunks"]
    for chunk in chunks:
        if chunk == 1 and len(data) > config["conformance"]["one_byte_chunk_max_input"]:
            checks[f"chunk-{chunk}"] = "not-applicable: predeclared large-input rule"
            continue
        parts = (data[index : index + chunk] for index in range(0, len(data), chunk))
        digest, _details = _stream(suite, parts, config, factors)
        checks[f"chunk-{chunk}"] = _view(digest)["wire"] == expected

    class IrregularReader:
        def __init__(self) -> None:
            self.offset = 0

        def read(self, size: int) -> bytes:
            take = min(size, 37 + self.offset % 127)
            block = data[self.offset : self.offset + take]
            self.offset += len(block)
            return block

    irregular: Any
    if suite.endswith("-v2-2"):
        irregular = hash_reader(cast(BinaryIO, IrregularReader()), context)
        if config["conformance"]["independent_consumer"]:
            independent = _independent_result(data, context)
            checks["independent"] = (
                independent is not None and bytes.fromhex(independent[1]) == expected
            )
    else:
        from reference.independent_v3 import evaluate_suite
        from sigma.io_v3 import evaluate_reader_v3

        irregular = digest_from_evaluation_v3(
            evaluate_reader_v3(context, cast(BinaryIO, IrregularReader()))
        )
        if config["conformance"]["independent_consumer"]:
            independent_v3 = evaluate_suite(
                data,
                suite_id=int(context.suite_id),
                salt=context.salt,
                challenge=context.challenge,
                application_context=context.application_context,
            )
            checks["independent"] = independent_v3["digest"] == expected
        if case["replicate_id"] == config["conformance"]["resource_probe_replicate"]:
            token = CancellationTokenV3()
            token.cancel()
            try:
                evaluate_v3(context, BytesSource(data), cancellation=token)
            except EvaluationCancelledV3:
                checks["cancellation"] = True
            else:
                checks["cancellation"] = False
            with IncrementalSigmaV3(context, max_memory_bytes=1, max_spool_bytes=1) as stream:
                try:
                    stream.update(b"xx")
                except SourceLimitError:
                    checks["spool_limit"] = True
                else:
                    checks["spool_limit"] = False
            evaluation = evaluate_v3(context, BytesSource(data))
            explicit = ExplicitAuditEvidenceV3(value["digest"], evaluation.prepared.binding)
            checks["explicit_audit"] = verify_explicit_full_v3(BytesSource(data), explicit)
    checks["irregular_io"] = _view(irregular)["wire"] == expected
    if case["replicate_id"] == config["conformance"]["resource_probe_replicate"]:

        class BrokenReader:
            def read(self, size: int = -1) -> bytes:
                raise OSError("synthetic conformance I/O failure")

        try:
            if suite.endswith("-v2-2"):
                hash_reader(cast(BinaryIO, BrokenReader()), context)
            else:
                from sigma.io_v3 import evaluate_reader_v3

                evaluate_reader_v3(context, cast(BinaryIO, BrokenReader()))
        except OSError:
            checks["io_error_propagates"] = True
        else:
            checks["io_error_propagates"] = False
    if case["replicate_id"] == config["conformance"]["backend_replicate"]:
        backends = (
            ["process-2", "process-4"]
            if suite == "simultaneous-v2-2"
            else (["thread-2", "thread-4", "process-2", "process-4"] if "DEEP" in suite else [])
        )
        available = (
            len(os.sched_getaffinity(0))
            if hasattr(os, "sched_getaffinity")
            else os.cpu_count() or 1
        )
        for backend in backends:
            checks[backend] = (
                "not-applicable: insufficient available cores"
                if int(backend.split("-")[1]) > min(available, config["limits"]["workers_max"])
                else evaluate_message(suite, data, config, factors, backend=backend)["wire"]
                == expected
            )
    if any(value is False for value in checks.values()):
        raise AssertionError(f"conformance divergence: {checks}")
    return {
        "checks": checks,
        "output_sha256": hashlib.sha256(expected).hexdigest(),
        "input_bytes": len(data),
        "output_bytes": sum(map(len, value["states"])),
        **checkpoint,
    }


def _selection_path(config: dict[str, Any], suite: str, size: int, workspace: Path) -> Path:
    return workspace / "selection" / f"{config_digest(config)}-{suite}-{size}.json"


def _selection_identity(config: dict[str, Any], suite: str, size: int) -> dict[str, Any]:
    return {
        "schema": "sigma-final-b8-selection-v1",
        "namespace": config["namespace"],
        "config_sha256": config_digest(config),
        "runner_sha256": sha256_file(Path(__file__)),
        "suite": suite,
        "bytes": size,
    }


def _selection_digest(value: dict[str, Any]) -> str:
    logical = {
        name: item
        for name, item in value.items()
        if name not in {"selection_time_ns", "selection_sha256"}
    }
    return hashlib.sha256(canonical_json(logical)).hexdigest()


def _validate_b8_selection(
    value: Any, config: dict[str, Any], suite: str, size: int
) -> dict[str, Any]:
    identity = _selection_identity(config, suite, size)
    if not isinstance(value, dict) or any(
        type(value.get(name)) is not type(expected) or value.get(name) != expected
        for name, expected in identity.items()
    ):
        raise ValueError("B8 selection identity/source mismatch")
    if set(value) != set(identity) | {
        "candidates",
        "selection_time_ns",
        "selected",
        "selection_sha256",
    }:
        raise ValueError("B8 selection schema fields differ")
    design = next(item for item in config["performance"] if item["id"] == "B8")
    cap = min(design["v3"]["selection_cap_per_suite_size"], config["limits"]["selection_cap"])
    candidates = value.get("candidates")
    if (
        type(candidates) is not int
        or not 0 <= candidates <= cap
        or type(value.get("selection_time_ns")) is not int
        or value["selection_time_ns"] < 0
    ):
        raise ValueError("B8 selection candidate count/timing invalid")
    strata = {f"{lo}-{hi}/{k}" for lo, hi in design["v3"]["t_bins"] for k in design["v3"]["k"]}
    selected = value.get("selected")
    if not isinstance(selected, dict) or set(selected) != strata:
        raise ValueError("B8 selection strata are incomplete or unexpected")
    observed: set[int] = set()
    for indices in selected.values():
        if (
            not isinstance(indices, list)
            or len(indices) > design["repetitions_per_cell"]
            or any(type(index) is not int or not 0 <= index < candidates for index in indices)
        ):
            raise ValueError("B8 selection indices/count invalid")
        if indices != sorted(set(indices)) or observed.intersection(indices):
            raise ValueError("B8 selection indices must be distinct globally and ordered")
        observed.update(indices)
    completed = all(len(indices) == design["repetitions_per_cell"] for indices in selected.values())
    if (completed and candidates != max(observed, default=-1) + 1) or (
        not completed and candidates != cap
    ):
        raise ValueError("B8 selection stopping point differs from frozen rule")
    if value.get("selection_sha256") != _selection_digest(value):
        raise ValueError("B8 logical selection digest mismatch")
    return value


def _load_b8_selection(
    config: dict[str, Any], suite: str, size: int, workspace: Path
) -> dict[str, Any]:
    path = _selection_path(config, suite, size, workspace)
    if (
        path.is_symlink()
        or not path.resolve().is_relative_to(workspace.resolve())
        or not path.is_file()
    ):
        raise ValueError("B8 selection cache missing or redirected")
    return _validate_b8_selection(json.loads(path.read_text()), config, suite, size)


def select_b8_inputs(
    config: dict[str, Any], suite: str, size: int, workspace: Path
) -> dict[str, Any]:
    path = _selection_path(config, suite, size, workspace)
    if path.exists() or path.is_symlink():
        return _load_b8_selection(config, suite, size, workspace)
    design = next(item for item in config["performance"] if item["id"] == "B8")
    selected: dict[str, list[int]] = {
        f"{lo}-{hi}/{k}": [] for lo, hi in design["v3"]["t_bins"] for k in design["v3"]["k"]
    }
    started = time.perf_counter_ns()
    candidates = 0
    context = _context(suite, config, {})
    for candidate in range(
        min(design["v3"]["selection_cap_per_suite_size"], config["limits"]["selection_cap"])
    ):
        message_id = f"{config['namespace']}/B8-selection/{size}/{candidate}"
        message = b"".join(message_chunks(config, message_id, size))
        binding = prepare_binding_v3(context, BytesSource(message))
        parameters = derive_trajectory_parameters(context, binding)
        candidates += 1
        for lo, hi in design["v3"]["t_bins"]:
            key = f"{lo}-{hi}/{parameters.state_count}"
            if (
                lo <= parameters.target_round <= hi
                and key in selected
                and len(selected[key]) < design["repetitions_per_cell"]
            ):
                selected[key].append(candidate)
        if all(len(values) == design["repetitions_per_cell"] for values in selected.values()):
            break
    value = {
        **_selection_identity(config, suite, size),
        "candidates": candidates,
        "selection_time_ns": time.perf_counter_ns() - started,
        "selected": selected,
    }
    value["selection_sha256"] = _selection_digest(value)
    _validate_b8_selection(value, config, suite, size)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(canonical_json(value) + b"\n")
    temporary.replace(path)
    return value


def _control(data: bytes, kind: str, iterations: int) -> bytes:
    state = b""
    for index in range(iterations):
        if kind == "concat-four":
            state = b"".join(
                (
                    hashlib.sha512(data).digest(),
                    hashlib.sha3_512(data).digest(),
                    hashlib.blake2b(data).digest(),
                    hashlib.shake_256(data).digest(64),
                )
            )
        else:
            frame = (
                b"SIGMA-FINAL-CONTROL-v1\x00"
                + index.to_bytes(8, "big")
                + len(data).to_bytes(8, "big")
                + data
                + state
            )
            state = hashlib.sha512(frame).digest()
    return state


def _primitive_counts(
    suite: str,
    data: bytes,
    config: dict[str, Any],
    factors: dict[str, Any],
    *,
    operation: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Count actual registry operations in a separate serial, untimed evaluation."""
    if (
        not suite.endswith("-v2-2")
        and suite not in config["suites"]["standard"]
        and factors.get("backend", "serial").startswith("process-")
    ):
        return {
            "primitive_count_reason": "not-applicable: v3 process backend has no cross-process primitive capture hook; parent-only counts withheld",
            "instrumentation_outside_timing": True,
        }
    byte_counts: Counter[str] = Counter()
    call_counts: Counter[str] = Counter()
    output_counts: Counter[str] = Counter()
    if operation is None:

        def operation() -> Any:
            return evaluate_message(suite, data, config, factors)

    if suite.endswith("-v2-2"):
        with capture_oracle_inputs() as captured:
            operation()
        for entry in captured:
            name = entry.algorithm.name
            byte_counts[name] += len(entry.data)
            call_counts[name] += 1
            output_counts[name] += 64
        method = "existing v2 oracle-input hook; actual framed inputs"
    elif suite in config["suites"]["standard"]:
        operation()
        call_counts[suite] = 1
        byte_counts[suite] = len(data)
        output_counts[suite] = 32 if suite == "SHA256" else 64
        method = "one standard primitive invocation"
    else:
        from sigma.crypto import primitives

        names = {
            "sha512": "SHA512",
            "sha3_512": "SHA3_512",
            "blake2b": "BLAKE2B_512",
            "shake_256": "SHAKE256_512",
        }

        class CountedHash:
            def __init__(self, engine: Any, name: str, initial_bytes: int) -> None:
                self.engine, self.name, self.input_bytes = engine, name, initial_bytes

            def update(self, block: bytes) -> None:
                self.input_bytes += len(block)
                self.engine.update(block)

            def digest(self, *args: Any) -> bytes:
                output = self.engine.digest(*args)
                call_counts[self.name] += 1
                byte_counts[self.name] += self.input_bytes
                output_counts[self.name] += len(output)
                return output

        class Registry:
            def __getattr__(self, name: str) -> Any:
                constructor = getattr(hashlib, name)

                def counted(data: bytes = b"", **kwargs: Any) -> CountedHash:
                    return CountedHash(constructor(data, **kwargs), names[name], len(data))

                return counted

        with patch.object(primitives, "hashlib", Registry()):
            operation()
        method = (
            "v3 primitive registry wrapper; every actual digest including SHAKE cache expansions"
        )
    return {
        "primitive_calls": dict(call_counts),
        "primitive_bytes": dict(byte_counts),
        "primitive_output_bytes": dict(output_counts),
        "primitive_count_method": method,
        "instrumentation_outside_timing": True,
    }


def _cost_control(case: dict[str, Any], config: dict[str, Any], data: bytes) -> dict[str, Any]:
    factors = case["factors"]
    accounting = _primitive_counts(factors["suite"], data, config, factors)
    calls = sum(accounting["primitive_calls"].values())
    per_iteration = 4 if factors["control"] == "concat-four" else 1
    if factors["condition"] == "primitive-calls":
        iterations = max(1, math.ceil(calls / per_iteration))
    else:
        key = f"{factors['suite']}/{factors['bytes']}/{factors['control']}"
        iterations = config["cost_controls"]["wall_iterations"].get(key)
        if type(iterations) is not int or iterations < 1:
            raise ValueError("wall-budget control requires frozen non-confirmatory calibration")
    function = _memory_operation(factors["suite"], data, config, factors)
    cpu = time.process_time_ns()
    wall = time.perf_counter_ns()
    reference = function()
    sigma_wall = time.perf_counter_ns() - wall
    sigma_cpu = time.process_time_ns() - cpu
    cpu = time.process_time_ns()
    wall = time.perf_counter_ns()
    output = _control(data, factors["control"], iterations)
    control_wall = time.perf_counter_ns() - wall
    return {
        "wall_time_ns": sigma_wall,
        "cpu_time_ns": sigma_cpu,
        "control_wall_time_ns": control_wall,
        "control_cpu_time_ns": time.process_time_ns() - cpu,
        "input_bytes": len(data),
        "output_bytes": sum(map(len, _view(reference)["states"])),
        "control_output_bytes": len(output),
        **accounting,
        "control_iterations": iterations,
        "control_primitive_calls": iterations * per_iteration,
        "call_difference": iterations * per_iteration - calls,
        "control_primitive_bytes": (
            iterations * 4 * len(data)
            if per_iteration == 4
            else iterations * (len(b"SIGMA-FINAL-CONTROL-v1\x00") + 16 + len(data))
            + max(0, iterations - 1) * 64
        ),
        "instrumentation_outside_timing": True,
    }


class NotApplicable(RuntimeError):
    """A predeclared capability or selection stratum is unavailable."""


def _benchmark(
    case: dict[str, Any], config: dict[str, Any], scratch: Path, data: bytes | None
) -> dict[str, Any]:
    phase, factors = case["phase"], case["factors"]
    suite, size = factors["suite"], factors["bytes"]
    backend = factors.get("backend", "serial")
    available = (
        len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    )
    if backend != "serial" and int(backend.split("-")[1]) > min(
        available, config["limits"]["workers_max"]
    ):
        raise NotApplicable(
            "requested backend workers exceed available cores/frozen worker ceiling"
        )
    path = scratch / "input.bin"
    preparation_started = time.perf_counter_ns()
    if phase in {"B2", "B7"} or (phase == "B6" and suite.endswith("-v2-2")):
        with path.open("wb") as handle:
            for block in message_chunks(config, case["message_id"], size):
                handle.write(block)
    details: dict[str, Any] = {
        "input_file_preparation_time_ns": time.perf_counter_ns() - preparation_started
        if path.exists()
        else None
    }
    digest: Any = None
    if phase == "B2":

        def function() -> Any:
            return _file_digest(suite, path, config, factors)

        details["cache_state"] = "hot after untimed warmup; no cold-cache claim"
        details["file_snapshot"] = (
            not suite.endswith("-v2-2") and suite not in config["suites"]["standard"]
        )
    elif phase == "B3":
        if data is None:
            raise ValueError("stream benchmark has no input")
        chunk_size = factors["chunk_bytes"]
        chunks = [data[index : index + chunk_size] for index in range(0, len(data), chunk_size)]

        def function() -> Any:
            return _stream(suite, iter(chunks), config, factors)
    elif phase in {"B4", "B5"}:
        if data is None:
            raise ValueError("verification benchmark has no input")
        digest = evaluate_message(suite, data, config, factors)["digest"]
        wire = digest.to_bytes()

        def function() -> Any:
            return _verify(data, digest) if phase == "B4" else verify_structure_v3(wire)

        details["verification_guarantee"] = (
            "complete-message recomputation"
            if phase == "B4"
            else "canonical syntax only; no authenticity claim"
        )
        details["adjacent_verification"] = (
            "not-applicable: separate historical EXP09 evidence, no equivalent v3 public adjacent API"
        )
    elif phase == "B7":

        def memory_call() -> Any:
            with path.open("rb") as handle:
                return _stream(
                    suite,
                    iter(lambda: handle.read(config["limits"]["stream_read_bytes"]), b""),
                    config,
                    factors,
                )

        function = memory_call
    elif phase == "B6" and suite.endswith("-v2-2"):
        expected = _view(_file_digest(suite, path, config, factors))["wire"]

        def function() -> Any:
            return _file_digest(suite, path, config, factors, backend)

        details["pool_lifecycle"] = (
            "new executor per evaluation; persistent hot pool not-applicable"
        )
    else:
        if data is None:
            raise ValueError("memory benchmark has no input")
        expected = evaluate_message(suite, data, config, factors)["wire"] if phase == "B6" else None
        function = _memory_operation(suite, data, config, factors, backend)

        if phase == "B6":
            details["pool_lifecycle"] = "new executor per round; persistent hot pool not-applicable"
    for _ in range(factors.get("warmups", 0)):
        function()
    if phase == "B7":
        import tracemalloc

        tracemalloc.start()
    child_cpu = _child_cpu_ns()
    cpu = time.process_time_ns()
    wall = time.perf_counter_ns()
    output = function()
    wall_ns = time.perf_counter_ns() - wall
    worker_cpu_ns = time.process_time_ns() - cpu
    child_cpu_ns = _child_cpu_ns() - child_cpu
    if phase in {"B3", "B7"}:
        output, stream_details = output
        details.update(stream_details)
    if phase == "B7":
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        details["python_peak_bytes"] = peak
        details["python_memory_method"] = "tracemalloc in isolated B7 process only"
        details["timing_interpretation"] = (
            "descriptive instrumented B7; not comparable with uninstrumented B1 timing"
        )
    if phase in {"B4", "B5"}:
        if not output:
            raise AssertionError("verification benchmark rejected its valid input")
        view = _view(digest)
    else:
        view = _view(output)
    if phase == "B6" and view["wire"] != expected:
        raise AssertionError("parallel backend changed the canonical digest")
    if phase == "B4" and not suite.endswith("-v2-2"):
        assert data is not None
        evaluation = evaluate_v3(_context(suite, config, factors), BytesSource(data))
        evidence = ExplicitAuditEvidenceV3(digest, evaluation.prepared.binding)
        started = time.perf_counter_ns()
        accepted = verify_explicit_full_v3(BytesSource(data), evidence)
        details["explicit_audit_time_ns"] = time.perf_counter_ns() - started
        if not accepted:
            raise AssertionError("explicit audit rejected its valid binding")
    if phase == "B3":
        assert data is not None
        details.update(_checkpoint_probe(suite, data, config, factors))
    details.update(
        wall_time_ns=wall_ns,
        cpu_time_ns=worker_cpu_ns + child_cpu_ns,
        worker_cpu_time_ns=worker_cpu_ns,
        child_cpu_time_ns=child_cpu_ns,
        cpu_time_scope="worker including threads plus reaped child processes; RUSAGE_CHILDREN delta (pools close before return)",
        input_bytes=size,
        output_bytes=sum(map(len, view["states"])),
        envelope_bytes=len(view["wire"]),
        output_sha256=hashlib.sha256(view["wire"]).hexdigest(),
        target_round=view["target_round"],
        state_count=view["state_count"],
        warmups=factors.get("warmups", 0),
        throughput_bytes_s=size * 1_000_000_000 / wall_ns if size else None,
    )
    if data is not None and size <= config["capability_rules"]["instrumentation_max_input_bytes"]:
        details.update(_primitive_counts(suite, data, config, factors, operation=function))
        details["primitive_count_operation"] = factors.get("operation", phase)
    else:
        details["primitive_count_reason"] = (
            "not-applicable: predeclared instrumentation input bound or file/stream-only case"
        )
    return details


def execute_case(
    case: dict[str, Any], config: dict[str, Any], workspace: Path, scratch: Path
) -> dict[str, Any]:
    """Execute one already planned case; caller isolates and bounds this process."""
    factors = case["factors"]
    actual_id = case["message_id"]
    selection: dict[str, Any] = {}
    if case["phase"] == "B8" and "t_bin" in factors:
        chosen = select_b8_inputs(config, factors["suite"], factors["bytes"], workspace)
        lo, hi = factors["t_bin"]
        indices = chosen["selected"][f"{lo}-{hi}/{factors['state_count']}"]
        selection = {
            "selection_id": f"{factors['suite']}/{factors['bytes']}/{config_digest(config)}",
            "selection_candidates": chosen["candidates"],
            "selection_time_ns": chosen["selection_time_ns"],
            "selection_available": len(indices),
            "selection_population_estimate": False,
            "selection_sha256": chosen["selection_sha256"],
        }
        if case["replicate_id"] >= len(indices):
            return {
                "status": "not-applicable",
                "message_id": actual_id,
                "reason": "B8 stratum lacks requested distinct input at frozen selection cap",
                "raw_metrics": selection,
            }
        candidate = indices[case["replicate_id"]]
        actual_id = f"{config['namespace']}/B8-selection/{factors['bytes']}/{candidate}"
        selection["selection_candidate"] = candidate
    actual = {**case, "message_id": actual_id}
    preparation_started = time.perf_counter_ns()
    data: Any = (
        None
        if case["phase"] in {"B2", "B7"}
        or (case["phase"] == "B6" and factors["suite"].endswith("-v2-2"))
        else message_bytes(config, actual)
    )
    preparation_ns = time.perf_counter_ns() - preparation_started
    if case["phase"] == "C1":
        metrics = _conformance(actual, config, data, scratch)
    elif case["phase"] == "C2":
        metrics = _corruption(actual, config, data)
    elif case["phase"] == "D1":
        metrics = _diffusion(actual, config, data)
    elif case["phase"] == "PILOT":
        reference_times = []
        control_times = []
        function = _memory_operation(factors["suite"], data, config, factors)
        for _ in range(config["cost_controls"]["timing_repetitions"]):
            started = time.perf_counter_ns()
            function()
            reference_times.append(time.perf_counter_ns() - started)
            started = time.perf_counter_ns()
            _control(data, factors["control"], 1)
            control_times.append(time.perf_counter_ns() - started)
        reference_ns, control_ns = (
            statistics.median(reference_times),
            statistics.median(control_times),
        )
        metrics = {
            "calibration_key": f"{factors['suite']}/{factors['bytes']}/{factors['control']}",
            "reference_wall_ns": reference_ns,
            "control_iteration_wall_ns": control_ns,
            "suggested_iterations": max(1, round(reference_ns / max(1, control_ns))),
        }
    elif case["phase"] == "CONTROL":
        metrics = _cost_control(actual, config, data)
    else:
        metrics = _benchmark(actual, config, scratch, data)
    metrics.update(selection)
    metrics["input_memory_preparation_time_ns"] = preparation_ns if data is not None else None
    if data is not None:
        metrics["input_sha256"] = hashlib.sha256(data).hexdigest()
    if (
        case["phase"] == "B8"
        and "t_bin" in factors
        and (
            not factors["t_bin"][0] <= metrics["target_round"] <= factors["t_bin"][1]
            or metrics["state_count"] != factors["state_count"]
        )
    ):
        raise AssertionError("B8 selected input escaped its requested stratum")
    return {"status": "success", "message_id": actual_id, "raw_metrics": metrics}


def _worker(payload: dict[str, Any]) -> dict[str, Any]:
    config = payload["config"]
    limit = config["limits"]["rss_bytes"]
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    started = time.perf_counter_ns()
    host_before = host_measurement_state()
    result: dict[str, Any]
    try:
        result = execute_case(
            payload["case"], config, Path(payload["workspace"]), Path(payload["scratch"])
        )
    except NotApplicable as exc:
        result = {
            "status": "not-applicable",
            "reason": str(exc) or type(exc).__name__,
            "raw_metrics": {},
        }
    except (KeyboardInterrupt, EvaluationCancelledV3) as exc:
        result = {
            "status": "cancelled",
            "reason": str(exc) or type(exc).__name__,
            "raw_metrics": {},
        }
    except Exception as exc:
        result = {
            "status": "error",
            "reason": str(exc) or type(exc).__name__,
            "error_class": type(exc).__name__,
            "traceback": traceback.format_exc(),
            "raw_metrics": {},
        }
    result["case_wall_time_ns"] = time.perf_counter_ns() - started
    result["host_before"] = host_before
    result["host_after"] = host_measurement_state()
    result["raw_metrics"]["rss_peak_bytes"] = _rss_bytes()
    result["raw_metrics"]["rss_method"] = (
        "resource.ru_maxrss in fresh worker, bytes (preparation included)"
    )
    return result


def _sample_tree(pid: int) -> int | None:
    pids = [pid]
    values = []
    for current in pids:
        value = _proc_rss_bytes(current)
        if value is not None:
            values.append(value)
        with suppress(OSError, ValueError):
            pids.extend(
                int(child)
                for child in Path(f"/proc/{current}/task/{current}/children").read_text().split()
            )
    return sum(values) if values else None


def _run_isolated(case: dict[str, Any], config: dict[str, Any], workspace: Path) -> dict[str, Any]:
    token = hashlib.sha256(case["run_key"].encode()).hexdigest()
    scratch = workspace / "scratch" / token
    scratch.mkdir(parents=True, exist_ok=True)
    log_path = workspace / "logs" / f"{token}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"case": case, "config": config, "workspace": str(workspace), "scratch": str(scratch)}
    command = [sys.executable]
    if not config["namespace"].endswith("-pilot-v1"):
        command.append("-I")
    command.extend(("-m", "experiments.final_suite", "worker"))
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        env={**os.environ, "TMPDIR": str(scratch), "PYTHONHASHSEED": "0"},
    )
    stop = threading.Event()
    peaks: list[int] = []

    def monitor() -> None:
        while not stop.wait(config["limits"]["rss_sampling_seconds"]):
            measured = _sample_tree(process.pid)
            if measured is not None:
                peaks.append(measured)
                if measured > config["limits"]["rss_bytes"]:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    break

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    started = time.perf_counter_ns()
    result: dict[str, Any]
    try:
        try:
            stdout, stderr = process.communicate(
                json.dumps(payload), timeout=config["limits"]["wall_seconds"]
            )
        except subprocess.TimeoutExpired:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
            result = {
                "status": "timeout",
                "reason": "frozen per-case wall limit",
                "raw_metrics": {},
            }
        except KeyboardInterrupt:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGTERM)
            stdout, stderr = process.communicate()
            result = {"status": "cancelled", "reason": "operator interruption", "raw_metrics": {}}
        else:
            if process.returncode:
                result = {
                    "status": "error",
                    "reason": f"worker exit {process.returncode}",
                    "raw_metrics": {},
                }
            else:
                try:
                    result = json.loads(stdout)
                    if not isinstance(result, dict) or result.get("status") not in STATUSES:
                        raise ValueError("worker returned invalid terminal result")
                except (ValueError, TypeError) as exc:
                    result = {"status": "error", "reason": str(exc), "raw_metrics": {}}
        log_path.write_text(json.dumps(command) + "\n" + stdout + "\n" + stderr, encoding="utf-8")
        result["case_wall_time_ns"] = time.perf_counter_ns() - started
        result["driver_log"] = str(log_path.relative_to(workspace))
        result["driver_log_sha256"] = sha256_file(log_path)
        result["raw_metrics"]["rss_aggregate_peak_bytes"] = max(peaks) if peaks else None
        result["raw_metrics"]["rss_aggregate_samples"] = len(peaks)
        result["raw_metrics"]["rss_aggregate_method"] = (
            "sampled worker and recursive descendants; bytes, not exact peak"
        )
        return result
    finally:
        stop.set()
        thread.join()
        if process.poll() is None:
            with suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        shutil.rmtree(scratch)


def prepare_manifest(config: dict[str, Any], artifact: Path | None, lock: Path) -> dict[str, Any]:
    """Prepare provenance for review; this function never authorizes acquisition."""
    source = subprocess.run(
        ["git", "rev-parse", "HEAD"], check=True, capture_output=True, text=True
    ).stdout.strip()
    return {
        "schema": "sigma-final-execution-manifest-v1",
        "namespace": config["namespace"],
        "acquisition_approved": False,
        "source_commit": source,
        "runner_sha256": sha256_file(Path(__file__)),
        "config_sha256": config_digest(config),
        "artifact_path": str(artifact.resolve()) if artifact else None,
        "artifact_sha256": sha256_file(artifact) if artifact else None,
        "dependency_lock_path": str(lock.resolve()),
        "dependency_lock_sha256": sha256_file(lock),
        "limits": config["limits"],
    }


def validate_manifest(
    config: dict[str, Any], manifest: dict[str, Any], *, pilot: bool = False
) -> None:
    validate_config(config)
    if (
        manifest.get("schema") != "sigma-final-execution-manifest-v1"
        or manifest.get("config_sha256") != config_digest(config)
        or manifest.get("namespace") != config["namespace"]
        or manifest.get("runner_sha256") != sha256_file(Path(__file__))
    ):
        raise ValueError("final-suite manifest/config/runner identity mismatch")
    if sha256_file(Path(manifest["dependency_lock_path"])) != manifest["dependency_lock_sha256"]:
        raise ValueError("dependency lock changed after freeze")
    if sys.version_info[:2] != (3, 13):
        raise ValueError("SIGMA-FINAL requires the frozen Python 3.13 environment")
    for line in Path(manifest["dependency_lock_path"]).read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            name, version = line.strip().split("==")
            if importlib.metadata.version(name) != version:
                raise ValueError(f"installed dependency differs from lock: {name}")
    if pilot:
        if not config["namespace"].endswith("-pilot-v1"):
            raise ValueError("pilot requires its independent namespace")
        return
    if (
        manifest.get("acquisition_approved") is not True
        or config["namespace"] != "sigma-final-20261212-v1"
    ):
        raise ValueError("prospective acquisition requires a reviewed frozen manifest")
    if config["cost_controls"]["calibration_status"] != "FROZEN_AFTER_NONCONFIRMATORY_PILOT":
        raise ValueError("wall/RSS limits and control calibration must be frozen after pilot")
    expected_calibration = {
        f"{suite}/{size}/{control}"
        for suite, size, control in itertools.product(
            config["suites"]["r12"] + config["suites"]["r125"],
            config["cost_controls"]["input_bytes"],
            ("concat-four", "iterated-sha512"),
        )
    }
    iterations = config["cost_controls"]["wall_iterations"]
    if set(iterations) != expected_calibration or any(
        type(value) is not int or value < 1 for value in iterations.values()
    ):
        raise ValueError("frozen control calibration is incomplete")
    wheel = Path(manifest["artifact_path"])
    if sha256_file(wheel) != manifest["artifact_sha256"]:
        raise ValueError("frozen wheel hash mismatch")
    distribution = importlib.metadata.distribution("sigma-framework")
    with zipfile.ZipFile(wheel) as archive:
        members = [
            name
            for name in archive.namelist()
            if not name.endswith("/")
            and name.split("/")[0] in {"sigma", "experiments", "reference"}
        ]
        if not members:
            raise ValueError("frozen wheel lacks campaign packages")
        for name in members:
            installed = Path(str(distribution.locate_file(name)))
            if not installed.is_file() or installed.read_bytes() != archive.read(name):
                raise ValueError(f"installed code differs from frozen wheel: {name}")
    if (
        Path(str(distribution.locate_file("experiments/final_suite.py"))).resolve()
        != Path(__file__).resolve()
    ):
        raise ValueError("runner is imported from checkout rather than frozen installed wheel")


def _bindings(manifest: dict[str, Any], environment_sha256: str) -> dict[str, Any]:
    return {
        "source_commit": manifest["source_commit"],
        "config_sha256": manifest["config_sha256"],
        "artifact_sha256": manifest.get("artifact_sha256"),
        "dependency_lock_sha256": manifest["dependency_lock_sha256"],
        "environment_sha256": environment_sha256,
        "manifest_sha256": hashlib.sha256(canonical_json(manifest)).hexdigest(),
    }


def _environment_binding(workspace: Path, config: dict[str, Any], manifest: dict[str, Any]) -> str:
    path = workspace / "environment.json"
    environment = json.loads(path.read_text())
    if (
        environment.get("config_sha256") != config_digest(config)
        or environment.get("execution_manifest_sha256")
        != hashlib.sha256(canonical_json(manifest)).hexdigest()
    ):
        raise ValueError("supplemental environment belongs to a different config/manifest")
    return sha256_file(path)


def _capture_acquisition_environment(
    workspace: Path, config: dict[str, Any], manifest: dict[str, Any], *, pilot: bool
) -> dict[str, Any]:
    details = environment_manifest(
        {**config, "artifact_path": manifest.get("artifact_path")},
        ["experiments.final_suite", "smoke" if pilot else "run"],
    )
    details["config_sha256"] = config_digest(config)
    details["execution_manifest_sha256"] = hashlib.sha256(canonical_json(manifest)).hexdigest()
    details["runner_import_path"] = str(Path(__file__).resolve())
    details["openssl"] = {
        "version": ssl.OPENSSL_VERSION,
        "method": "Python ssl.OPENSSL_VERSION; hashlib backend behavior remains runtime-dependent",
    }
    flags: list[str] | None = None
    model: str | None = None
    with suppress(OSError):
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            name, separator, value = line.partition(":")
            if separator and name.strip().lower() in {"flags", "features"} and flags is None:
                flags = sorted(set(value.split()))
            if separator and name.strip().lower() in {"model name", "hardware"} and model is None:
                model = value.strip()
    details["cpu_isa"] = {
        "architecture": platform.machine(),
        "flags": flags,
        "method": "platform.machine and first flags/features line in /proc/cpuinfo; null flags if unavailable; advertised ISA, not a proof of instructions used",
    }
    device = workspace.stat().st_dev
    sysfs = Path(f"/sys/dev/block/{os.major(device)}:{os.minor(device)}").resolve()
    storage = {
        "workspace": str(workspace.resolve()),
        "device": device,
        "statvfs_block_bytes": os.statvfs(workspace).f_frsize,
        "major_minor": f"{os.major(device)}:{os.minor(device)}",
        "sysfs_device": str(sysfs) if sysfs.exists() else None,
        "rotational": None,
    }
    for parent in (sysfs, *sysfs.parents):
        flag = parent / "queue/rotational"
        if flag.is_file():
            storage["rotational"] = flag.read_text().strip() == "1"
            break
    details["storage"] = storage
    machine_id = None
    with suppress(OSError):
        machine_id = hashlib.sha256(Path("/etc/machine-id").read_bytes().strip()).hexdigest()
    details["resume_invariants"] = {
        "host": {"node": platform.node(), "machine_id_sha256": machine_id},
        "cpu": {
            "model": model,
            "count": details["cpu_count"],
            "isa": details["cpu_isa"],
            "microcode": details["microcode"],
        },
        "os": details["platform"],
        "python": {
            "version": sys.version,
            "executable": str(Path(sys.executable).resolve()),
            "compiler": details["compiler"],
        },
        "openssl": ssl.OPENSSL_VERSION,
        "affinity": details["affinity"],
        "storage": storage,
        "code_lock": {
            "runner_sha256": sha256_file(Path(__file__)),
            "runner_import_path": details["runner_import_path"],
            "sigma_import_path": details["sigma_import_path"],
            "artifact_sha256": manifest.get("artifact_sha256"),
            "dependency_lock_sha256": manifest["dependency_lock_sha256"],
            "dependencies": details["dependencies"],
        },
    }
    return details


def _metric_integer(metrics: dict[str, Any], name: str, minimum: int = 0) -> int:
    value = metrics.get(name)
    if type(value) is not int or value < minimum:
        raise ValueError(f"invalid required metric integer: {name}")
    return value


def _finite_metrics(value: Any) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _finite_metrics(item)
    elif isinstance(value, list):
        for item in value:
            _finite_metrics(item)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError("non-finite raw measurement")


def _validate_success_metrics(
    case: dict[str, Any], config: dict[str, Any], metrics: dict[str, Any]
) -> None:
    phase, factors = case["phase"], case["factors"]
    _finite_metrics(metrics)
    if phase == "D1":
        difference = metrics.get("projection_difference_hex")
        try:
            raw = bytes.fromhex(difference) if isinstance(difference, str) else b""
        except ValueError as exc:
            raise ValueError("invalid D1 projection bytes") from exc
        changed = sum(byte.bit_count() for byte in raw)
        ratio = metrics.get("normalized_hamming")
        if (
            len(raw) != 32
            or _metric_integer(metrics, "projection_bits") != 256
            or _metric_integer(metrics, "projection_changed_bits") != changed
            or isinstance(ratio, bool)
            or not isinstance(ratio, (int, float))
            or ratio != changed / 256
        ):
            raise ValueError("D1 projection/count/normalized distance mismatch")
    elif phase == "C1":
        checks = metrics.get("checks")
        required = {"memory_file", "canonical_parse", "full_verify", "irregular_io"}
        if config["conformance"]["independent_consumer"]:
            required.add("independent")
        if (
            not isinstance(checks, dict)
            or any(checks.get(name) is not True for name in required)
            or any(
                type(value) is not bool
                and not (isinstance(value, str) and value.startswith("not-applicable:"))
                for value in checks.values()
            )
            or any(value is False for value in checks.values())
        ):
            raise ValueError("C1 successful record lacks successful conformance checks")
        for chunk in config["conformance"]["stream_chunks"]:
            if f"chunk-{chunk}" not in checks:
                raise ValueError("C1 record lacks declared fragment check")
        if (
            metrics.get("input_bytes") != factors["bytes"]
            or type(metrics.get("input_bytes")) is not int
        ):
            raise ValueError("C1 input byte count mismatch")
        _metric_integer(metrics, "output_bytes", 1)
    elif phase == "C2":
        expected = factors["corruption"]
        if expected == "wire":
            expected = "truncation" if case["replicate_id"] % 2 == 0 else "trailing-bytes"
        if metrics.get("rejected") is not True or metrics.get("corruption") != expected:
            raise ValueError("C2 successful record lacks directed corruption rejection")
    elif phase.startswith("B") or phase == "CONTROL":
        _metric_integer(metrics, "wall_time_ns", 1)
        _metric_integer(metrics, "cpu_time_ns")
        if _metric_integer(metrics, "input_bytes") != factors["bytes"]:
            raise ValueError("benchmark input byte count mismatch")
        _metric_integer(metrics, "output_bytes", 1)
        if phase != "CONTROL":
            worker = _metric_integer(metrics, "worker_cpu_time_ns")
            child = _metric_integer(metrics, "child_cpu_time_ns")
            if metrics["cpu_time_ns"] != worker + child:
                raise ValueError("benchmark CPU total differs from its scopes")
        if phase == "B7":
            for name in (
                "rss_peak_bytes",
                "rss_aggregate_samples",
                "python_peak_bytes",
                "spool_peak_bytes",
            ):
                _metric_integer(metrics, name)
            if metrics.get("rss_aggregate_peak_bytes") is not None:
                _metric_integer(metrics, "rss_aggregate_peak_bytes")
            if metrics["spool_peak_bytes"] > factors["bytes"] or any(
                not isinstance(metrics.get(name), str) or not metrics[name]
                for name in (
                    "rss_method",
                    "rss_aggregate_method",
                    "python_memory_method",
                    "timing_interpretation",
                )
            ):
                raise ValueError("B7 memory/spool scope is incomplete")
        if phase == "CONTROL":
            _metric_integer(metrics, "control_wall_time_ns", 1)
            _metric_integer(metrics, "control_cpu_time_ns")
            iterations = _metric_integer(metrics, "control_iterations", 1)
            calls = metrics.get("primitive_calls")
            if (
                not isinstance(calls, dict)
                or not calls
                or any(type(value) is not int or value < 0 for value in calls.values())
            ):
                raise ValueError("CONTROL lacks actual Sigma invocation counts")
            per_iteration = 4 if factors["control"] == "concat-four" else 1
            if (
                _metric_integer(metrics, "control_primitive_calls", 1) != iterations * per_iteration
                or type(metrics.get("call_difference")) is not int
                or metrics["call_difference"] != iterations * per_iteration - sum(calls.values())
            ):
                raise ValueError("CONTROL invocation matching is inconsistent")
    elif phase == "PILOT":
        expected = f"{factors['suite']}/{factors['bytes']}/{factors['control']}"
        if metrics.get("calibration_key") != expected:
            raise ValueError("pilot calibration identity mismatch")
        for name in ("reference_wall_ns", "control_iteration_wall_ns", "suggested_iterations"):
            _metric_integer(metrics, name, 1)


def _verify_b8_record(
    workspace: Path, config: dict[str, Any], case: dict[str, Any], record: dict[str, Any]
) -> str:
    metrics, factors = record["raw_metrics"], case["factors"]
    if record["status"] in {"error", "cancelled", "timeout"} and "selection_sha256" not in metrics:
        return case["message_id"]
    selection = _load_b8_selection(config, factors["suite"], factors["bytes"], workspace)
    lo, hi = factors["t_bin"]
    indices = selection["selected"][f"{lo}-{hi}/{factors['state_count']}"]
    expected = {
        "selection_sha256": selection["selection_sha256"],
        "selection_id": f"{factors['suite']}/{factors['bytes']}/{config_digest(config)}",
        "selection_candidates": selection["candidates"],
        "selection_available": len(indices),
        "selection_population_estimate": False,
    }
    if any(
        type(metrics.get(name)) is not type(value) or metrics.get(name) != value
        for name, value in expected.items()
    ):
        raise ValueError("B8 record does not bind verified selection cache")
    _metric_integer(metrics, "selection_time_ns")
    if case["replicate_id"] >= len(indices):
        if record["status"] != "not-applicable" or "selection_candidate" in metrics:
            raise ValueError("B8 uncovered stratum lacks correct terminal status")
        return case["message_id"]
    candidate = indices[case["replicate_id"]]
    if (
        record["status"] == "not-applicable"
        or type(metrics.get("selection_candidate")) is not int
        or metrics["selection_candidate"] != candidate
    ):
        raise ValueError("B8 candidate differs from the frozen stratum/replicate selection")
    if record["status"] == "success" and (
        not lo <= _metric_integer(metrics, "target_round") <= hi
        or _metric_integer(metrics, "state_count") != factors["state_count"]
    ):
        raise ValueError("B8 successful record escaped its actual parameter stratum")
    return f"{config['namespace']}/B8-selection/{factors['bytes']}/{candidate}"


def verify_case_record(
    workspace: Path,
    config: dict[str, Any],
    manifest: dict[str, Any],
    environment_sha256: str,
    case: dict[str, Any],
) -> dict[str, Any]:
    key = _key(case, config)
    path = record_path_v3(workspace, key)
    receipt_path = receipt_path_v3(workspace, key)
    if (
        path.is_symlink()
        or receipt_path.is_symlink()
        or not path.resolve().is_relative_to(workspace.resolve())
        or not receipt_path.resolve().is_relative_to(workspace.resolve())
    ):
        raise ValueError("symlink scientific record/receipt rejected")
    raw = path.read_bytes()
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema") != "sigma-v3-r15-run-receipt-v1"
        or receipt.get("run_key") != key.stable_id
        or receipt.get("record_path") != str(path.relative_to(workspace))
    ):
        raise ValueError("receipt schema/identity/path mismatch")
    if receipt.get("record_sha256") != hashlib.sha256(raw).hexdigest():
        raise ValueError("record hash mismatch")
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise ValueError("scientific record must be an object")
    expected = {
        "schema": RECORD_SCHEMA,
        "namespace": config["namespace"],
        "run_key": case["run_key"],
        "phase": case["phase"],
        "attack_id": case["phase"],
        "cell_id": case["case_id"],
        "replicate_id": case["replicate_id"],
        "case_factors": case["factors"],
        "planned_message_id": case["message_id"],
        **_bindings(manifest, environment_sha256),
    }
    if any(
        type(record.get(field)) is not type(value)
        or canonical_json(record.get(field)) != canonical_json(value)
        for field, value in expected.items()
    ):
        raise ValueError(f"record identity/binding mismatch: {path}")
    if (
        type(record.get("status")) is not str
        or record["status"] not in STATUSES
        or not isinstance(record.get("raw_metrics"), dict)
    ):
        raise ValueError(f"record terminal status/metrics invalid: {path}")
    if record["status"] != "success" and (
        not isinstance(record.get("reason"), str) or not record["reason"].strip()
    ):
        raise ValueError(f"non-success record lacks explicit reason: {path}")
    _finite_metrics(record["raw_metrics"])
    if record["status"] == "success":
        _validate_success_metrics(case, config, record["raw_metrics"])
    if case["phase"] == "B8" and "t_bin" in case["factors"]:
        expected_message = _verify_b8_record(workspace, config, case, record)
    else:
        expected_message = case["message_id"]
    if record.get("message_id") != expected_message:
        raise ValueError(f"record message pairing mismatch: {path}")
    if record.get("driver_log"):
        log = workspace / record["driver_log"]
        if not log.resolve().is_relative_to(workspace.resolve()) or sha256_file(log) != record.get(
            "driver_log_sha256"
        ):
            raise ValueError(f"case driver log missing/tampered: {path}")
    return record


def audit_suite(
    workspace: Path,
    config: dict[str, Any],
    manifest: dict[str, Any],
    *,
    require_complete: bool = True,
    cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check exact case identities and receipts; negative terminal outcomes remain data."""
    validate_manifest(config, manifest, pilot=config["namespace"].endswith("-pilot-v1"))
    expected = {
        _key(case, config): case for case in (cases if cases is not None else iter_cases(config))
    }
    environment_sha = _environment_binding(workspace, config, manifest)
    expected_paths = {record_path_v3(workspace, key) for key in expected}
    paths = set((workspace / "raw").rglob("*.json"))
    if paths - expected_paths:
        raise ValueError("unexpected supplemental RunKeys/records")
    observed = []
    statuses: dict[str, Counter[str]] = {}
    selection_bindings: dict[str, str] = {}
    for key, case in expected.items():
        if record_path_v3(workspace, key) in paths:
            record = verify_case_record(workspace, config, manifest, environment_sha, case)
            observed.append(key)
            statuses.setdefault(case["phase"], Counter())[record["status"]] += 1
            if case["phase"] == "B8" and record["raw_metrics"].get("selection_sha256"):
                selection_bindings[record["raw_metrics"]["selection_id"]] = record["raw_metrics"][
                    "selection_sha256"
                ]
    receipts = {
        path.relative_to(workspace / "receipts")
        for path in (workspace / "receipts").rglob("*.json")
    }
    if receipts != {path.relative_to(workspace / "raw") for path in paths}:
        raise ValueError("orphaned or missing supplemental receipts")
    ledger = build_ledger_v3(workspace, observed)
    (workspace / "final-suite-ledger.json").write_bytes(canonical_json(ledger) + b"\n")
    observed_set = set(observed)
    missing = [key.stable_id for key in expected if key not in observed_set]
    summary = {
        "schema": "sigma-final-suite-summary-v1",
        "namespace": config["namespace"],
        "expected_records": len(expected),
        "observed_records": len(observed),
        "missing_run_keys": missing,
        "counts_by_phase": {
            phase: dict(sorted(values.items())) for phase, values in sorted(statuses.items())
        },
        "ledger_root": ledger["root_sha256"],
        "selection_bindings": dict(sorted(selection_bindings.items())),
        "integrity_passed": not missing,
        "all_applicable_cases_successful": not missing
        and not any(
            counter[status]
            for counter in statuses.values()
            for status in ("error", "timeout", "cancelled")
        ),
        "interpretation": "completeness/integrity is separate from scientific success",
        **_bindings(manifest, environment_sha),
    }
    (workspace / "final-suite-summary.json").write_bytes(canonical_json(summary) + b"\n")
    if require_complete and missing:
        raise ValueError(f"supplemental acquisition incomplete: {len(missing)} missing cases")
    return summary


def ordered_cases(config: dict[str, Any], cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Randomize paired blocks and construction/condition order within each phase."""
    by_phase: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for case in cases:
        factors = case["factors"]
        block = {
            key: value
            for key, value in factors.items()
            if key not in {"suite", "backend", "warmups", "chunk_bytes"}
        }
        # Derived B8 strata have different selected inputs and are not paired to forced v2.
        if case["phase"] == "B8":
            block["parameter_source"] = "derived-selection" if "t_bin" in factors else "forced-v2"
        block["replicate_id"] = case["replicate_id"]
        token = canonical_json(block).decode("utf-8")
        by_phase.setdefault(case["phase"], {}).setdefault(token, []).append(case)
    result = []
    phase_order = [*PHASES, "PILOT"]
    for phase in phase_order:
        blocks = by_phase.get(phase, {})
        tokens = sorted(blocks)
        derived_random(config["master_seed"], f"{config['namespace']}/block-order/{phase}").shuffle(
            tokens
        )
        for token in tokens:
            members = sorted(blocks[token], key=lambda case: case["run_key"])
            derived_random(
                config["master_seed"], f"{config['namespace']}/within-block/{phase}/{token}"
            ).shuffle(members)
            result.extend(members)
    if len(result) != len(cases):
        raise ValueError("unrecognized supplemental phase in acquisition plan")
    return result


def run_suite(
    workspace: Path,
    config: dict[str, Any],
    manifest: dict[str, Any],
    *,
    phases: list[str] | None = None,
    pilot_cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    validate_manifest(config, manifest, pilot=pilot_cases is not None)
    workspace.mkdir(parents=True, exist_ok=True)
    if workspace.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        raise ValueError("scientific data must live outside the code working tree")
    environment = workspace / "environment.json"
    current_environment = _capture_acquisition_environment(
        workspace, config, manifest, pilot=pilot_cases is not None
    )
    if not environment.exists():
        environment.write_bytes(canonical_json(current_environment) + b"\n")
    else:
        previous = json.loads(environment.read_text())
        _environment_binding(workspace, config, manifest)
        if canonical_json(previous.get("resume_invariants")) != canonical_json(
            current_environment["resume_invariants"]
        ):
            raise ValueError(
                "acquisition environment drift; audit is allowed, appending measurements is not"
            )
    environment_sha = _environment_binding(workspace, config, manifest)
    selected = list(pilot_cases if pilot_cases is not None else iter_cases(config, phases))
    if len({case["run_key"] for case in selected}) != len(selected):
        raise ValueError("duplicate planned supplemental RunKey")
    for case in ordered_cases(config, selected):
        key = _key(case, config)
        if record_path_v3(workspace, key).exists():
            old = verify_case_record(workspace, config, manifest, environment_sha, case)
            if old["status"] in {"error", "cancelled"}:
                raise RuntimeError(f"preserved failed case requires review: {old['run_key']}")
            continue
        outcome = _run_isolated(case, config, workspace)
        record = {
            "schema": RECORD_SCHEMA,
            "namespace": config["namespace"],
            "run_key": case["run_key"],
            "phase": case["phase"],
            "attack_id": case["phase"],
            "cell_id": case["case_id"],
            "replicate_id": case["replicate_id"],
            "case_factors": case["factors"],
            "planned_message_id": case["message_id"],
            "message_id": case["message_id"],
            **_bindings(manifest, environment_sha),
            **outcome,
        }
        atomic_write_record_v3(workspace, key, record)
        verify_case_record(workspace, config, manifest, environment_sha, case)
        if outcome["status"] in {"error", "cancelled"}:
            raise RuntimeError(
                f"supplemental case stopped: {case['run_key']} ({outcome.get('reason')}); evidence={record_path_v3(workspace, key)}"
            )
    return audit_suite(
        workspace, config, manifest, require_complete=phases is None, cases=pilot_cases
    )


def pilot_cases(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Small separately identified execution checks plus bounded control calibration."""
    cases = []
    for suite in _sigma_suites(config):
        cases.append(
            _case(config, "C1", {"suite": suite, "bytes": 64, "operation": "conformance"}, 1)
        )
        for corruption in config["conformance"]["corruption_classes"]:
            cases.append(
                _case(
                    config,
                    "C2",
                    {
                        "suite": suite,
                        "bytes": 64,
                        "operation": "corruption",
                        "corruption": corruption,
                    },
                    0,
                )
            )
    for suite in config["differential"]["suites"]:
        cases.append(
            _case(
                config,
                "D1",
                {"suite": suite, "bytes": 64, "corpus": "uniform", "operation": "diffusion"},
                0,
            )
        )
    for phase in ("B1", "B2", "B3", "B4", "B5", "B6", "B7", "B8"):
        case = next(iter_cases(config, [phase]))
        cases.append(case)
    design = config["cost_controls"]
    for suite, size, control in itertools.product(
        config["suites"]["r12"] + config["suites"]["r125"],
        design["input_bytes"],
        ("concat-four", "iterated-sha512"),
    ):
        cases.append(
            _case(
                config,
                "PILOT",
                {
                    "suite": suite,
                    "bytes": size,
                    "control": control,
                    "operation": "nonconfirmatory-calibration",
                },
                0,
            )
        )
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "manifest", "smoke", "run", "audit", "worker"))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--lock", type=Path)
    parser.add_argument("--phase", action="append", choices=PHASES)
    args = parser.parse_args()
    if args.command == "worker":
        print(json.dumps(_worker(json.load(sys.stdin))))
        return 0
    if args.config is None:
        parser.error("--config is required")
    config = load_config(args.config)
    if args.command == "plan":
        counts = Counter(case["phase"] for case in iter_cases(config, args.phase))
        print(
            json.dumps(
                {
                    "namespace": config["namespace"],
                    "config_sha256": config_digest(config),
                    "counts": counts,
                    "total": sum(counts.values()),
                },
                sort_keys=True,
            )
        )
        return 0
    if args.command == "manifest":
        if args.lock is None or args.manifest is None:
            parser.error("manifest requires --lock and --manifest output")
        result = prepare_manifest(config, args.artifact, args.lock)
        args.manifest.write_bytes(canonical_json(result) + b"\n")
    else:
        if args.workspace is None:
            parser.error("--workspace is required")
        workspace = args.workspace.resolve()
        if args.command == "smoke":
            if args.lock is None:
                parser.error("smoke requires --lock")
            config = json.loads(json.dumps(config))
            config["namespace"] = config["pilot_namespace"]
            config["master_seed"] = config["pilot_namespace"] + "/public-seed"
            manifest = prepare_manifest(config, args.artifact, args.lock)
            workspace.mkdir(parents=True, exist_ok=True)
            (workspace / "pilot-config.json").write_bytes(canonical_json(config) + b"\n")
            (workspace / "execution-manifest.json").write_bytes(canonical_json(manifest) + b"\n")
            selected = pilot_cases(config)
            result = run_suite(workspace, config, manifest, pilot_cases=selected)
            calibration = {}
            for case in selected:
                if case["phase"] == "PILOT":
                    record = json.loads(record_path_v3(workspace, _key(case, config)).read_text())
                    metrics = record["raw_metrics"]
                    calibration[metrics["calibration_key"]] = metrics["suggested_iterations"]
            (workspace / "control-calibration.json").write_bytes(
                canonical_json(
                    {
                        "namespace": config["namespace"],
                        "wall_iterations": calibration,
                        "limits_used": config["limits"],
                        "source_sha256": sha256_file(Path(__file__)),
                    }
                )
                + b"\n"
            )
        else:
            if args.manifest is None:
                parser.error("--manifest is required")
            manifest = json.loads(args.manifest.read_text())
            result = (
                run_suite(workspace, config, manifest, phases=args.phase)
                if args.command == "run"
                else audit_suite(workspace, config, manifest)
            )
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
