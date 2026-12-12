"""Merge and audit R15 STAT-01 confirmatory shards and retained evidence."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .common import canonical_json, sha256_file
from .r13_schema import ResourceBudget
from .r15_data import RunKeyV3, atomic_write_record_v3, build_ledger_v3, record_path_v3
from .r15_estimators import clopper_pearson_interval_v3
from .r15_stat_adapters import StreamIdentityV3, derive_stream_seed_v3
from .r141_protocol import R141_FREEZE_ID
from .r141_schema import ConfirmatoryRecordR141

EXPECTED_STAT_RUN_UNITS = 1_536
TOTAL_BYTES = 64 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024
BATTERY_SCOPE_AMENDMENT = "aa298340f72f9610b6c2021dc3ac61c4f7cd3a89"


def _nist_flagged_lines(report: str) -> int:
    return sum(
        1
        for line in report.splitlines()
        if "*" in line and not set(line.strip()) <= {"*", "-", " "}
    )


def _practrand_counts(output: str) -> tuple[int, int]:
    return (
        sum("FAIL" in line for line in output.splitlines()),
        sum("suspicious" in line.lower() and "FAIL" not in line for line in output.splitlines()),
    )


def _nist_completed(code: int, console: str, report: str) -> bool:
    return (
        code in (0, 1)
        and "Statistical Testing Complete" in console
        and "RESULTS FOR THE UNIFORMITY OF P-VALUES" in report
        and "PROPORTION OF PASSING SEQUENCES" in report
        and "LinearComplexity" in report
    )


def _practrand_reported_bytes(output: str) -> int:
    lengths = re.findall(r"length=\s*(\d+)\s+(kilobytes?|megabytes?)\s+\(2\^(\d+) bytes\)", output)
    if not lengths:
        return 0
    amount, unit, exponent = lengths[-1]
    length = int(amount) * (1024 if unit.startswith("kilo") else 1024 * 1024)
    return length if length == 2 ** int(exponent) else 0


def _practrand_completed(code: int, output: str) -> bool:
    length = _practrand_reported_bytes(output)
    # The frozen pre0.95 command exits 0 immediately on a FAIL (default -tlfail).
    return (
        code == 0
        and "PractRand version" in output
        and (
            length == TOTAL_BYTES
            or (CHUNK_BYTES <= length <= TOTAL_BYTES and _practrand_counts(output)[0] > 0)
        )
    )


def expected_stat_runkeys(config_root: Path) -> tuple[RunKeyV3, ...]:
    config = json.loads((config_root / "stat-01.json").read_text(encoding="utf-8"))
    if config.get("attack_id") != "STAT-01" or config.get("freeze_id") != R141_FREEZE_ID:
        raise ValueError("STAT config attack/freeze mismatch")
    keys = [
        RunKeyV3(R141_FREEZE_ID, "STAT-01", str(cell["cell_id"]), replicate_id)
        for cell in config["cells"]
        for replicate_id in range(int(cell["replicates"]))
    ]
    if len(keys) != EXPECTED_STAT_RUN_UNITS or len(keys) != len(set(keys)):
        raise RuntimeError("STAT expected-run cardinality or uniqueness drifted")
    return tuple(sorted(keys))


def _load_record(record_path: Path) -> tuple[dict[str, Any], RunKeyV3]:
    value = json.loads(record_path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError("STAT record must be an object")
    record = ConfirmatoryRecordR141(
        **{
            **value,
            "claim_ids": tuple(value["claim_ids"]),
            "declared": ResourceBudget(**value["declared"]),
            "observed": ResourceBudget(**value["observed"]),
        }
    )
    key = RunKeyV3(record.freeze_id, record.attack_id, record.cell_id, record.replicate_id)
    root = record_path.parents[3]
    if record_path != record_path_v3(root, key):
        raise ValueError("STAT record path differs from its identity")
    receipt_path = root / "receipts" / record_path.relative_to(root / "raw")
    receipt = json.loads(receipt_path.read_bytes())
    expected_receipt = {
        "schema": "sigma-v3-r15-run-receipt-v1",
        "run_key": key.stable_id,
        "record_path": str(record_path.relative_to(root)),
        "record_sha256": sha256_file(record_path),
    }
    if receipt != expected_receipt:
        raise ValueError(f"STAT receipt mismatch for {record_path}")
    return value, key


def _verified_evidence(
    record_path: Path,
    record: dict[str, Any],
    cell: dict[str, Any],
) -> tuple[Path, Path, Path]:
    root = record_path.parents[3]
    stem = root / "logs" / str(record["cell_id"]) / f"{record['replicate_id']:08d}"
    paths = (
        Path(str(stem) + "-stream.json"),
        Path(str(stem) + "-nist.txt"),
        Path(str(stem) + "-practrand.txt"),
    )
    metrics = record["metrics"]
    for path, field in zip(
        paths, ("stream_hashes_sha256", "nist_log_sha256", "practrand_log_sha256"), strict=True
    ):
        if not path.is_file() or sha256_file(path) != metrics.get(field):
            raise ValueError(f"STAT retained evidence digest mismatch: {path}")
    evidence = json.loads(paths[0].read_bytes())
    factors = cell["factors"]
    identity = StreamIdentityV3(
        freeze_id=R141_FREEZE_ID,
        construction=str(factors["construction"]),
        corpus=str(factors["corpus"]),
        stream_id=record["replicate_id"],
        seed_hex=derive_stream_seed_v3(
            R141_FREEZE_ID,
            str(factors["construction"]),
            str(factors["corpus"]),
            record["replicate_id"],
        ).hex(),
        total_bytes=TOTAL_BYTES,
        chunk_bytes=CHUNK_BYTES,
    )
    if evidence.get("schema") != "sigma-final-stat-stream-evidence-v1" or evidence.get(
        "identity"
    ) != asdict(identity):
        raise ValueError("STAT stream identity mismatch")
    commands = evidence.get("commands")
    if not isinstance(commands, dict) or set(commands) != {"nist-sts", "practrand"}:
        raise ValueError("STAT command evidence missing")
    for battery, name, arguments in (
        ("nist-sts", "assess", ["1048576"]),
        ("practrand", "RNG_test", ["stdin64", "-tlmin", "1MB", "-tlmax", "64MB"]),
    ):
        command = commands[battery]
        if (
            not isinstance(command, list)
            or not command
            or Path(command[0]).name != name
            or command[1:] != arguments
        ):
            raise ValueError("STAT command profile mismatch")
    hashes = evidence.get("hashes")
    if not isinstance(hashes, dict):
        raise ValueError("STAT stream hashes missing")
    chunks = hashes.get("chunk_sha256")
    if (
        hashes.get("total_bytes") != TOTAL_BYTES
        or hashes.get("chunk_bytes") != CHUNK_BYTES
        or hashes.get("sha256") != metrics.get("stream_sha256")
        or not isinstance(chunks, list)
        or len(chunks) != 64
        or any(
            not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            for digest in [hashes.get("sha256"), *chunks]
        )
        or metrics.get("stream_bytes") != TOTAL_BYTES
        or metrics.get("stream_chunk_count") != 64
    ):
        raise ValueError("STAT stream hash/size contract mismatch")
    if record["construction"] != factors["construction"]:
        raise ValueError("STAT record construction/claims mismatch")
    if record["declared"] != cell["budget"]:
        raise ValueError("STAT declared budget mismatch")
    nist_log, practrand_output = (path.read_text(encoding="utf-8") for path in paths[1:])
    console, separator, report = nist_log.partition("\n\n=== finalAnalysisReport ===\n")
    nist_ok = bool(separator) and _nist_completed(metrics["nist_exit_code"], console, report)
    practrand_ok = _practrand_completed(metrics["practrand_exit_code"], practrand_output)
    if metrics.get("practrand_reported_bytes") != _practrand_reported_bytes(practrand_output):
        raise ValueError("STAT PractRand reported length differs from retained output")
    if (
        metrics.get("nist_completed") is not nist_ok
        or metrics.get("practrand_completed") is not practrand_ok
    ):
        raise ValueError("STAT battery completion evidence mismatch")
    if record["status"] not in ("success", "error", "timeout"):
        raise ValueError("STAT battery terminal status is invalid")
    complete = nist_ok and practrand_ok
    if complete != (record["status"] == "success"):
        raise ValueError("STAT terminal status differs from battery completion")
    nist_flags = _nist_flagged_lines(report)
    failures, suspicious = _practrand_counts(practrand_output)
    if (
        metrics.get("nist_flagged_lines") != nist_flags
        or metrics.get("practrand_fail_count") != failures
        or metrics.get("practrand_suspicious_count") != suspicious
    ):
        raise ValueError("STAT parsed counts differ from retained logs")
    expected_anomaly = bool(nist_flags or failures) if complete else None
    if metrics.get("raw_anomaly_indicator") is not expected_anomaly:
        raise ValueError("STAT anomaly differs from completed battery results")
    return paths


def _verify_record_bindings(
    record: dict[str, Any],
    *,
    execution: dict[str, Any],
    execution_sha256: str,
    config_sha256: str,
    claims: tuple[str, ...],
    campaign_id: str = "confirmatory-v3-r141-stat",
) -> None:
    expected = {
        "attack_id": "STAT-01",
        "campaign_id": campaign_id,
        "claim_ids": list(claims),
        "code_commit": execution["source_commit"],
        "execution_manifest_sha256": execution_sha256,
        "config_sha256": config_sha256,
        **{
            field: execution[field]
            for field in ("artifact_sha256", "preregistration_sha256", "dependency_lock_sha256")
        },
    }
    for field, value in expected.items():
        if record.get(field) != value:
            raise ValueError(f"STAT record provenance mismatch: {field}")


def audit_and_merge_stat(
    *,
    shards_root: Path,
    config_root: Path,
    execution_manifest_path: Path,
    output_root: Path,
) -> dict[str, object]:
    execution = json.loads(execution_manifest_path.read_bytes())
    if (
        execution.get("schema") != "sigma-v3-r15-stat-execution-manifest-v1"
        or execution.get("confirmatory_unlocked") is not True
        or execution.get("external_batteries") != ["nist-sts", "practrand"]
    ):
        raise ValueError("STAT execution manifest schema/unlock/batteries mismatch")
    expected = expected_stat_runkeys(config_root)
    expected_ids = {key.stable_id for key in expected}
    config = json.loads((config_root / "stat-01.json").read_bytes())
    cells = {str(cell["cell_id"]): cell for cell in config["cells"]}
    execution_sha256 = sha256_file(execution_manifest_path)
    config_sha256 = sha256_file(config_root / "stat-01.json")
    if execution.get("stat_config_sha256") != config_sha256:
        raise ValueError("STAT config differs from the pre-data execution manifest")
    observed: dict[str, dict[str, Any]] = {}
    evidence_by_key: dict[str, tuple[Path, Path, Path]] = {}
    shard_keys: dict[Path, list[RunKeyV3]] = defaultdict(list)
    statuses: Counter[str] = Counter()
    anomaly_by_cell: dict[str, list[bool]] = defaultdict(list)
    invalid_by_cell: Counter[str] = Counter()
    for path in sorted(shards_root.glob("**/raw/**/*.json")):
        record, key = _load_record(path)
        run_key = key.stable_id
        if run_key in observed or run_key not in expected_ids:
            raise RuntimeError(f"duplicate or unexpected STAT RunKey: {run_key}")
        _verify_record_bindings(
            record,
            execution=execution,
            execution_sha256=execution_sha256,
            config_sha256=config_sha256,
            claims=tuple(config["claims"]),
        )
        if record["metrics"].get("adjusted_anomaly_rate") is not None:
            raise ValueError("per-stream adjusted anomaly rate must remain aggregate-only")
        evidence_by_key[run_key] = _verified_evidence(path, record, cells[key.cell_id])
        observed[run_key] = record
        shard_keys[path.parents[3]].append(key)
        statuses[record["status"]] += 1
        anomaly = record["metrics"]["raw_anomaly_indicator"]
        if isinstance(anomaly, bool):
            anomaly_by_cell[key.cell_id].append(anomaly)
        else:
            invalid_by_cell[key.cell_id] += 1
    for root, keys in shard_keys.items():
        report = json.loads((root / "shard-report.json").read_bytes())
        ledger = build_ledger_v3(root, keys)
        shard_statuses = Counter(observed[key.stable_id]["status"] for key in keys)
        if (
            report.get("schema") != "sigma-v3-r15-stat-shard-report-v1"
            or report.get("confirmatory") is not True
            or report.get("written_records") != len(keys)
            or report.get("selected_run_units") != len(keys)
            or report.get("statuses") != dict(shard_statuses)
            or report.get("ledger_root") != ledger["root_sha256"]
        ):
            raise ValueError("STAT shard report/ledger mismatch")
    if set(observed) != expected_ids:
        raise RuntimeError(f"STAT coverage mismatch: missing={len(expected_ids - set(observed))}")
    output_root.mkdir(parents=True, exist_ok=True)
    for key in expected:
        atomic_write_record_v3(output_root, key, observed[key.stable_id])
        for source in evidence_by_key[key.stable_id]:
            destination = output_root / "logs" / key.cell_id / source.name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)
    ledger = build_ledger_v3(output_root, list(expected))
    (output_root / "stat-ledger.json").write_bytes(canonical_json(ledger) + b"\n")
    intervals = {
        cell_id: {
            "valid_streams": len(values),
            "anomalous_streams": sum(values),
            "raw_rate": sum(values) / len(values),
            "ci95": asdict(clopper_pearson_interval_v3(sum(values), len(values))),
        }
        for cell_id, values in sorted(anomaly_by_cell.items())
        if values
    }
    summary = {
        "schema": "sigma-v3-r15-stat-dataset-v1",
        "confirmatory": True,
        "expected_run_units": len(expected),
        "observed_run_units": len(observed),
        "mandatory_batteries": ["nist-sts", "practrand"],
        "battery_scope_amendment_commit": BATTERY_SCOPE_AMENDMENT,
        "historical_original_four_batteries_executed": False,
        "statuses": dict(sorted(statuses.items())),
        "raw_anomaly_rates_by_cell": {
            cell_id: value["raw_rate"] for cell_id, value in intervals.items()
        },
        "raw_anomaly_intervals_by_cell": intervals,
        "invalid_streams_by_cell": dict(sorted(invalid_by_cell.items())),
        "adjusted_anomaly_analysis": "pending locked R15-G calibrated battery-family Holm analysis",
        "ledger_root": ledger["root_sha256"],
        "integrity_passed": True,
        "passed": statuses["success"] == len(expected),
    }
    (output_root / "stat-summary.json").write_bytes(canonical_json(summary) + b"\n")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=Path, required=True)
    parser.add_argument("--configs", type=Path, required=True)
    parser.add_argument("--execution-manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        report = audit_and_merge_stat(
            shards_root=args.shards,
            config_root=args.configs,
            execution_manifest_path=args.execution_manifest,
            output_root=args.output,
        )
    except (OSError, RuntimeError, TypeError, KeyError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_bytes(canonical_json(report) + b"\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
