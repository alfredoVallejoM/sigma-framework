"""STAT auditor regressions; synthetic evidence never uses confirmatory streams."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from experiments import r15_stat_dataset as dataset
from experiments.common import sha256_file
from experiments.r13_schema import ResourceBudget
from experiments.r15_data import RunKeyV3, atomic_write_record_v3, build_ledger_v3
from experiments.r15_stat_adapters import StreamIdentityV3, derive_stream_seed_v3
from experiments.r141_schema import ConfirmatoryRecordR141
from scripts.prepare_r141_confirmatory import prepare_r141_configs

NIST_REPORT = "RESULTS FOR THE UNIFORMITY OF P-VALUES AND THE PROPORTION OF PASSING SEQUENCES\n0.5 512/512 LinearComplexity\n"
NIST_CONSOLE = "Statistical Testing Complete!!!!!!!!!!!!"
PRACTRAND_OUTPUT = "PractRand version 0.95\nlength= 64 megabytes (2^26 bytes), time= 1.0 seconds\nno anomalies in 100 test result(s)\n"


def _fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, timeout: bool = False
) -> tuple[Path, Path, Path]:
    configs = tmp_path / "configs"
    prepare_r141_configs(configs)
    config = json.loads((configs / "stat-01.json").read_bytes())
    cell = config["cells"][0]
    key = RunKeyV3(dataset.R141_FREEZE_ID, "STAT-01", cell["cell_id"], 0)
    monkeypatch.setattr(dataset, "expected_stat_runkeys", lambda _: (key,))
    shard = tmp_path / "shards" / "one"
    log_root = shard / "logs" / key.cell_id
    log_root.mkdir(parents=True)
    identity = StreamIdentityV3(
        dataset.R141_FREEZE_ID,
        "SHA512",
        "counter",
        0,
        derive_stream_seed_v3(dataset.R141_FREEZE_ID, "SHA512", "counter", 0).hex(),
        dataset.TOTAL_BYTES,
        dataset.CHUNK_BYTES,
    )
    sidecar, nist, practrand = (
        log_root / ("00000000" + suffix)
        for suffix in ("-stream.json", "-nist.txt", "-practrand.txt")
    )
    sidecar.write_text(
        json.dumps(
            {
                "schema": "sigma-final-stat-stream-evidence-v1",
                "identity": asdict(identity),
                "hashes": {
                    "sha256": "0" * 64,
                    "chunk_sha256": ["1" * 64] * 64,
                    "total_bytes": dataset.TOTAL_BYTES,
                    "chunk_bytes": dataset.CHUNK_BYTES,
                },
                "commands": {
                    "nist-sts": ["/fixture/assess", "1048576"],
                    "practrand": [
                        "/fixture/RNG_test",
                        "stdin64",
                        "-tlmin",
                        "1MB",
                        "-tlmax",
                        "64MB",
                    ],
                },
            }
        )
    )
    nist.write_text(
        ("timeout" if timeout else NIST_CONSOLE)
        + "\n\n=== finalAnalysisReport ===\n"
        + ("" if timeout else NIST_REPORT)
    )
    practrand.write_text(PRACTRAND_OUTPUT)
    manifest = tmp_path / "execution-manifest.json"
    execution: dict[str, Any] = {
        "schema": "sigma-v3-r15-stat-execution-manifest-v1",
        "confirmatory_unlocked": True,
        "external_batteries": ["nist-sts", "practrand"],
        "source_commit": "a" * 40,
        "stat_config_sha256": sha256_file(configs / "stat-01.json"),
        "artifact_sha256": "b" * 64,
        "preregistration_sha256": "c" * 64,
        "dependency_lock_sha256": "d" * 64,
    }
    manifest.write_text(json.dumps(execution))
    metrics: dict[str, Any] = {
        "adjusted_anomaly_rate": None,
        "raw_anomaly_indicator": None if timeout else False,
        "nist_flagged_lines": 0,
        "practrand_fail_count": 0,
        "practrand_suspicious_count": 0,
        "nist_exit_code": -1 if timeout else 1,
        "practrand_exit_code": 0,
        "nist_completed": not timeout,
        "practrand_completed": True,
        "practrand_reported_bytes": dataset.TOTAL_BYTES,
        "stream_bytes": dataset.TOTAL_BYTES,
        "stream_chunk_count": 64,
        "stream_sha256": "0" * 64,
        "stream_hashes_sha256": sha256_file(sidecar),
        "nist_log_sha256": sha256_file(nist),
        "practrand_log_sha256": sha256_file(practrand),
    }
    record = ConfirmatoryRecordR141.create(
        campaign_id="confirmatory-v3-r141-stat",
        attack_id="STAT-01",
        claim_ids=tuple(config["claims"]),
        construction="SHA512",
        cell_id=key.cell_id,
        replicate_id=0,
        declared=ResourceBudget(**cell["budget"]),
        observed=ResourceBudget(**cell["budget"]),
        status="timeout" if timeout else "success",
        metrics=metrics,
        censor_reason=None,
        error_class=None,
        code_commit=execution["source_commit"],
        artifact_sha256=execution["artifact_sha256"],
        config_sha256=sha256_file(configs / "stat-01.json"),
        preregistration_sha256=execution["preregistration_sha256"],
        dependency_lock_sha256=execution["dependency_lock_sha256"],
        execution_manifest_sha256=sha256_file(manifest),
        host_id="fixture",
        platform_name="fixture",
        architecture="fixture",
        python_version="3.13",
        started_utc="2026-12-12T00:00:00+00:00",
        completed_utc="2026-12-12T00:00:01+00:00",
    )
    atomic_write_record_v3(shard, key, asdict(record))
    (shard / "shard-report.json").write_text(
        json.dumps(
            {
                "schema": "sigma-v3-r15-stat-shard-report-v1",
                "confirmatory": True,
                "selected_run_units": 1,
                "written_records": 1,
                "statuses": {record.status: 1},
                "ledger_root": build_ledger_v3(shard, [key])["root_sha256"],
            }
        )
    )
    return configs, manifest, shard


def test_stat_exact_cardinality(tmp_path: Path) -> None:
    prepare_r141_configs(tmp_path)
    keys = dataset.expected_stat_runkeys(tmp_path)
    assert len(keys) == len(set(keys)) == 1536


@pytest.mark.parametrize("timeout", [False, True])
def test_stat_merger_validates_records_without_run_key_and_missing_anomalies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, timeout: bool
) -> None:
    configs, manifest, shard = _fixture(tmp_path, monkeypatch, timeout=timeout)
    record, _ = dataset._load_record(next(shard.glob("raw/**/*.json")))
    assert "run_key" not in record
    result = dataset.audit_and_merge_stat(
        shards_root=shard.parent,
        config_root=configs,
        execution_manifest_path=manifest,
        output_root=tmp_path / "merged",
    )
    assert result["integrity_passed"] is True
    assert result["passed"] is not timeout
    if timeout:
        assert result["raw_anomaly_rates_by_cell"] == {}
        assert record["metrics"]["raw_anomaly_indicator"] is None
    else:
        assert result["raw_anomaly_rates_by_cell"] == {record["cell_id"]: 0.0}


@pytest.mark.parametrize("suffix", ["-nist.txt", "-practrand.txt", "-stream.json"])
def test_stat_merger_rejects_modified_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, suffix: str
) -> None:
    configs, manifest, shard = _fixture(tmp_path, monkeypatch)
    path = next(shard.glob("logs/**/*" + suffix))
    path.write_text(path.read_text() + "changed")
    with pytest.raises(ValueError, match="digest mismatch"):
        dataset.audit_and_merge_stat(
            shards_root=shard.parent,
            config_root=configs,
            execution_manifest_path=manifest,
            output_root=tmp_path / "merged",
        )


def test_stat_load_rejects_invalid_seed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, shard = _fixture(tmp_path, monkeypatch)
    path = next(shard.glob("raw/**/*.json"))
    record = json.loads(path.read_bytes())
    record["seed_hex"] = "0" * 64
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="seed"):
        dataset._load_record(path)


def test_stat_merger_rejects_modified_shard_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    configs, manifest, shard = _fixture(tmp_path, monkeypatch)
    path = shard / "shard-report.json"
    report = json.loads(path.read_bytes())
    report["ledger_root"] = "0" * 64
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="ledger mismatch"):
        dataset.audit_and_merge_stat(
            shards_root=shard.parent,
            config_root=configs,
            execution_manifest_path=manifest,
            output_root=tmp_path / "merged",
        )
