from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from experiments import r15_stat_confirmatory as runner
from experiments import r15_stat_dataset as dataset
from experiments.common import sha256_file
from experiments.r15_stat_confirmatory import (
    _nist_flagged_lines,
    _practrand_counts,
    _selected_runs,
)
from experiments.r15_stat_dataset import (
    EXPECTED_STAT_RUN_UNITS,
    expected_stat_runkeys,
)
from experiments.r141_schema import config_from_dict_r141
from scripts import r15_stat_tooling_preflight as preflight
from scripts.prepare_r141_confirmatory import prepare_r141_configs


def test_stat_expected_runkeys_are_exact_and_unique(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    keys = expected_stat_runkeys(configs)
    assert len(keys) == EXPECTED_STAT_RUN_UNITS == 1_536
    assert len(keys) == len(set(keys))
    assert {key.attack_id for key in keys} == {"STAT-01"}


def test_stat_sharding_selects_three_streams_per_construction_shard(tmp_path: Path) -> None:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    config = config_from_dict_r141(
        json.loads((configs / "stat-01.json").read_text(encoding="utf-8"))
    )
    for shard in range(64):
        selected = _selected_runs(
            config,
            construction="SHA512",
            shard_index=shard,
            shard_count=64,
        )
        assert len(selected) == 3


def test_nist_flag_parser_counts_only_flagged_result_lines() -> None:
    report = """
    ------------------------------------------------------------------
    10 0 0 0 0 0 0 0 0 0 0.534146  510/512 Frequency
    0  0 0 0 0 0 0 0 0 0 0.000010 * 490/512 * Runs
    **********************
    """
    assert _nist_flagged_lines(report) == 1


def test_practrand_parser_separates_fail_and_suspicious() -> None:
    output = """
    [Low1/32]Gap R= +7.0 p = 1e-6 suspicious
    [Low4/32]BCFN R= +20 p = 1e-15 FAIL !!!
    another R= +6.3 p = 1e-5 VERY SUSPICIOUS
    ...and 50 test result(s) without anomalies
    """
    fail, suspicious = _practrand_counts(output)
    assert fail == 1
    assert suspicious == 2


NIST_CONSOLE = "Statistical Testing Complete!!!!!!!!!!!!"
NIST_REPORT = "RESULTS FOR THE UNIFORMITY OF P-VALUES AND THE PROPORTION OF PASSING SEQUENCES\n0.5 512/512 Frequency\n0.5 512/512 LinearComplexity\n"
PRACTRAND_OUTPUT = "PractRand version pre0.95\nlength= 64 megabytes (2^26 bytes), time= 1.0 seconds\n...and 100 test result(s) without anomalies\n"


def _execution(tmp_path: Path) -> tuple[Path, Path, Path]:
    nist, practrand = tmp_path / "assess", tmp_path / "RNG_test"
    nist.write_bytes(b"nist-fixture")
    practrand.write_bytes(b"practrand-fixture")
    manifest = tmp_path / "execution-manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "schema": "sigma-v3-r15-stat-execution-manifest-v1",
                "confirmatory_unlocked": True,
                "external_batteries": ["nist-sts", "practrand"],
                "freeze_id": dataset.R141_FREEZE_ID,
                "stat_config_sha256": sha256_file(tmp_path / "configs/stat-01.json"),
                "source_commit": "a" * 40,
                "artifact_sha256": "b" * 64,
                "preregistration_sha256": "c" * 64,
                "dependency_lock_sha256": "d" * 64,
                "tool_entries": [
                    {"battery_id": "nist-sts", "binary_sha256": sha256_file(nist)},
                    {"battery_id": "practrand", "binary_sha256": sha256_file(practrand)},
                ],
            }
        )
    )
    return manifest, nist, practrand


