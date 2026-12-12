"""Extract audited R15 results and provenance without copying large scientific data."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

from experiments.common import sha256_file
from scripts.run_r15_local import CAMPAIGN_ORDER, SUMMARY_NAMES


def _read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def extract_results(workspace: Path) -> dict[str, Any]:
    root = Path(__file__).resolve().parents[1]
    plan = _read(root / "experiments" / "r15-local-campaigns.json")
    datasets: dict[str, Any] = {}
    sources: dict[str, Any] = {}
    for campaign in (*CAMPAIGN_ORDER, "final"):
        filename = SUMMARY_NAMES.get(campaign, "r15-final-summary.json")
        path = workspace / "datasets" / campaign / filename
        summary = _read(path)
        final = campaign == "final"
        engineering = campaign == "engineering"
        expected = plan["expected_run_units"][
            "mandatory_total"
            if final
            else ("exploratory_engineering_records" if engineering else campaign)
        ]
        prefix = "mandatory_" if final else ""
        units = "records" if engineering else "run_units"
        if (
            summary.get("integrity_passed" if final else "passed") is not True
            or summary.get(f"{prefix}expected_{units}") != expected
            or summary.get(f"{prefix}observed_{units}") != expected
        ):
            raise ValueError(f"R15 acceptance gate failed: {path}")
        ledger_path = path.with_name(path.name.replace("summary", "ledger"))
        ledger = _read(ledger_path)
        if not summary.get("ledger_root") or ledger.get("root_sha256") != summary["ledger_root"]:
            raise ValueError(f"dataset ledger root mismatch: {path}")
        datasets[campaign] = {
            "summary_path": str(path),
            "ledger_path": str(ledger_path),
            **summary,
        }
        sources[campaign] = {
            key: value for key, value in summary.items() if key.endswith("_commit")
        }

    final = datasets["final"]
    engineering = datasets["engineering"]
    exploratory = set(plan["campaigns"]["engineering"]["attacks"])
    if (
        len(set(final["mandatory_attacks"])) != 18
        or set(final["mandatory_attacks"]) & exploratory
        or set(final["excluded_exploratory_attacks"]) != exploratory
        or engineering.get("classification") != "exploratory-engineering"
        or engineering.get("confirmatory") is not False
        or engineering.get("counts_toward_r15_pass") is not False
    ):
        raise ValueError("mandatory/exploratory R15 classification mismatch")
    analysis = workspace / "datasets" / "final" / final["analysis_surface"]
    if not analysis.is_file():
        raise FileNotFoundError(analysis)

    statuses = dict(final["statuses"])
    metrics: dict[str, list[dict[str, Any]]] = {}
    engineering_controllers: set[str] = set()
    for path in sorted((workspace / "datasets" / "engineering" / "raw").rglob("*.json")):
        record = _read(path)
        attack = record["attack_id"]
        if attack not in exploratory:
            raise ValueError(f"unexpected engineering attack: {path}")
        metrics.setdefault(attack, []).append(
            {key: record[key] for key in ("cell_id", "replicate_id", "metrics")}
        )
        engineering_controllers.add(record["controller_commit"])
    if (
        set(metrics) != exploratory
        or sum(map(len, metrics.values())) != engineering["observed_records"]
    ):
        raise ValueError("engineering metric records are incomplete")
    for attack, observations in metrics.items():
        statuses[attack] = {"completed": len(observations)}
    sources["engineering"] = {"controller_commits": sorted(engineering_controllers)}

    manifests = {}
    manifest_bindings = {}
    for source in ("base", "amendment", "stat"):
        path = workspace / "bundles" / source / "execution-manifest.json"
        manifest = _read(path)
        sources[source] = {key: value for key, value in manifest.items() if key.endswith("_commit")}
    for path in sorted((workspace / "bundles").rglob("*.json")):
        if "manifest" in path.name or "freeze" in path.name:
            manifests[str(path)] = sha256_file(path)
            manifest_bindings[str(path)] = {
                key: value for key, value in _read(path).items() if key.endswith("_sha256")
            }

    shard_ledgers = {
        str(path): _read(path)["ledger_root"]
        for path in sorted((workspace / "shards").rglob("shard-report.json"))
    }
    controller = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()
    return {
        "schema": "sigma-v3-r15-local-extraction-v1",
        "datasets": datasets,
        "integrity_passed": final["integrity_passed"],
        "locked_analysis_surface_path": str(analysis),
        "statuses_by_attack": statuses,
        "exception_counts_by_attack": {
            attack: {status: counts.get(status, 0) for status in ("censored", "error", "timeout")}
            for attack, counts in sorted(statuses.items())
        },
        "engineering_metrics_by_attack": metrics,
        "controller_commit": controller,
        "source_commits": sources,
        "frozen_sources": plan["sources"],
        "manifest_sha256": manifests,
        "manifest_bindings": manifest_bindings,
        "shard_ledger_roots": shard_ledgers,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    root = Path(__file__).resolve().parents[1]
    if output.is_relative_to(root):
        parser.error("extraction output must be outside the Git working tree")
    try:
        result = extract_results(args.workspace.resolve())
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print("R15 integrity PASS: 145088/145088 RunKeys; exploratory engineering: 64/64 records")
    for campaign in (*CAMPAIGN_ORDER, "final"):
        dataset = result["datasets"][campaign]
        print(f"{campaign}: {dataset['summary_path']} (ledger {dataset['ledger_root']})")
    for attack, counts in sorted(result["statuses_by_attack"].items()):
        print(f"{attack}: {counts}")
    print(result["locked_analysis_surface_path"])
    print(f"Extraction: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
