"""Synthetic development cases only: no campaign or measured observations."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from experiments.figures import (
    aggregate,
    coverage,
    make_fixture,
    observations,
    primary_tests,
    report,
    search_survival,
)

PLAN = json.loads((Path(__file__).parents[2] / "experiments/plan.json").read_text())
SEED = bytes(range(32))


def _case(index: int, battery: str, section: str, data: dict, **parameters) -> dict:
    return {
        "block_id": f"synthetic-{index}",
        "battery": battery,
        "parameters": {"section": section, **parameters},
        "status": "completed",
        "data": data,
    }


def _fixture() -> tuple[list[dict], dict]:
    return make_fixture(contexts=1, candidates=16, primary_pairs=1)


def test_fixture_16_cases_exercises_all_observed_panels_without_acquisition() -> None:
    records, manifest = _fixture()
    before = copy.deepcopy(records)
    cov, valid, expected = coverage(records, manifest)
    points, windows, issues = observations(valid)
    assert len(records) == 16 and cov["exact_complete"] and not issues
    observed_panels = {(row["figure"], row["panel"]) for row in points}
    for spec in PLAN["figures"]:
        for panel in spec["panels"]:
            if spec["id"] != "F1" and panel not in ("generic search", "speedup"):
                assert (spec["id"], panel) in observed_panels
    tests = primary_tests(valid, expected, windows)
    assert len(tests) == 9 and all(row["status"] == "unavailable" for row in tests)
    assert all(row["p_value"] == row["p_holm"] == 1 for row in tests)
    assert records == before


def test_missing_duplicate_unexpected_and_parameter_drift_are_not_observations() -> None:
    records, manifest = _fixture()
    changed = copy.deepcopy(records[1:])
    changed.append(copy.deepcopy(changed[0]))
    changed[1]["parameters"]["pbits"] = 123
    changed.append({**records[0], "block_id": "unexpected"})
    cov, valid, _ = coverage(changed, manifest)
    assert cov["missing"] == ["synthetic-0-0"]
    assert cov["duplicates"] == ["synthetic-1-0"]
    assert cov["unexpected"] == ["unexpected"]
    assert "synthetic-2-0" in cov["invalid"]
    assert not cov["exact_complete"]
    assert not {"synthetic-0-0", "synthetic-1-0", "synthetic-2-0", "unexpected"} & {
        row["block_id"] for row in valid
    }


def test_whole_block_means_prevent_derived_observation_pseudoreplication() -> None:
    template = {
        "figure": "F4",
        "panel": "Hamming",
        "metric": "m",
        "series": "control",
        "units": "bits",
        "x_units": "condition",
        "x": 0,
        "sampling_unit": "base state",
        "dimensions": {"section": "D3"},
    }
    points = [{**template, "block_id": "a", "value": 0}] * 100 + [
        {**template, "block_id": "b", "value": 10}
    ]
    rows = aggregate(points, seed=SEED)
    assert rows[0]["estimate"] == 5
    assert rows[0]["clusters"] == 2
    assert rows[0]["cluster_sizes"] == [100, 1]
    assert rows[0]["bootstrap_replicates"] == 10000


def test_search_censoring_preserves_nonestimable_median_and_context_unit() -> None:
    row = _case(
        0,
        "W",
        "shared-tables",
        {
            "prepared": {"candidates": range(16)},
            "searches": [
                {
                    "series": "control",
                    "status": "no-match",
                    "evaluated_candidates": 16,
                    "permutation_index": index,
                }
                for index in range(16)
            ],
        },
    )
    result = search_survival([row], seed=SEED)[0]
    assert result["clusters"] == 1 and result["searches"] == 16
    assert result["censored"] == 16
    assert result["q50"] is None and result["intervals"]["q50"] == {"lower": None, "upper": None}
    assert result["rmst"] == 16


def test_primary_t1_selection_and_full_family_missing_policy() -> None:
    records, manifest = _fixture()
    source = records[1]
    rows = []
    for index in range(40):
        row = copy.deepcopy(source)
        row["block_id"] = str(index)
        row["data"]["cells"][0]["treatments"]["HistoryFeedback"]["visible_classes"] = {
            "collision_pairs": 100
        }
        row["data"]["cells"][0]["treatments"]["HiddenState"]["visible_classes"] = {
            "collision_pairs": 100
        }
        rows.append(row)
    manifest["blocks"] = [
        {"block_id": row["block_id"], "battery": "T", "parameters": row["parameters"]}
        for row in rows
    ]
    _, valid, expected = coverage(rows, manifest)
    tests = primary_tests(valid, expected, {})
    assert tests[0]["status"] == tests[1]["status"] == "available"
    assert tests[0]["favorable_blocks"] == 40
    assert tests[0]["family_size"] == 9
    assert all(row["status"] == "unavailable" for row in tests[2:])
    missing = primary_tests(valid[:-1], expected, {})
    assert missing[0]["status"] == "unavailable" and missing[0]["p_value"] == 1


def test_malformed_window_is_quarantined_without_repairing_data() -> None:
    records, _ = _fixture()
    row = records[3]
    row["data"]["tables"].pop("fixed/4/HiddenState")
    points, windows, issues = observations([row])
    assert not points and not windows and row["block_id"] in issues


@pytest.mark.parametrize(
    "corruption",
    [
        "missing_k",
        "construction",
        "h",
        "t",
        "indices",
        "binding",
        "missing_series",
        "series_value",
        "missing_search",
        "duplicate_search",
        "terminal",
        "candidate_count",
    ],
)
def test_frozen_window_geometry_and_all_search_identities_are_required(corruption: str) -> None:
    row = _fixture()[0][3]
    data = row["data"]
    table = data["tables"]["fixed/8/BindingOnly"]
    if corruption == "missing_k":
        table["k_values"] = (2,)
    elif corruption == "construction":
        table["construction"] = "HistoryFeedback"
    elif corruption == "h":
        table["widths"]["h"] = 4
    elif corruption == "t":
        table["t"] = 1
    elif corruption == "indices":
        table["indices"] -= 1
    elif corruption == "binding":
        table["binding"] = "derived"
    elif corruption == "missing_series":
        data["search_series"].pop("anchor-only")
    elif corruption == "series_value":
        data["search_series"]["anchor-only"] = [0] * 16
    elif corruption == "missing_search":
        data["searches"].pop()
    elif corruption == "duplicate_search":
        data["searches"][-1] = dict(data["searches"][0])
    elif corruption == "terminal":
        data["searches"][0]["status"] = "timeout"
    else:
        data["searches"][0]["evaluated_candidates"] = 17
    points, windows, issues = observations([row])
    assert not points and not windows and row["block_id"] in issues


def test_staggered_fixture_exercises_35_nearly_full_distinct_supports_per_suite() -> None:
    blocks = [
        {
            "block_id": f"cost-{index}",
            "battery": "D",
            "block": index,
            "parameters": {"section": "D1-D2", "size": 128, "corpus": "uniform"},
        }
        for index in range(40)
    ]
    rows, manifest = make_fixture(contexts=1, candidates=16, primary_pairs=40, blocks=blocks)
    all_supports = set()
    for suite in ("Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector"):
        supports = [
            tuple(
                row["block_id"]
                for row in rows
                if any(
                    point["index"] == index
                    for point in row["data"]["pairs"][suite]["derived_D2"][
                        "state_by_absolute_index"
                    ]
                )
            )
            for index in range(1, 36)
        ]
        assert len(set(supports)) == 35
        assert all(38 <= len(ids) <= 39 for ids in supports)
        all_supports.update(supports)
    assert len(all_supports) == 105
    geometry = manifest["synthetic_geometry"]
    assert geometry["D2_support"] == "staggered"
    assert geometry["D2_distinct_unit_sets"] == 106  # shared complete round0
    assert geometry["cost_projection_sufficient"] is False
    full, full_manifest = make_fixture(
        contexts=1, candidates=16, primary_pairs=40, blocks=blocks, support="full"
    )
    assert full_manifest["synthetic_geometry"]["D2_distinct_unit_sets"] == 1
    assert all(
        len(row["data"]["pairs"]["Sigma-Wide"]["derived_D2"]["state_by_absolute_index"]) == 36
        for row in full
    )
    with pytest.raises(ValueError, match="support"):
        make_fixture(contexts=1, candidates=16, primary_pairs=1, support="unknown")


def test_all_nine_primary_selectors_use_the_frozen_independent_units() -> None:
    originals, _manifest = _fixture()
    rows, expected, windows = [], {}, {}
    for section, source, count in (
        ("T1", originals[1], 40),
        ("shared-tables", originals[3], 40),
        ("D3", originals[5], 40),
        ("D1-D2", originals[4], 400),
    ):
        for index in range(count):
            row = (
                copy.deepcopy(source)
                if section != "shared-tables"
                else {
                    **source,
                    "data": {
                        "prepared": {
                            "candidates": tuple(range(4096)),
                            "anchors": [0] * 4096,
                            "xof16": [0] * 4096,
                        }
                    },
                }
            )
            row["block_id"] = f"{section}/{index}"
            rows.append(row)
            expected[row["block_id"]] = {"battery": row["battery"], "parameters": row["parameters"]}
            if section == "shared-tables":
                windows[row["block_id"]] = {
                    "candidate_count": 4096,
                    "anchor_pairs": 8386560,
                    "summaries": {
                        "fixed/8/BindingOnly/2": {"collision_pairs": 100},
                        "fixed/8/HistoryFeedback/2": {"collision_pairs": 1},
                        "derived/4/HistoryFeedback/2/anchor": {"collision_pairs": 1},
                        "derived/4/HistoryFeedback/3/anchor": {"collision_pairs": 1},
                    },
                }
    tests = primary_tests(rows, expected, windows)
    assert [row["hypothesis"] for row in tests] == [f"H{i}" for i in range(1, 10)]
    assert all(row["status"] == "available" for row in tests)
    assert [row["observed_blocks"] for row in tests] == [40] * 6 + [400] * 3
    assert all(row["family_size"] == 9 for row in tests)


def test_report_renders_all_seven_formats_and_three_tables(tmp_path: Path) -> None:
    from PIL import Image

    records, manifest = _fixture()
    result = report(records, manifest, tmp_path / "synthetic-report", plan=PLAN)
    output = Path(result["output"])
    for spec in PLAN["figures"]:
        stem = spec["id"] + "-" + spec["stem"]
        for extension in ("json", "csv", "svg", "pdf", "png"):
            assert (output / (stem + "." + extension)).stat().st_size > 0
        with Image.open(output / (stem + ".png")) as image:
            assert image.info["dpi"][0] == pytest.approx(300, abs=0.1)
        payload = json.loads((output / (stem + ".json")).read_text())
        assert "NOT OBSERVATIONS" in payload["label"]
        assert payload["bootstrap_replicates"] == 10000
    for index, name in enumerate(PLAN["tables"], 1):
        assert (output / f"T{index}-{name}.csv").exists()
        assert (output / f"T{index}-{name}.json").exists()
    speedups = [
        row
        for row in json.loads((output / "descriptives.json").read_text())
        if row["metric"] == "speedup"
    ]
    assert any(row["estimate"] == 2 for row in speedups)
    for name, metadata in result["artifacts"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == metadata["sha256"]
    assert json.loads((output / "provenance.json").read_text())["acquisition_pass_claimed"] is False
    repeated = report(records, manifest, tmp_path / "same-synthetic-report", plan=PLAN)
    for name in result["artifacts"]:
        if name.endswith((".svg", ".pdf", ".png")):
            assert result["artifacts"][name] == repeated["artifacts"][name]
    with pytest.raises(ValueError, match="immutable"):
        report(records, manifest, output, plan=PLAN)


def test_report_rejects_seed_or_plan_drift_before_writes(tmp_path: Path) -> None:
    records, manifest = _fixture()
    manifest["master_seed_hex"] = "00"
    with pytest.raises(ValueError, match="seed"):
        report(records, manifest, tmp_path / "bad-seed", plan=PLAN)
    assert not (tmp_path / "bad-seed").exists()
    manifest["master_seed_hex"] = SEED.hex()
    manifest["plan_hash"] = "wrong"
    with pytest.raises(ValueError, match="plan"):
        report(records, manifest, tmp_path / "bad-plan", plan=PLAN)
    assert not (tmp_path / "bad-plan").exists()