def _shard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, timeout: str | None = None
) -> tuple[Path, Path, Path]:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    manifest, nist, practrand = _execution(tmp_path)

    def write_stream(identity: Any, path: Path) -> dict[str, Any]:
        path.write_bytes(b"fixture")
        return {
            "sha256": "0" * 64,
            "chunk_sha256": ["1" * 64] * 64,
            "total_bytes": runner.TOTAL_BYTES,
            "chunk_bytes": runner.CHUNK_BYTES,
        }

    def run_nist(**kwargs: Any) -> tuple[int, str, str]:
        if timeout == "nist":
            raise subprocess.TimeoutExpired("assess", 1, output="partial-nist")
        return 1, NIST_CONSOLE, NIST_REPORT

    def run_practrand(**kwargs: Any) -> tuple[int, str]:
        if timeout == "practrand":
            raise subprocess.TimeoutExpired("RNG_test", 1, output="partial-practrand")
        return 0, PRACTRAND_OUTPUT

    monkeypatch.setattr(runner, "_write_stream", write_stream)
    monkeypatch.setattr(runner, "_run_nist", run_nist)
    monkeypatch.setattr(runner, "_run_practrand", run_practrand)
    shard = tmp_path / "shards" / "one"
    report = runner.run_stat_shard(
        config_path=configs / "stat-01.json",
        execution_manifest_path=manifest,
        nist_binary=nist,
        nist_root=tmp_path,
        practrand_binary=practrand,
        output_root=shard,
        shard_index=0,
        shard_count=192,
        construction="SHA512",
    )
    (shard / "shard-report.json").write_text(json.dumps(report))
    record_path = next(shard.glob("raw/**/*.json"))
    _, key = dataset._load_record(record_path)
    monkeypatch.setattr(dataset, "expected_stat_runkeys", lambda _: (key,))
    return configs, manifest, shard


@pytest.mark.parametrize(
    "code,console,report,expected",
    [
        (1, NIST_CONSOLE, NIST_REPORT, True),
        (0, NIST_CONSOLE, NIST_REPORT, True),
        (2, NIST_CONSOLE, NIST_REPORT, False),
        (1, "", NIST_REPORT, False),
        (1, NIST_CONSOLE, "", False),
        (0, NIST_CONSOLE, NIST_REPORT.split("LinearComplexity")[0], False),
    ],
)
def test_nist_exit_requires_completion_and_valid_final_report(
    code: int, console: str, report: str, expected: bool
) -> None:
    assert dataset._nist_completed(code, console, report) is expected


def test_practrand_requires_final_frozen_length() -> None:
    assert dataset._practrand_completed(0, PRACTRAND_OUTPUT)
    assert not dataset._practrand_completed(
        0, PRACTRAND_OUTPUT.replace("64 megabytes", "32 megabytes")
    )
    assert not dataset._practrand_completed(1, PRACTRAND_OUTPUT)
    early = PRACTRAND_OUTPUT.replace("64 megabytes (2^26", "1 megabyte (2^20")
    assert not dataset._practrand_completed(0, early)
    assert dataset._practrand_completed(0, early + "[Low1/64] FAIL !!!!!\n")
    assert dataset._practrand_reported_bytes(early) == 1024 * 1024


def test_nist_workers_have_isolated_output_directories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "templates").mkdir()
    (tmp_path / "experiments/AlgorithmTesting/Frequency").mkdir(parents=True)
    stale = tmp_path / "experiments/AlgorithmTesting/finalAnalysisReport.txt"
    stale.write_text("original")
    working_directories: list[Path] = []

    def run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        cwd = kwargs["cwd"]
        working_directories.append(cwd)
        assert cwd != tmp_path
        assert not (cwd / "experiments/AlgorithmTesting/finalAnalysisReport.txt").exists()
        (cwd / "experiments/AlgorithmTesting/finalAnalysisReport.txt").write_text(NIST_REPORT)
        return subprocess.CompletedProcess(args[0], 1, NIST_CONSOLE, "")

    monkeypatch.setattr(runner.subprocess, "run", run)
    with ThreadPoolExecutor(2) as pool:
        results = list(
            pool.map(
                lambda _: runner._run_nist(
                    binary=tmp_path / "assess",
                    tool_root=tmp_path,
                    stream_file=tmp_path / "stream.bin",
                    timeout_seconds=1,
                ),
                range(2),
            )
        )
    assert len(set(working_directories)) == 2
    assert all(result == (1, NIST_CONSOLE + "\n", NIST_REPORT) for result in results)
    assert stale.read_text() == "original"


