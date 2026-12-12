from __future__ import annotations

import json
import subprocess
import sys
import venv
import zipfile
from concurrent.futures import ALL_COMPLETED, wait
from pathlib import Path
from typing import Any

import pytest

from experiments.common import sha256_file
from experiments.r15_data import RunKeyV3, atomic_write_record_v3, build_ledger_v3
from scripts import run_r15_local as driver
from scripts.prepare_r141_confirmatory import prepare_r141_configs
from scripts.run_r15_local import shard_complete, task_command, task_output_dir


def _write_shard(
    output: Path, keys: list[RunKeyV3] | None = None, status: str = "success"
) -> dict[str, Any]:
    keys = keys or [RunKeyV3("synthetic-driver-test", "PARAM-01", "synthetic-cell", 0)]
    for key in keys:
        atomic_write_record_v3(
            output,
            key,
            {
                "freeze_id": key.freeze_id,
                "attack_id": key.attack_id,
                "cell_id": key.cell_id,
                "replicate_id": key.replicate_id,
                "status": status,
                "error_class": "NameError" if status == "error" else None,
                "metrics": {"exception_message": "synthetic failure"} if status == "error" else {},
            },
        )
    report = {
        "schema": "sigma-v3-r15-internal-shard-report-v1",
        "attack_id": keys[0].attack_id,
        "shard_index": 0,
        "shard_count": 8,
        "factor_filters": {},
        "selected_run_units": len(keys),
        "written_records": len(keys),
        "statuses": {status: len(keys)},
        "ledger_root": build_ledger_v3(output, keys)["root_sha256"],
    }
    (output / "shard-report.json").write_text(json.dumps(report), encoding="utf-8")
    return report


def _prepare_task_shard(workspace: Path, status: str = "success") -> tuple[Path, list[RunKeyV3]]:
    prepare_r141_configs(workspace / "bundles/base/configs")
    keys = sorted(driver._expected_runkeys(workspace, _task()))
    output = task_output_dir(workspace, _task())
    _write_shard(output, keys, status)
    return output, keys


def _task() -> dict[str, Any]:
    return {
        "campaign": "wave1",
        "config": "param-01.json",
        "key": "param01",
        "phase": 1,
        "shard_index": 0,
        "shard_count": 8,
        "factors": [],
        "task_id": "wave1:1:param01:000/008",
    }


def _python(workspace: Path, source: str) -> None:
    path = workspace / "venvs" / source / "bin" / "python"
    path.parent.mkdir(parents=True)
    path.write_text("", encoding="utf-8")


def test_factor_sets_have_distinct_resumable_paths(tmp_path: Path) -> None:
    base = {
        "campaign": "amendment",
        "key": "red04",
        "phase": 1,
        "shard_index": 0,
    }
    first = task_output_dir(
        tmp_path,
        {**base, "factors": ["construction=r12", "policy=same-persistent"]},
    )
    second = task_output_dir(
        tmp_path,
        {**base, "factors": ["construction=r125", "policy=same-persistent"]},
    )
    assert first != second


def test_complete_shard_requires_report_raw_and_receipt(tmp_path: Path) -> None:
    output, _keys = _prepare_task_shard(tmp_path)
    assert shard_complete(output, _task())
    receipt = next((output / "receipts").rglob("*.json"))
    receipt.unlink()
    assert not shard_complete(output)


def test_internal_command_uses_frozen_bundle_and_interpreter(tmp_path: Path) -> None:
    _python(tmp_path, "base")
    task = {
        "campaign": "wave1",
        "config": "hist-01.json",
        "factors": ["mode=conditional-crossing"],
        "key": "hist01b",
        "phase": 1,
        "shard_index": 2,
        "shard_count": 8,
    }
    command = task_command(tmp_path, task, tmp_path / "output")
    assert command[0] == str(tmp_path / "venvs" / "base" / "bin" / "python")
    assert str(tmp_path / "bundles" / "base" / "execution-manifest.json") in command
    assert command[-2:] == ["--factor", "mode=conditional-crossing"]


