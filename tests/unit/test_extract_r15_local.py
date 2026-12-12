from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

import pytest

from scripts.extract_r15_local import extract_results
from scripts.run_r15_local import CAMPAIGN_ORDER, SUMMARY_NAMES

ROOT = Path(__file__).resolve().parents[2]
SUPERVISOR = ROOT / "scripts" / "run_r15_supervisor.sh"


def _write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    plan = json.loads((ROOT / "experiments" / "r15-local-campaigns.json").read_text())
    attacks = ["RED-02", *(f"ATTACK-{index}" for index in range(17))]
    for campaign in (*CAMPAIGN_ORDER, "final"):
        final = campaign == "final"
        engineering = campaign == "engineering"
        expected = plan["expected_run_units"][
            "mandatory_total"
            if final
            else ("exploratory_engineering_records" if engineering else campaign)
        ]
        prefix = "mandatory_" if final else ""
        units = "records" if engineering else "run_units"
        summary = {
            "integrity_passed" if final else "passed": True,
            f"{prefix}expected_{units}": expected,
            f"{prefix}observed_{units}": expected,
            "ledger_root": "a" * 64,
        }
        if final:
            summary.update(
                mandatory_attacks=attacks,
                excluded_exploratory_attacks=["PARAM-04", "PARAM-05", "PARAM-06"],
                analysis_surface="r15-locked-analysis-surface.json",
                statuses={"RED-02": {"success": 4, "censored": 12, "error": 1, "timeout": 2}},
            )
        if engineering:
            summary.update(
                classification="exploratory-engineering",
                confirmatory=False,
                counts_toward_r15_pass=False,
            )
        path = (
            tmp_path / "datasets" / campaign / SUMMARY_NAMES.get(campaign, "r15-final-summary.json")
        )
        _write(path, summary)
        _write(path.with_name(path.name.replace("summary", "ledger")), {"root_sha256": "a" * 64})
    _write(tmp_path / "datasets" / "final" / "r15-locked-analysis-surface.json", {})
    for attack, count in (("PARAM-04", 16), ("PARAM-05", 32), ("PARAM-06", 16)):
        for replicate in range(count):
            _write(
                tmp_path / "datasets" / "engineering" / "raw" / attack / f"{replicate}.json",
                {
                    "attack_id": attack,
                    "cell_id": "synthetic",
                    "replicate_id": replicate,
                    "controller_commit": "e" * 40,
                    "metrics": {"synthetic_metric": replicate},
                },
            )
    for source in ("base", "amendment", "stat"):
        _write(
            tmp_path / "bundles" / source / "execution-manifest.json", {"source_commit": "b" * 40}
        )
    _write(tmp_path / "shards" / "wave1" / "shard-report.json", {"ledger_root": "c" * 64})
    return tmp_path


def test_extraction_preserves_acceptance_results_metrics_and_provenance(workspace: Path) -> None:
    result = extract_results(workspace)
    assert result["integrity_passed"] is True
    assert len(result["datasets"]) == 7
    assert result["datasets"]["final"]["mandatory_observed_run_units"] == 145_088
    assert result["exception_counts_by_attack"]["RED-02"] == {
        "censored": 12,
        "error": 1,
        "timeout": 2,
    }
    assert result["statuses_by_attack"]["PARAM-05"] == {"completed": 32}
    assert result["engineering_metrics_by_attack"]["PARAM-04"][1]["metrics"] == {
        "synthetic_metric": 1
    }
    assert result["source_commits"]["base"]["source_commit"] == "b" * 40
    assert len(result["controller_commit"]) == 40
    assert len(result["manifest_sha256"]) == 3
    assert set(result["shard_ledger_roots"].values()) == {"c" * 64}


@pytest.mark.parametrize("mutation", ("integrity", "count", "classification", "ledger", "metrics"))
def test_extraction_rejects_incomplete_or_misclassified_results(
    workspace: Path, mutation: str
) -> None:
    if mutation == "metrics":
        next((workspace / "datasets" / "engineering" / "raw").rglob("*.json")).unlink()
    else:
        campaign = "engineering" if mutation == "classification" else "final"
        filename = SUMMARY_NAMES.get(campaign, "r15-final-summary.json")
        path = workspace / "datasets" / campaign / filename
        summary = json.loads(path.read_text())
        key, value = {
            "integrity": ("integrity_passed", False),
            "count": ("mandatory_observed_run_units", 145_087),
            "classification": ("counts_toward_r15_pass", True),
            "ledger": ("ledger_root", "d" * 64),
        }[mutation]
        summary[key] = value
        _write(path, summary)
    with pytest.raises(ValueError):
        extract_results(workspace)


def test_extraction_cli_writes_outside_git_and_prints_required_paths(workspace: Path) -> None:
    output = workspace / "r15-extraction.json"
    command = [
        sys.executable,
        "-m",
        "scripts.extract_r15_local",
        "--workspace",
        str(workspace),
        "--output",
    ]
    result = subprocess.run(
        [*command, str(output)], cwd=ROOT, capture_output=True, text=True, check=True
    )
    assert json.loads(output.read_text())["integrity_passed"] is True
    for filename in (
        "r15-final-summary.json",
        "r15-locked-analysis-surface.json",
        "engineering-summary.json",
    ):
        assert filename in result.stdout
    rejected = subprocess.run(
        [*command, str(ROOT / "extraction.json")], cwd=ROOT, capture_output=True, text=True
    )
    assert rejected.returncode != 0
    assert "outside the Git working tree" in rejected.stderr


