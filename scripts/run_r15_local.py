#!/usr/bin/env python3
"""Run the frozen R15 local campaign queue without GitHub Actions."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Iterable

from experiments.common import sha256_file
from experiments.r15_data import RunKeyV3, build_ledger_v3, record_path_v3
from experiments.r15_stat_adapters import validate_battery_manifest_entry_v3
from experiments.r141_schema import config_from_dict_r141
from scripts.prepare_r141_confirmatory import prepare_r141_configs
from scripts.r15_local_plan import _load, tasks, validate

CAMPAIGN_ORDER = ("wave1", "wave2", "wave3a", "amendment", "stat", "engineering")
DATASET_MODULES = {
    "wave1": "experiments.r15_wave1_dataset",
    "wave2": "experiments.r15_wave2_dataset",
    "wave3a": "experiments.r15_wave3a_dataset",
    "amendment": "experiments.r15_internal_amendment_dataset",
    "stat": "experiments.r15_stat_dataset",
}
SUMMARY_NAMES = {
    "wave1": "wave1-summary.json",
    "wave2": "wave2-summary.json",
    "wave3a": "wave3a-summary.json",
    "amendment": "internal-amendment-summary.json",
    "stat": "stat-summary.json",
    "engineering": "engineering-summary.json",
}


def _root() -> Path:
    return Path(__file__).resolve().parents[1]


def _default_workspace(root: Path) -> Path:
    return root.parent / f"{root.name}-r15-local-data"


def _slug(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "._-" else "-" for ch in value)


def task_output_dir(workspace: Path, task: dict[str, Any]) -> Path:
    factors = task.get("factors", [])
    suffix = "__".join(_slug(str(item).replace("=", "-")) for item in factors)
    key = _slug(str(task["key"]))
    if suffix:
        key = f"{key}__{suffix}"
    return (
        workspace
        / "shards"
        / str(task["campaign"])
        / f"phase-{int(task['phase']):02d}"
        / key
        / f"shard-{int(task['shard_index']):03d}"
    )


def _json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON must be an object: {path}")
    return value


def _expected_runkeys(workspace: Path, task: dict[str, Any]) -> set[RunKeyV3]:
    campaign = task["campaign"]
    if campaign == "engineering":
        from experiments.r15_application_engineering import ENGINEERING_NAMESPACE, _specs

        return {
            RunKeyV3(ENGINEERING_NAMESPACE, task["attack"], cell, replicate)
            for ordinal, (cell, replicate, _factors) in enumerate(_specs(task["attack"]))
            if ordinal % task["shard_count"] == task["shard_index"]
        }
    source = "stat" if campaign == "stat" else "amendment" if campaign == "amendment" else "base"
    config_name = "stat-01.json" if campaign == "stat" else task["config"]
    config = config_from_dict_r141(
        _json_object(workspace / "bundles" / source / "configs" / config_name)
    )
    filters = (
        {"construction": task["construction"]}
        if campaign == "stat"
        else dict(factor.split("=", 1) for factor in task.get("factors", []))
    )
    keys: set[RunKeyV3] = set()
    ordinal = 0
    for cell in config.cells:
        if not all(str(cell["factors"].get(name)) == value for name, value in filters.items()):
            continue
        for replicate in range(cell["replicates"]):
            if ordinal % task["shard_count"] == task["shard_index"]:
                keys.add(RunKeyV3(config.freeze_id, config.attack_id, cell["cell_id"], replicate))
            ordinal += 1
    return keys


def _verified_records(
    path: Path, count: int, expected: set[RunKeyV3] | None = None
) -> tuple[str, Counter[str]]:
    raw = sorted((path / "raw").rglob("*.json"))
    receipts = list((path / "receipts").rglob("*.json"))
    if len(raw) != count or {item.relative_to(path / "raw") for item in raw} != {
        item.relative_to(path / "receipts") for item in receipts
    }:
        raise ValueError(f"record/receipt cardinality mismatch: {path}")
    keys: list[RunKeyV3] = []
    statuses: Counter[str] = Counter()
    for candidate in raw:
        record = _json_object(candidate)
        freeze = record.get("freeze_id", record.get("namespace"))
        attack = record.get("attack_id")
        cell = record.get("cell_id")
        replicate = record.get("replicate_id")
        if (
            not isinstance(freeze, str)
            or not isinstance(attack, str)
            or not isinstance(cell, str)
            or type(replicate) is not int
        ):
            raise ValueError(f"invalid record identity: {candidate}")
        key = RunKeyV3(freeze, attack, cell, replicate)
        if (
            candidate.is_symlink()
            or record_path_v3(path, key) != candidate
            or record.get("run_key", key.stable_id) != key.stable_id
        ):
            raise ValueError(f"record path/RunKey mismatch: {candidate}")
        receipt_path = path / "receipts" / candidate.relative_to(path / "raw")
        receipt = _json_object(receipt_path)
        if (
            receipt_path.is_symlink()
            or receipt.get("schema") != "sigma-v3-r15-run-receipt-v1"
            or receipt.get("record_path") != str(candidate.relative_to(path))
        ):
            raise ValueError(f"receipt path mismatch: {receipt_path}")
        keys.append(key)
        statuses[str(record.get("status"))] += 1
    if expected is not None and set(keys) != expected:
        raise ValueError(f"shard RunKeys differ from frozen config selection: {path}")
    return str(build_ledger_v3(path, keys)["root_sha256"]), statuses


def shard_complete(
    path: Path, task: dict[str, Any] | None = None, workspace: Path | None = None
) -> bool:
    try:
        report = _json_object(path / "shard-report.json")
        written = report.get("written_records")
        selected = report.get("selected_run_units", written)
        if (
            type(written) is not int
            or type(selected) is not int
            or written <= 0
            or written != selected
        ):
            return False
        schemas = {
            "sigma-v3-r15-internal-shard-report-v1",
            "sigma-v3-r15-stat-shard-report-v1",
            "sigma-v3-r15-exploratory-engineering-shard-v1",
        }
        if report.get("schema") not in schemas:
            return False
        index, total = report.get("shard_index"), report.get("shard_count")
        if type(index) is not int or type(total) is not int or not 0 <= index < total:
            return False
        if task is not None:
            expected_schema = (
                "sigma-v3-r15-stat-shard-report-v1"
                if task["campaign"] == "stat"
                else "sigma-v3-r15-exploratory-engineering-shard-v1"
                if task["campaign"] == "engineering"
                else "sigma-v3-r15-internal-shard-report-v1"
            )
            if report["schema"] != expected_schema:
                return False
            for name in ("shard_index", "shard_count"):
                if type(report.get(name)) is not int or report[name] != task[name]:
                    return False
            if task["campaign"] == "stat":
                if report.get("construction") != task["construction"]:
                    return False
            else:
                attack = task.get("attack", Path(task.get("config", "")).stem.upper())
                if report.get("attack_id") != attack:
                    return False
                if task["campaign"] != "engineering" and report.get("factor_filters") != dict(
                    factor.split("=", 1) for factor in task.get("factors", [])
                ):
                    return False
        expected = None
        if task is not None:
            if workspace is None:
                workspace = path.parents[4]
            if task_output_dir(workspace, task) != path:
                return False
            expected = _expected_runkeys(workspace, task)
            if written != len(expected):
                return False
        ledger_root, statuses = _verified_records(path, written, expected)
        if statuses["error"]:
            return False
        if report.get("ledger_root") != ledger_root:
            return False
        if "statuses" in report:
            declared = report["statuses"]
            if (
                not isinstance(declared, dict)
                or any(type(value) is not int for value in declared.values())
                or declared != statuses
            ):
                return False
        return True
    except (OSError, UnicodeError, IndexError, KeyError, TypeError, ValueError):
        return False


def _stop_on_recorded_error(path: Path) -> None:
    for raw in sorted((path / "raw").rglob("*.json")):
        try:
            record = _json_object(raw)
        except (OSError, UnicodeError, ValueError):
            continue
        if record.get("status") == "error":
            raise RuntimeError(
                f"recorded execution error {record.get('error_class')}: "
                f"{record.get('metrics')} (raw={raw}, log={path / 'driver.log'}); "
                "preserve this shard and fix the defect before retrying"
            )


def _python(workspace: Path, source: str) -> Path:
    candidate = workspace / "venvs" / source / "bin" / "python"
    if not candidate.is_file():
        raise FileNotFoundError(f"missing campaign interpreter: {candidate}")
    return candidate


def _nist_binary(workspace: Path) -> Path:
    root = workspace / "bundles" / "stat" / "tools" / "nist"
    candidates = [path for path in root.rglob("assess") if path.is_file()]
    if len(candidates) != 1:
        raise ValueError(f"expected exactly one NIST assess binary below {root}")
    return candidates[0]


def task_command(workspace: Path, task: dict[str, Any], output: Path) -> list[str]:
    campaign = str(task["campaign"])
    report = output / "shard-report.json"
    if campaign in {"wave1", "wave2", "wave3a", "amendment"}:
        source = "amendment" if campaign == "amendment" else "base"
        bundle = workspace / "bundles" / source
        command = [
            str(_python(workspace, source)),
            "-I",
            "-m",
            "experiments.r15_confirmatory_internal",
            "--config",
            str(bundle / "configs" / str(task["config"])),
            "--execution-manifest",
            str(bundle / "execution-manifest.json"),
            "--output",
            str(output),
            "--shard-index",
            str(task["shard_index"]),
            "--shard-count",
            str(task["shard_count"]),
            "--report",
            str(report),
        ]
        for factor in task.get("factors", []):
            command.extend(("--factor", str(factor)))
        return command
    if campaign == "engineering":
        return [
            str(_python(workspace, "engineering")),
            "-I",
            "-m",
            "experiments.r15_application_engineering",
            "run",
            "--attack",
            str(task["attack"]),
            "--shard-index",
            str(task["shard_index"]),
            "--shard-count",
            str(task["shard_count"]),
            "--controller-commit",
            "3d69f74850a401f4d4f6738e2b397f7e6f3ee430",
            "--output",
            str(output),
            "--report",
            str(report),
        ]
    if campaign == "stat":
        bundle = workspace / "bundles" / "stat"
        nist_binary = _nist_binary(workspace)
        return [
            str(_python(workspace, "stat")),
            "-I",
            "-m",
            "experiments.r15_stat_confirmatory",
            "--config",
            str(bundle / "configs" / "stat-01.json"),
            "--execution-manifest",
            str(bundle / "execution-manifest.json"),
            "--nist-binary",
            str(nist_binary),
            "--nist-root",
            str(nist_binary.parent),
            "--practrand-binary",
            str(bundle / "tools" / "practrand" / "RNG_test"),
            "--construction",
            str(task["construction"]),
            "--shard-index",
            str(task["shard_index"]),
            "--shard-count",
            str(task["shard_count"]),
            "--resume",
            "--output",
            str(output),
            "--report",
            str(report),
        ]
    raise ValueError(f"unsupported campaign: {campaign}")


def _archive_incomplete(workspace: Path, task: dict[str, Any], output: Path) -> None:
    if output.exists():
        destination = workspace / "failures" / str(task["campaign"])
        destination.mkdir(parents=True, exist_ok=True)
        stamp = str(time.time_ns())
        output.rename(destination / f"{_slug(str(task['task_id']))}-{stamp}")


def run_task(root: Path, workspace: Path, task: dict[str, Any]) -> dict[str, Any]:
    output = task_output_dir(workspace, task)
    _stop_on_recorded_error(output)
    if shard_complete(output, task, workspace):
        return {"task_id": task["task_id"], "status": "skipped"}
    if task["campaign"] == "stat":
        # STAT revalidates every completed stream before resuming the same shard.
        previous_log = output / "driver.log"
        if previous_log.exists():
            archive = workspace / "failures" / "stat-driver-logs"
            archive.mkdir(parents=True, exist_ok=True)
            previous_log.rename(archive / f"{_slug(str(task['task_id']))}-{time.time_ns()}.log")
        output.mkdir(parents=True, exist_ok=True)
    else:
        _archive_incomplete(workspace, task, output)
        output.mkdir(parents=True, exist_ok=False)
    command = task_command(workspace, task, output)
    with (output / "driver.log").open("wb") as log:
        result = subprocess.run(
            command,
            cwd=workspace,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=False,
            env={**os.environ, "PYTHONHASHSEED": "0"},
        )
    _stop_on_recorded_error(output)
    if result.returncode != 0 or not shard_complete(output, task, workspace):
        raise RuntimeError(
            f"shard failed: {task['task_id']} (exit={result.returncode}, "
            f"log={output / 'driver.log'})"
        )
    return {"task_id": task["task_id"], "status": "completed"}


def _run_phase(
    root: Path,
    workspace: Path,
    selected: list[dict[str, Any]],
    workers: int,
) -> dict[str, int]:
    counts = {"completed": 0, "skipped": 0}
    pending = iter(selected)
    futures: dict[Future[dict[str, Any]], dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for task in pending:
            futures[executor.submit(run_task, root, workspace, task)] = task
            if len(futures) == workers:
                break
        while futures:
            wait(futures, return_when=FIRST_COMPLETED)
            done = [future for future in futures if future.done()]
            # Inspect the whole completed batch before submitting another shard.
            results = [future.result() for future in done]
            for future, result in zip(done, results, strict=True):
                futures.pop(future)
                counts[str(result["status"])] += 1
                try:
                    task = next(pending)
                except StopIteration:
                    continue
                futures[executor.submit(run_task, root, workspace, task)] = task
    return counts


def run_campaigns(
    root: Path,
    workspace: Path,
    plan: dict[str, Any],
    campaigns: Iterable[str],
    workers: int,
    stat_workers: int = 1,
) -> dict[str, object]:
    if type(stat_workers) is not int or not 1 <= stat_workers <= 4:
        raise ValueError("STAT workers must be between 1 and 4 after resource calibration")
    expanded = tasks(plan)
    result: dict[str, object] = {}
    for campaign in campaigns:
        campaign_tasks = [item for item in expanded if item["campaign"] == campaign]
        phase_result: dict[str, dict[str, int]] = {}
        for phase in sorted({int(item["phase"]) for item in campaign_tasks}):
            selected = [item for item in campaign_tasks if int(item["phase"]) == phase]
            phase_workers = stat_workers if campaign == "stat" else workers
            phase_result[str(phase)] = _run_phase(root, workspace, selected, phase_workers)
        result[campaign] = phase_result
    return result


def _controller_commit(root: Path) -> str:
    return subprocess.run(
        ["/usr/bin/git", "rev-parse", "HEAD"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _audit_output(workspace: Path, name: str) -> Path:
    datasets = workspace / "datasets"
    datasets.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=f".{name}-audit-", dir=datasets))


def _finish_audit(
    root: Path, workspace: Path, name: str, output: Path, command: list[str]
) -> dict[str, Any]:
    log_path = output / "driver.log"
    with log_path.open("wb") as log:
        log.write((json.dumps(command) + "\n").encode())
        log.flush()
        result = subprocess.run(
            command, cwd=root, stdout=log, stderr=subprocess.STDOUT, check=False
        )
    if result.returncode != 0:
        raise RuntimeError(f"{name} audit failed (exit={result.returncode}, log={log_path})")
    try:
        plan = _load(root)
        summary_name = "r15-final-summary.json" if name == "final" else SUMMARY_NAMES[name]
        summary = _json_object(output / summary_name)
        if name == "final":
            expected = plan["expected_run_units"]["mandatory_total"]
            if (
                summary.get("integrity_passed") is not True
                or summary.get("mandatory_expected_run_units") != expected
                or summary.get("mandatory_observed_run_units") != expected
            ):
                raise ValueError("final integrity/cardinality gate failed")
            attacks = summary.get("mandatory_attacks")
            if (
                not isinstance(attacks, list)
                or len(set(attacks)) != 18
                or summary.get("excluded_exploratory_attacks")
                != ["PARAM-04", "PARAM-05", "PARAM-06"]
            ):
                raise ValueError("final attack coverage gate failed")
            _json_object(output / "r15-locked-analysis-surface.json")
        else:
            engineering = name == "engineering"
            expected = plan["expected_run_units"][
                "exploratory_engineering_records" if engineering else name
            ]
            suffix = "records" if engineering else "run_units"
            if (
                summary.get("passed") is not True
                or type(summary.get(f"expected_{suffix}")) is not int
                or type(summary.get(f"observed_{suffix}")) is not int
                or summary[f"expected_{suffix}"] != expected
                or summary[f"observed_{suffix}"] != expected
            ):
                raise ValueError(f"{name} completeness gate failed")
            if engineering and (
                summary.get("confirmatory") is not False
                or summary.get("counts_toward_r15_pass") is not False
            ):
                raise ValueError("engineering classification gate failed")
        ledgers = list(output.glob("*ledger.json"))
        if len(ledgers) != 1:
            raise ValueError("audit must produce exactly one dataset ledger")
        ledger = _json_object(ledgers[0])
        if (
            not isinstance(ledger.get("entries"), list)
            or len(ledger["entries"]) != expected
            or ledger.get("root_sha256") != summary.get("ledger_root")
        ):
            raise ValueError("dataset ledger gate failed")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(f"{name} audit gate failed: {exc} (log={log_path})") from exc
    destination = workspace / "datasets" / name
    if destination.exists():
        archive = workspace / "failures" / "datasets"
        archive.mkdir(parents=True, exist_ok=True)
        destination.rename(archive / f"{name}-{time.time_ns()}")
    output.rename(destination)
    return summary


def audit_campaign(root: Path, workspace: Path, campaign: str) -> dict[str, Any]:
    output = _audit_output(workspace, campaign)
    shards = workspace / "shards" / campaign
    report = output / "audit-report.json"
    if campaign == "engineering":
        command = [
            sys.executable,
            "-m",
            "experiments.r15_application_engineering",
            "audit",
            "--shards",
            str(shards),
            "--output",
            str(output),
            "--report",
            str(report),
        ]
    else:
        bundle_name = (
            "amendment" if campaign == "amendment" else ("stat" if campaign == "stat" else "base")
        )
        bundle = workspace / "bundles" / bundle_name
        command = [
            sys.executable,
            "-m",
            DATASET_MODULES[campaign],
            "--shards",
            str(shards),
            "--configs",
            str(bundle / "configs"),
            "--execution-manifest",
            str(bundle / "execution-manifest.json"),
            "--output",
            str(output),
            "--report",
            str(report),
        ]
        if campaign in {"wave2", "wave3a"}:
            command.extend(("--controller-commit", _controller_commit(root)))
    return _finish_audit(root, workspace, campaign, output, command)


def final_closure(root: Path, workspace: Path) -> dict[str, Any]:
    output = _audit_output(workspace, "final")
    command = [sys.executable, "-m", "experiments.r15_final_closure"]
    for campaign in ("wave1", "wave2", "wave3a", "amendment", "stat"):
        command.extend(("--dataset", str(workspace / "datasets" / campaign)))
    command.extend(
        (
            "--configs",
            str(workspace / "bundles" / "base" / "configs"),
            "--output",
            str(output),
            "--report",
            str(output / "audit-report.json"),
        )
    )
    return _finish_audit(root, workspace, "final", output, command)


def _check_installed_wheel(interpreter: Path, wheel: Path, workspace: Path) -> None:
    script = """import importlib.metadata, importlib.util, pathlib, sys, zipfile