def test_stat_command_is_single_construction_and_64_way_shard(tmp_path: Path) -> None:
    _python(tmp_path, "stat")
    binary = tmp_path / "bundles" / "stat" / "tools" / "nist" / "assess"
    binary.parent.mkdir(parents=True)
    binary.touch()
    task = {
        "campaign": "stat",
        "construction": "R12.5-vector",
        "key": "R12.5-vector",
        "phase": 1,
        "shard_index": 63,
        "shard_count": 64,
    }
    command = task_command(tmp_path, task, tmp_path / "output")
    assert command[command.index("--construction") + 1] == "R12.5-vector"
    assert command[command.index("--shard-count") + 1] == "64"
    assert command[command.index("--nist-binary") + 1] == str(binary)
    assert command[command.index("--nist-root") + 1] == str(binary.parent)


@pytest.mark.parametrize("value", [[], None, True, "not-json"])
def test_resume_rejects_non_object_reports(tmp_path: Path, value: object) -> None:
    (tmp_path / "shard-report.json").write_text(json.dumps(value), encoding="utf-8")
    assert not shard_complete(tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [
        ("written_records", True),
        ("selected_run_units", True),
        ("written_records", 2),
        ("selected_run_units", 2),
        ("ledger_root", "0" * 64),
        ("shard_index", True),
        ("statuses", {"success": True}),
    ],
)
def test_resume_rejects_inconsistent_report(tmp_path: Path, field: str, value: Any) -> None:
    report = _write_shard(tmp_path)
    report[field] = value
    (tmp_path / "shard-report.json").write_text(json.dumps(report), encoding="utf-8")
    assert not shard_complete(tmp_path)


@pytest.mark.parametrize(
    "target,value",
    [
        ("raw", "[]"),
        ("raw", "{}"),
        ("raw", "malformed"),
        ("receipts", "[]"),
        ("receipts", "{}"),
        ("receipts", "malformed"),
    ],
)
def test_resume_rejects_invalid_record_or_receipt(tmp_path: Path, target: str, value: str) -> None:
    _write_shard(tmp_path)
    next((tmp_path / target).rglob("*.json")).write_text(value, encoding="utf-8")
    assert not shard_complete(tmp_path)


def test_resume_verifies_record_hash_and_extra_receipts(tmp_path: Path) -> None:
    _write_shard(tmp_path)
    raw = next((tmp_path / "raw").rglob("*.json"))
    original = raw.read_bytes()
    raw.write_bytes(original + b" ")
    assert not shard_complete(tmp_path)
    raw.write_bytes(original)
    assert shard_complete(tmp_path)
    (tmp_path / "receipts" / "extra.json").write_text("{}", encoding="utf-8")
    assert not shard_complete(tmp_path)


@pytest.mark.parametrize(
    "changes", [{"shard_index": 1}, {"config": "param-03.json"}, {"factors": ["mode=other"]}]
)
def test_resume_requires_the_requested_shard_identity(
    tmp_path: Path, changes: dict[str, Any]
) -> None:
    output, _keys = _prepare_task_shard(tmp_path)
    assert shard_complete(output, _task())
    assert not shard_complete(output, {**_task(), **changes})


def test_run_task_keeps_completed_shard_and_archives_incomplete_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = _task()
    output, keys = _prepare_task_shard(tmp_path)
    monkeypatch.setattr(driver, "task_command", lambda *_args: ["synthetic-worker"])
    calls = []

    def run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        _write_shard(output, keys)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(driver.subprocess, "run", run)
    assert driver.run_task(tmp_path, tmp_path, task)["status"] == "skipped"
    assert not calls
    (output / "driver.log").write_text("original failure evidence", encoding="utf-8")
    (output / "partial-sidecar.json").write_text('{"preserve":true}', encoding="utf-8")
    original_raw = {
        path.relative_to(output): path.read_bytes() for path in (output / "raw").rglob("*.json")
    }
    next((output / "receipts").rglob("*.json")).unlink()
    assert driver.run_task(tmp_path, tmp_path, task)["status"] == "completed"
    assert len(calls) == 1
    archived = list((tmp_path / "failures").rglob("*.log"))
    assert len(archived) == 1
    assert archived[0].read_text(encoding="utf-8") == "original failure evidence"
    archive = archived[0].parent
    assert (archive / "partial-sidecar.json").read_text() == '{"preserve":true}'
    assert all((archive / path).read_bytes() == value for path, value in original_raw.items())