def test_real_record_without_run_key_is_consumed_by_merger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configs, manifest, shard = _shard(tmp_path, monkeypatch)
    record_path = next(shard.glob("raw/**/*.json"))
    record, key = dataset._load_record(record_path)
    assert "run_key" not in record
    assert key.stable_id.endswith(":00000000")
    summary = dataset.audit_and_merge_stat(
        shards_root=shard.parent,
        config_root=configs,
        execution_manifest_path=manifest,
        output_root=tmp_path / "merged",
    )
    assert summary["passed"] is True
    assert summary["statuses"] == {"success": 1}
    assert len(list((tmp_path / "merged/logs").glob("**/*-stream.json"))) == 1


@pytest.mark.parametrize("battery", ["nist", "practrand"])
def test_timeout_is_missing_anomaly_and_keeps_other_battery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, battery: str
) -> None:
    configs, manifest, shard = _shard(tmp_path, monkeypatch, timeout=battery)
    record, _ = dataset._load_record(next(shard.glob("raw/**/*.json")))
    assert record["status"] == "timeout"
    assert record["metrics"]["raw_anomaly_indicator"] is None
    other = "nist" if battery == "practrand" else "practrand"
    assert record["metrics"][other + "_completed"] is True
    summary = dataset.audit_and_merge_stat(
        shards_root=shard.parent,
        config_root=configs,
        execution_manifest_path=manifest,
        output_root=tmp_path / "merged",
    )
    assert summary["passed"] is False
    assert summary["raw_anomaly_rates_by_cell"] == {}
    invalid = summary["invalid_streams_by_cell"]
    assert isinstance(invalid, dict) and sum(invalid.values()) == 1


@pytest.mark.parametrize(
    "target", ["-nist.txt", "-practrand.txt", "-stream.json", "shard-report.json"]
)
def test_merger_rejects_tampered_retained_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    configs, manifest, shard = _shard(tmp_path, monkeypatch)
    path = (
        shard / target if target == "shard-report.json" else next(shard.glob("logs/**/*" + target))
    )
    if target == "shard-report.json":
        value = json.loads(path.read_bytes())
        value["ledger_root"] = "0" * 64
        path.write_text(json.dumps(value))
    else:
        path.write_text(path.read_text() + "tampered")
    with pytest.raises(ValueError):
        dataset.audit_and_merge_stat(
            shards_root=shard.parent,
            config_root=configs,
            execution_manifest_path=manifest,
            output_root=tmp_path / "merged",
        )


def test_record_seed_and_internal_hash_are_validated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, shard = _shard(tmp_path, monkeypatch)
    path = next(shard.glob("raw/**/*.json"))
    record = json.loads(path.read_bytes())
    record["seed_hex"] = "0" * 64
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="seed"):
        dataset._load_record(path)