distribution = importlib.metadata.distribution('sigma-framework')
with zipfile.ZipFile(sys.argv[1]) as archive:
    members = [name for name in archive.namelist() if not name.endswith('/') and name.split('/')[0] in {'sigma', 'experiments', 'reference'}]
    if not members:
        raise RuntimeError('wheel has no campaign package files')
    for package in {name.split('/')[0] for name in members}:
        spec = importlib.util.find_spec(package)
        expected = pathlib.Path(distribution.locate_file(package + '/__init__.py')).resolve()
        if spec is None or spec.origin is None or pathlib.Path(spec.origin).resolve() != expected:
            raise RuntimeError('imported package differs from installed wheel: ' + package)
    for name in members:
        path = pathlib.Path(distribution.locate_file(name))
        if not path.is_file() or path.read_bytes() != archive.read(name):
            raise RuntimeError('installed file differs from frozen wheel: ' + name)
"""
    checked = subprocess.run(
        [str(interpreter), "-I", "-c", script, str(wheel)],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if checked.returncode:
        raise ValueError(f"installed wheel verification failed: {checked.stderr.strip()}")


def check_local(
    root: Path, workspace: Path, plan: dict[str, Any], campaigns: Iterable[str] = CAMPAIGN_ORDER
) -> dict[str, Any]:
    result = validate(root, plan)
    required = {
        "base": (
            "execution-manifest.json",
            "source-freeze.json",
            "runtime-manifest.json",
            "freeze-gate.json",
        ),
        "amendment": ("execution-manifest.json", "pretag-validation.json"),
        "engineering": (),
        "stat": ("execution-manifest.json", "pretag-validation.json", "tools-manifest.json"),
    }
    modules = {
        "base": "experiments.r15_confirmatory_internal",
        "amendment": "experiments.r15_confirmatory_internal",
        "engineering": "experiments.r15_application_engineering",
        "stat": "experiments.r15_stat_confirmatory",
    }
    schemas = {
        "base": "sigma-v3-r15-execution-manifest-v2",
        "amendment": "sigma-v3-r15-internal-amendment-manifest-v1",
        "stat": "sigma-v3-r15-stat-execution-manifest-v1",
    }
    missing: list[str] = []
    errors: list[str] = []
    sources = {"base" if name in {"wave1", "wave2", "wave3a"} else name for name in campaigns}
    for source, files in required.items():
        if source not in sources:
            continue
        interpreter = workspace / "venvs" / source / "bin" / "python"
        if not interpreter.is_file() or not os.access(interpreter, os.X_OK):
            missing.append(str(interpreter))
        else:
            try:
                probe = subprocess.run(
                    [
                        str(interpreter),
                        "-I",
                        "-c",
                        f"import sys; import {modules[source]}; assert sys.version_info[:2] == (3, 13), sys.version",
                    ],
                    cwd=workspace,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                if probe.returncode:
                    errors.append(
                        f"{source} Python 3.13/module probe failed: {probe.stderr.strip()}"
                    )
            except (OSError, subprocess.TimeoutExpired) as exc:
                errors.append(f"{source} interpreter probe failed: {exc}")
        commit = plan["sources"][source]["commit"]
        source_check = subprocess.run(
            ["git", "cat-file", "-e", f"{commit}^{{commit}}"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if source_check.returncode:
            errors.append(f"missing {source} source commit: {commit}")
        bundle = workspace / "bundles" / source
        for name in files:
            candidate = bundle / name
            if not candidate.is_file():
                missing.append(str(candidate))
        if source == "engineering":
            continue
        try:
            for name in files:
                _json_object(bundle / name)
            prepare_r141_configs(bundle / "configs", check=True)
            execution = _json_object(bundle / "execution-manifest.json")
            if (
                execution.get("schema") != schemas[source]
                or execution.get("confirmatory_unlocked") is not True
                or execution.get("source_commit") != commit
            ):
                raise ValueError("execution manifest schema/unlock/source mismatch")
            if execution.get("config_manifest_sha256") != sha256_file(
                bundle / "configs" / "config-manifest.json"
            ):
                raise ValueError("config manifest SHA-256 mismatch")
            if (
                execution.get("freeze_id")
                != _json_object(bundle / "configs" / "config-manifest.json")["freeze_id"]
            ):
                raise ValueError("execution/config freeze identity mismatch")
            wheels = list((bundle / "dist").glob("*.whl"))
            if len(wheels) != 1 or execution.get("artifact_sha256") != sha256_file(wheels[0]):
                raise ValueError("expected one wheel matching execution artifact SHA-256")
            _check_installed_wheel(interpreter, wheels[0], workspace)
            if source == "base":
                runtime = _json_object(bundle / "runtime-manifest.json")
                freeze = _json_object(bundle / "source-freeze.json")
                gate = _json_object(bundle / "freeze-gate.json")
                if (
                    runtime.get("schema") != "sigma-v3-r14-1-runtime-manifest-v1"
                    or freeze.get("schema") != "sigma-v3-r14-1-source-freeze-v1"
                    or runtime.get("source_commit") != commit
                    or freeze.get("source_commit") != commit
                    or runtime.get("source_freeze_sha256")
                    != sha256_file(bundle / "source-freeze.json")
                ):
                    raise ValueError("runtime/source-freeze identity mismatch")
                if (
                    gate.get("schema") != "sigma-v3-r14-1-freeze-gate-v1"
                    or gate.get("passed") is not True
                    or gate.get("source_commit") != commit
                    or gate.get("source_tree") != execution.get("source_tree")
                    or gate.get("freeze_id") != execution.get("freeze_id")
                ):
                    raise ValueError("frozen source gate schema/status/identity mismatch")
            else:
                pretag = _json_object(bundle / "pretag-validation.json")
                if pretag.get("confirmatory_unlocked") is not False or {
                    key: value for key, value in pretag.items() if key != "confirmatory_unlocked"
                } != {
                    key: value for key, value in execution.items() if key != "confirmatory_unlocked"
                }:
                    raise ValueError("pretag validation differs from final execution manifest")
            if source == "stat":
                tools_path = bundle / "tools-manifest.json"
                tools = _json_object(tools_path)
                if (
                    tools.get("schema") != "sigma-v3-r15-external-tools-v1"
                    or tools.get("status") != "ready"
                    or execution.get("external_tools_sha256") != sha256_file(tools_path)
                ):
                    raise ValueError("STAT tools manifest mismatch")
                binaries = {
                    "nist-sts": _nist_binary(workspace),
                    "practrand": bundle / "tools" / "practrand" / "RNG_test",
                }
                entries = tools.get("batteries")
                if (
                    not isinstance(entries, list)
                    or len(entries) != 2
                    or {entry["battery_id"] for entry in entries} != set(binaries)
                ):
                    raise ValueError("STAT battery coverage mismatch")
                for entry in entries:
                    validate_battery_manifest_entry_v3(entry)
                    binary = binaries[entry["battery_id"]]
                    if (
                        not binary.is_file()
                        or not os.access(binary, os.X_OK)
                        or entry.get("binary_sha256") != sha256_file(binary)
                    ):
                        raise ValueError(
                            f"STAT binary missing/not executable/hash mismatch: {binary}"
                        )
        except (
            OSError,
            UnicodeError,
            KeyError,
            TypeError,
            ValueError,
            subprocess.TimeoutExpired,
        ) as exc:
            errors.append(f"{source} bundle invalid: {exc}")
    result["workspace"] = str(workspace)
    result["missing"] = missing
    result["errors"] = errors
    result["passed"] = bool(result["passed"] and not missing and not errors)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("check", "run", "audit", "final"))
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--campaign", action="append", choices=CAMPAIGN_ORDER)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--stat-workers", type=int, default=1)
    args = parser.parse_args()
    root = _root()
    workspace = (args.workspace or _default_workspace(root)).resolve()
    plan = _load(root)
    if args.workers <= 0:
        parser.error("--workers must be positive")
    if not 1 <= args.stat_workers <= 4:
        parser.error("--stat-workers must be between 1 and 4")
    if args.command == "check":
        payload = check_local(root, workspace, plan, args.campaign or CAMPAIGN_ORDER)
    elif args.command == "run":
        selected = args.campaign or list(CAMPAIGN_ORDER)
        payload = run_campaigns(root, workspace, plan, selected, args.workers, args.stat_workers)
    elif args.command == "audit":
        selected = args.campaign or list(CAMPAIGN_ORDER)
        payload = {campaign: audit_campaign(root, workspace, campaign) for campaign in selected}
    else:
        payload = final_closure(root, workspace)
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 1 if args.command == "check" and payload.get("passed") is not True else 0


if __name__ == "__main__":
    raise SystemExit(main())