def test_stat_concurrency_defaults_to_one_and_requires_bounded_explicit_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = []
    monkeypatch.setattr(driver, "tasks", lambda _plan: [{"campaign": "stat", "phase": 0}])

    def run_phase(
        _root: Path, _workspace: Path, _tasks: list[dict[str, Any]], workers: int
    ) -> dict[str, int]:
        calls.append(workers)
        return {}

    monkeypatch.setattr(driver, "_run_phase", run_phase)
    driver.run_campaigns(tmp_path, tmp_path, {}, ["stat"], 4)
    driver.run_campaigns(tmp_path, tmp_path, {}, ["stat"], 4, stat_workers=4)
    assert calls == [1, 4]
    for invalid in (0, 5, True):
        with pytest.raises(ValueError, match="STAT workers"):
            driver.run_campaigns(tmp_path, tmp_path, {}, ["stat"], 4, stat_workers=invalid)


def test_stat_retry_keeps_partial_stream_evidence_for_runner_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = {**_task(), "campaign": "stat"}
    output = driver.task_output_dir(tmp_path, task)
    output.mkdir(parents=True)
    (output / "stream-sidecar.json").write_text("completed stream evidence")
    (output / "driver.log").write_text("first attempt")
    completed = False
    monkeypatch.setattr(driver, "shard_complete", lambda *_args: completed)
    monkeypatch.setattr(
        driver, "task_command", lambda *_args: ["synthetic-stat-runner", "--resume"]
    )

    def run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        nonlocal completed
        assert "--resume" in command
        assert (output / "stream-sidecar.json").read_text() == "completed stream evidence"
        completed = True
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(driver.subprocess, "run", run)
    assert driver.run_task(tmp_path, tmp_path, task)["status"] == "completed"
    logs = list((tmp_path / "failures" / "stat-driver-logs").glob("*.log"))
    assert len(logs) == 1 and logs[0].read_text() == "first attempt"


def test_phase_inspects_all_completed_futures_before_scheduling_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = []

    def run(_root: Path, _workspace: Path, task: dict[str, Any]) -> dict[str, Any]:
        started.append(task["ordinal"])
        if task["ordinal"] == 1:
            raise RuntimeError("synthetic failure")
        return {"status": "completed"}

    monkeypatch.setattr(driver, "run_task", run)
    monkeypatch.setattr(
        driver, "wait", lambda futures, **_kwargs: wait(futures, return_when=ALL_COMPLETED)
    )
    with pytest.raises(RuntimeError, match="synthetic failure"):
        driver._run_phase(tmp_path, tmp_path, [{"ordinal": index} for index in range(3)], 2)
    assert sorted(started) == [0, 1]


def test_check_requires_stat_bundle_and_cli_failure_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = json.loads(
        (Path(__file__).resolve().parents[2] / "experiments/r15-local-campaigns.json").read_text()
    )
    monkeypatch.setattr(driver, "validate", lambda *_args: {"passed": True})
    monkeypatch.setattr(
        driver.subprocess, "run", lambda command, **_kwargs: subprocess.CompletedProcess(command, 0)
    )
    checked = driver.check_local(tmp_path, tmp_path, plan, ("stat",))
    assert checked["passed"] is False
    assert str(tmp_path / "bundles/stat/execution-manifest.json") in checked["missing"]
    assert not any("bundles/base" in path for path in checked["missing"])
    monkeypatch.setattr(driver, "_root", lambda: tmp_path)
    monkeypatch.setattr(driver, "_load", lambda _root: plan)
    monkeypatch.setattr(
        sys, "argv", ["run_r15_local", "check", "--workspace", str(tmp_path), "--campaign", "stat"]
    )
    assert driver.main() == 1