def test_preflight_only_allows_the_known_workflow_deletions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    nist, practrand = tmp_path / "assess", tmp_path / "RNG_test"
    nist.write_bytes(b"nist")
    practrand.write_bytes(b"practrand")
    wheel = tmp_path / "fixture.whl"
    wheel.write_bytes(b"fixture")
    tools = tmp_path / "tools.json"
    tools.write_text(
        json.dumps(
            {
                "schema": "sigma-v3-r15-external-tools-v1",
                "status": "ready",
                "batteries": [
                    {
                        "battery_id": battery,
                        "version": version,
                        "binary_sha256": sha256_file(binary),
                        "command": [binary.name],
                        "transport": "fixture",
                    }
                    for battery, version, binary in (
                        ("nist-sts", "2.1.2", nist),
                        ("practrand", "pre0.95", practrand),
                    )
                ],
            }
        )
    )
    source = "a" * 40
    removed = {".github/workflows/ci.yml", ".github/workflows/r15-internal-wave1.yml"}
    changed = (
        set(preflight.ALLOWED_STAT_TOOLING_PATHS) - {".github/workflows/r15-stat-confirmatory.yml"}
        | removed
    )

    def git(*args: str) -> str:
        if args[0] == "diff":
            return "\n".join(sorted(removed if "--diff-filter=D" in args else changed))
        if args == ("rev-parse", source + "^{commit}"):
            return source
        if args == ("rev-parse", preflight.BASE_SOURCE_COMMIT + "^{tree}"):
            return preflight.BASE_SOURCE_TREE
        return "b" * 40

    monkeypatch.setattr(preflight, "_git", git)
    monkeypatch.setattr(
        preflight,
        "_tag_target",
        lambda tag: preflight.BASE_SOURCE_COMMIT if tag == preflight.BASE_TAG else source,
    )
    result = preflight.build_stat_execution_manifest(
        source_commit=source,
        config_root=configs,
        artifact=wheel,
        tools_manifest=tools,
        nist_binary=nist,
        practrand_binary=practrand,
    )
    assert result["confirmatory_unlocked"] is True
    assert result["tag"] == "sigma-final-stat-tooling-20261212-v2"
    removed.remove(".github/workflows/ci.yml")
    with pytest.raises(RuntimeError, match="unexpected files"):
        preflight.build_stat_execution_manifest(
            source_commit=source,
            config_root=configs,
            artifact=wheel,
            tools_manifest=tools,
            nist_binary=nist,
            practrand_binary=practrand,
        )


def _resume(tmp_path: Path, manifest: Path, shard: Path) -> dict[str, object]:
    return runner.run_stat_shard(
        config_path=tmp_path / "configs/stat-01.json",
        execution_manifest_path=manifest,
        nist_binary=tmp_path / "assess",
        nist_root=tmp_path,
        practrand_binary=tmp_path / "RNG_test",
        output_root=shard,
        shard_index=0,
        shard_count=192,
        construction="SHA512",
        resume=True,
    )


def test_stat_resume_skips_only_fully_verified_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, manifest, shard = _shard(tmp_path, monkeypatch)
    before = {str(path): path.read_bytes() for path in shard.glob("raw/**/*.json")}

    def never_generate(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("a verified stream must not be generated or tested again")

    monkeypatch.setattr(runner, "_write_stream", never_generate)
    result = _resume(tmp_path, manifest, shard)
    assert result["resumed_records"] == 1
    assert before == {str(path): path.read_bytes() for path in shard.glob("raw/**/*.json")}


@pytest.mark.parametrize("invalid", ["timeout", "sidecar", "source"])
def test_stat_resume_rejects_failed_tampered_or_other_source_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid: str
) -> None:
    _, manifest, shard = _shard(
        tmp_path, monkeypatch, timeout="nist" if invalid == "timeout" else None
    )
    if invalid == "sidecar":
        path = next(shard.glob("logs/**/*-stream.json"))
        path.write_text(path.read_text() + "changed")
    elif invalid == "source":
        value = json.loads(manifest.read_bytes())
        value["source_commit"] = "e" * 40
        manifest.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        _resume(tmp_path, manifest, shard)


def test_stat_existing_record_requires_explicit_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, manifest, shard = _shard(tmp_path, monkeypatch)
    with pytest.raises(FileExistsError, match="explicit"):
        runner.run_stat_shard(
            config_path=tmp_path / "configs/stat-01.json",
            execution_manifest_path=manifest,
            nist_binary=tmp_path / "assess",
            nist_root=tmp_path,
            practrand_binary=tmp_path / "RNG_test",
            output_root=shard,
            shard_index=0,
            shard_count=192,
            construction="SHA512",
        )


def test_stat_resume_preserves_orphan_evidence_for_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, manifest, shard = _shard(tmp_path, monkeypatch)
    record_path = next(shard.glob("raw/**/*.json"))
    receipt_path = shard / "receipts" / record_path.relative_to(shard / "raw")
    record_path.unlink()
    receipt_path.unlink()
    evidence = next(shard.glob("logs/**/*-stream.json"))
    before = evidence.read_bytes()
    with pytest.raises(ValueError, match="orphan"):
        _resume(tmp_path, manifest, shard)
    assert evidence.read_bytes() == before