def _fake_python(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    path = tmp_path / "fake-python"
    path.write_text(
        f"#!{sys.executable}\n"
        "import json, os, signal, subprocess, sys\n"
        "from pathlib import Path\n"
        "with Path(os.environ['CALL_LOG']).open('a') as log: log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if os.environ.get('HOLD'):\n"
        "    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
        "    def stop(*args):\n"
        "        child.wait(timeout=3)\n"
        "        sys.exit(143)\n"
        "    signal.signal(signal.SIGTERM, stop)\n"
        "    Path(os.environ['CHILD_PID']).write_text(str(child.pid))\n"
        "    child.wait()\n"
        "if 'run' in sys.argv and '--campaign' in sys.argv and sys.argv[sys.argv.index('--campaign')+1] == os.environ.get('FAIL_CAMPAIGN'): sys.exit(7)\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    env = {
        **os.environ,
        "PYTHON_BIN": str(path),
        "R15_WORKERS": "3",
        "CALL_LOG": str(tmp_path / "calls.jsonl"),
        "CHILD_PID": str(tmp_path / "child.pid"),
    }
    return tmp_path / "data", env


def test_supervisor_runs_every_campaign_audit_and_extraction_in_order(tmp_path: Path) -> None:
    workspace, env = _fake_python(tmp_path)
    subprocess.run(["bash", str(SUPERVISOR), str(workspace)], env=env, check=True)
    calls = [json.loads(line) for line in Path(env["CALL_LOG"]).read_text().splitlines()]
    assert calls[0][2] == "check"
    for index, campaign in enumerate(CAMPAIGN_ORDER):
        check, run, audit = calls[index * 3 : index * 3 + 3]
        assert check[2] == "check"
        assert check[check.index("--campaign") + 1] == campaign
        assert run[2] == "run" and audit[2] == "audit"
        assert run[run.index("--campaign") + 1] == campaign
        assert audit[audit.index("--campaign") + 1] == campaign
        assert run[run.index("--workers") + 1] == ("1" if campaign == "stat" else "3")
    assert calls[-2][2] == "final"
    assert calls[-1][1] == "scripts.extract_r15_local"
    assert (workspace / "r15-supervisor.state").read_text().strip() == "supervisor-exit=0"


def test_supervisor_stops_after_campaign_failure(tmp_path: Path) -> None:
    workspace, env = _fake_python(tmp_path)
    result = subprocess.run(
        ["bash", str(SUPERVISOR), str(workspace)], env={**env, "FAIL_CAMPAIGN": "wave2"}
    )
    assert result.returncode == 7
    calls = [json.loads(line) for line in Path(env["CALL_LOG"]).read_text().splitlines()]
    assert calls[-1][calls[-1].index("--campaign") + 1] == "wave2"
    assert calls[-1][2] == "run"


def test_supervisor_termination_stops_the_campaign_process_group(tmp_path: Path) -> None:
    workspace, env = _fake_python(tmp_path)
    process = subprocess.Popen(["bash", str(SUPERVISOR), str(workspace)], env={**env, "HOLD": "1"})
    pid_file = Path(env["CHILD_PID"])
    try:
        deadline = time.monotonic() + 5
        while not pid_file.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        assert pid_file.exists()
        child_pid = int(pid_file.read_text())
        process.terminate()
        assert process.wait(timeout=5) == 143
        with pytest.raises(ProcessLookupError):
            os.kill(child_pid, 0)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        if pid_file.exists():
            with suppress(ProcessLookupError):
                os.kill(int(pid_file.read_text()), signal.SIGKILL)


def test_supervisor_selected_campaigns_preserve_order_and_leave_final_pending(
    tmp_path: Path,
) -> None:
    workspace, env = _fake_python(tmp_path)
    subprocess.run(
        ["bash", str(SUPERVISOR), str(workspace), "engineering", "wave1"], env=env, check=True
    )
    calls = [json.loads(line) for line in Path(env["CALL_LOG"]).read_text().splitlines()]
    assert len(calls) == 6
    assert calls[0][calls[0].index("--campaign") + 1] == "wave1"
    assert calls[-1][calls[-1].index("--campaign") + 1] == "engineering"
    assert "final-pending" in (workspace / "r15-supervisor.log").read_text()


@pytest.mark.parametrize("campaigns", (("unknown",), ("wave1", "wave1")))
def test_supervisor_rejects_invalid_selection(tmp_path: Path, campaigns: tuple[str, ...]) -> None:
    workspace, env = _fake_python(tmp_path)
    result = subprocess.run(["bash", str(SUPERVISOR), str(workspace), *campaigns], env=env)
    assert result.returncode == 2
    assert not Path(env["CALL_LOG"]).exists()