def test_check_detects_tampered_stat_binary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plan = json.loads(
        (Path(__file__).resolve().parents[2] / "experiments/r15-local-campaigns.json").read_text()
    )
    bundle = tmp_path / "bundles/stat"
    prepare_r141_configs(bundle / "configs")
    interpreter = tmp_path / "venvs/stat/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("synthetic isolated interpreter", encoding="utf-8")
    interpreter.chmod(0o755)
    wheel = bundle / "dist/synthetic.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"synthetic wheel identity")
    batteries = []
    for battery, relative in [("nist-sts", "nist/assess"), ("practrand", "practrand/RNG_test")]:
        binary = bundle / "tools" / relative
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"synthetic tool identity")
        binary.chmod(0o755)
        batteries.append(
            {
                "battery_id": battery,
                "binary_sha256": sha256_file(binary),
                "version": "2.1.2" if battery == "nist-sts" else "pre0.95",
                "command": ["assess", "1048576"]
                if battery == "nist-sts"
                else ["RNG_test", "stdin64", "-tlmin", "1MB", "-tlmax", "64MB"],
                "transport": "binary-file; all-tests; defaults; 512-bitstreams"
                if battery == "nist-sts"
                else "stdin-pipe",
            }
        )
    tools_path = bundle / "tools-manifest.json"
    tools_path.write_text(
        json.dumps(
            {"schema": "sigma-v3-r15-external-tools-v1", "status": "ready", "batteries": batteries}
        ),
        encoding="utf-8",
    )
    execution = {
        "schema": "sigma-v3-r15-stat-execution-manifest-v1",
        "confirmatory_unlocked": True,
        "freeze_id": json.loads((bundle / "configs/config-manifest.json").read_text())["freeze_id"],
        "source_commit": plan["sources"]["stat"]["commit"],
        "artifact_sha256": sha256_file(wheel),
        "config_manifest_sha256": sha256_file(bundle / "configs/config-manifest.json"),
        "external_tools_sha256": sha256_file(tools_path),
    }
    (bundle / "execution-manifest.json").write_text(json.dumps(execution), encoding="utf-8")
    (bundle / "pretag-validation.json").write_text(
        json.dumps({**execution, "confirmatory_unlocked": False}), encoding="utf-8"
    )
    monkeypatch.setattr(driver, "validate", lambda *_args: {"passed": True})
    monkeypatch.setattr(
        driver.subprocess, "run", lambda command, **_kwargs: subprocess.CompletedProcess(command, 0)
    )
    assert driver.check_local(tmp_path, tmp_path, plan, ("stat",))["passed"] is True
    (bundle / "tools/nist/assess").write_bytes(b"tampered tool")
    result = driver.check_local(tmp_path, tmp_path, plan, ("stat",))
    assert result["passed"] is False
    assert any("hash mismatch" in message for message in result["errors"])


def test_audit_rebuilds_in_staging_and_keeps_previous_dataset_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[2]
    destination = tmp_path / "datasets/engineering"
    destination.mkdir(parents=True)
    (destination / "old-evidence.txt").write_text("preserve me", encoding="utf-8")
    fail = False

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        output = Path(command[command.index("--output") + 1])
        assert output != destination
        kwargs["stdout"].write(b"synthetic audit log\n")
        if fail:
            (output / "partial-evidence.txt").write_text("preserve failure", encoding="utf-8")
            return subprocess.CompletedProcess(command, 1)
        keys = [
            RunKeyV3("synthetic-driver-test", "PARAM-04", "synthetic-cell", index)
            for index in range(64)
        ]
        for key in keys:
            atomic_write_record_v3(
                output,
                key,
                {
                    "namespace": key.freeze_id,
                    "attack_id": key.attack_id,
                    "cell_id": key.cell_id,
                    "replicate_id": key.replicate_id,
                    "run_key": key.stable_id,
                },
            )
        ledger = build_ledger_v3(output, keys)
        (output / "engineering-ledger.json").write_text(json.dumps(ledger), encoding="utf-8")
        (output / "engineering-summary.json").write_text(
            json.dumps(
                {
                    "passed": True,
                    "expected_records": 64,
                    "observed_records": 64,
                    "confirmatory": False,
                    "counts_toward_r15_pass": False,
                    "ledger_root": ledger["root_sha256"],
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(driver.subprocess, "run", run)
    for _attempt in range(2):
        summary = driver.audit_campaign(root, tmp_path, "engineering")
        assert summary["passed"] is True
        assert (destination / "driver.log").read_bytes().endswith(b"synthetic audit log\n")
        for path in (destination / "receipts").rglob("*.json"):
            assert json.loads(path.read_text())["record_path"].startswith("raw/")
    assert len(list((tmp_path / "failures/datasets").iterdir())) == 2
    contents = (destination / "engineering-summary.json").read_bytes()
    fail = True
    with pytest.raises(RuntimeError, match=r"log=.*driver\.log"):
        driver.audit_campaign(root, tmp_path, "engineering")
    assert (destination / "engineering-summary.json").read_bytes() == contents
    incomplete = list((tmp_path / "datasets").glob(".engineering-audit-*"))
    assert len(incomplete) == 1
    assert (incomplete[0] / "partial-evidence.txt").is_file()
    assert (incomplete[0] / "driver.log").is_file()


def test_final_requires_integrity_gate_before_replacing_previous_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[2]
    destination = tmp_path / "datasets/final"
    destination.mkdir(parents=True)
    previous = destination / "previous-evidence.txt"
    previous.write_text("preserve me", encoding="utf-8")

    def run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[str]:
        output = Path(command[command.index("--output") + 1])
        (output / "r15-final-summary.json").write_text(
            json.dumps(
                {
                    "integrity_passed": False,
                    "mandatory_expected_run_units": 145088,
                    "mandatory_observed_run_units": 145088,
                }
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(driver.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="final integrity/cardinality gate failed"):
        driver.final_closure(root, tmp_path)
    assert previous.read_text(encoding="utf-8") == "preserve me"


@pytest.mark.parametrize("corruption", ["subset", "namespace"])
def test_resume_requires_exact_frozen_runkeys(tmp_path: Path, corruption: str) -> None:
    prepare_r141_configs(tmp_path / "bundles/base/configs")
    keys = sorted(driver._expected_runkeys(tmp_path, _task()))
    assert len(keys) == 8
    if corruption == "subset":
        keys = keys[:-1]
    else:
        keys = [
            RunKeyV3("synthetic-wrong-namespace", key.attack_id, key.cell_id, key.replicate_id)
            for key in keys
        ]
    output = task_output_dir(tmp_path, _task())
    _write_shard(output, keys)
    assert shard_complete(output)
    assert not shard_complete(output, _task())


def test_recorded_implementation_error_stops_resume_without_deleting_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, _keys = _prepare_task_shard(tmp_path, status="error")
    log = output / "driver.log"
    log.write_text("original worker log", encoding="utf-8")
    evidence = {path: path.read_bytes() for path in output.rglob("*") if path.is_file()}
    monkeypatch.setattr(
        driver, "task_command", lambda *_args: pytest.fail("must not launch another worker")
    )
    assert not shard_complete(output, _task())
    with pytest.raises(
        RuntimeError, match=r"recorded execution error NameError.*raw=.*driver\.log"
    ):
        driver.run_task(tmp_path, tmp_path, _task())
    assert {path: path.read_bytes() for path in output.rglob("*") if path.is_file()} == evidence


@pytest.mark.parametrize("status", ["censored", "timeout"])
def test_measured_censoring_and_timeout_remain_resumable(tmp_path: Path, status: str) -> None:
    output, _keys = _prepare_task_shard(tmp_path, status=status)
    assert shard_complete(output, _task())


def test_installed_wheel_check_compares_actual_package_bytes(tmp_path: Path) -> None:
    environment = tmp_path / "venv"
    venv.EnvBuilder(with_pip=False).create(environment)
    interpreter = environment / "bin/python"
    result = subprocess.run(
        [str(interpreter), "-I", "-c", "import site; print(site.getsitepackages()[0])"],
        check=True,
        capture_output=True,
        text=True,
    )
    site = Path(result.stdout.strip())
    package = site / "experiments"
    package.mkdir()
    (package / "__init__.py").write_bytes(b"")
    module = package / "r15_confirmatory_internal.py"
    module.write_bytes(b"FROZEN = True\n")
    metadata = site / "sigma_framework-0.0.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: sigma-framework\nVersion: 0.0.0\n", encoding="utf-8")
    wheel = tmp_path / "synthetic.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("experiments/__init__.py", b"")
        archive.writestr("experiments/r15_confirmatory_internal.py", module.read_bytes())
    driver._check_installed_wheel(interpreter, wheel, tmp_path)
    module.write_bytes(b"DIFFERENT_SOURCE = True\n")
    with pytest.raises(ValueError, match="installed file differs from frozen wheel"):
        driver._check_installed_wheel(interpreter, wheel, tmp_path)


@pytest.mark.parametrize(
    "field,value",
    [("passed", False), ("schema", "wrong-schema"), ("source_commit", "wrong-source")],
)
def test_check_requires_passing_freeze_gate_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: Any
) -> None:
    plan = json.loads(
        (Path(__file__).resolve().parents[2] / "experiments/r15-local-campaigns.json").read_text()
    )
    bundle = tmp_path / "bundles/base"
    prepare_r141_configs(bundle / "configs")
    interpreter = tmp_path / "venvs/base/bin/python"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("synthetic interpreter", encoding="utf-8")
    interpreter.chmod(0o755)
    wheel = bundle / "dist/synthetic.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"synthetic wheel identity")
    identity = {
        "source_commit": plan["sources"]["base"]["commit"],
        "source_tree": "synthetic-tree",
        "freeze_id": json.loads((bundle / "configs/config-manifest.json").read_text())["freeze_id"],
    }
    freeze_path = bundle / "source-freeze.json"
    freeze_path.write_text(
        json.dumps({**identity, "schema": "sigma-v3-r14-1-source-freeze-v1"}), encoding="utf-8"
    )
    execution = {
        **identity,
        "schema": "sigma-v3-r15-execution-manifest-v2",
        "confirmatory_unlocked": True,
        "artifact_sha256": sha256_file(wheel),
        "config_manifest_sha256": sha256_file(bundle / "configs/config-manifest.json"),
    }
    (bundle / "execution-manifest.json").write_text(json.dumps(execution), encoding="utf-8")
    runtime = {
        **identity,
        "schema": "sigma-v3-r14-1-runtime-manifest-v1",
        "source_freeze_sha256": sha256_file(freeze_path),
    }
    (bundle / "runtime-manifest.json").write_text(json.dumps(runtime), encoding="utf-8")
    gate_path = bundle / "freeze-gate.json"
    gate = {**identity, "schema": "sigma-v3-r14-1-freeze-gate-v1", "passed": True}
    gate_path.write_text(json.dumps(gate), encoding="utf-8")
    monkeypatch.setattr(driver, "validate", lambda *_args: {"passed": True})
    monkeypatch.setattr(
        driver.subprocess, "run", lambda command, **_kwargs: subprocess.CompletedProcess(command, 0)
    )
    assert driver.check_local(tmp_path, tmp_path, plan, ("wave1",))["passed"] is True
    gate[field] = value
    gate_path.write_text(json.dumps(gate), encoding="utf-8")
    checked = driver.check_local(tmp_path, tmp_path, plan, ("wave1",))
    assert checked["passed"] is False
    assert any("frozen source gate" in error for error in checked["errors"])
