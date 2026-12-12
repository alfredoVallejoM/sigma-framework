from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

import experiments.final_analysis as analysis
from experiments.r15_estimators import SimultaneousBandPointV3


def _cell(family: str, metric: str, replicates: int = 2) -> dict[str, Any]:
    return {
        "analysis": {
            "multiplicity_family": family,
            "primary_metric": metric,
            "simultaneous_band": "95% deterministic bootstrap max-deviation",
        },
        "replicates": replicates,
        "factors": {},
        "budget": {},
        "region": "estimable",
    }


def _rows(metric: str, values: list[float]) -> list[dict[str, Any]]:
    return [
        {"replicate_id": index, "status": "success", "metrics": {metric: value}}
        for index, value in enumerate(values)
    ]


def test_fixed_family_combines_attacks_in_stable_order_with_ten_thousand_draws(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metric = "plan_collision_rate"
    cells = {
        ("LAYOUT-04", "layout-04-000"): _cell("layout-history", metric),
        ("HIST-06", "hist-06-001"): _cell("layout-history", metric),
        ("HIST-06", "hist-06-000"): _cell("layout-history", metric),
    }
    records = {
        key: list(reversed(_rows(metric, [float(index), float(index + 2)])))
        for index, key in enumerate(sorted(cells))
    }
    calls = []

    def band(groups: Any, **kwargs: Any) -> tuple[SimultaneousBandPointV3, ...]:
        calls.append((groups, kwargs))
        return tuple(
            SimultaneousBandPointV3(x, sum(values) / len(values), -1.0, 5.0) for x, values in groups
        )

    monkeypatch.setattr(analysis, "simultaneous_mean_band_v3", band)
    result = analysis._r15_simultaneous_families(cells, records, "content-binding")
    assert len(result) == len(calls) == 1
    groups, kwargs = calls[0]
    assert groups == [(0.0, [0.0, 2.0]), (1.0, [1.0, 3.0]), (2.0, [2.0, 4.0])]
    assert kwargs == {
        "label": "content-binding/simultaneous/layout-history/plan_collision_rate",
        "replicates": 10_000,
        "level": 0.95,
    }
    family = result[0]
    assert family["applied"] is True
    assert family["cell_refs"] == [f"{attack}/{cell}" for attack, cell in sorted(cells)]
    assert [point["estimate"] for point in family["bands"]] == [1.0, 2.0, 3.0]
    assert all(point["lower"] == -1.0 and point["upper"] == 5.0 for point in family["bands"])


def test_constant_cells_have_exact_zero_radius_without_resampling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metric = "collision_pairs"
    cells = {
        ("BRANCH-05", f"branch-05-{index:03d}"): _cell("deep-fold", metric) for index in range(2)
    }
    records = {key: _rows(metric, [float(index)] * 2) for index, key in enumerate(cells)}

    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("a constant-within-cell bootstrap has exactly zero maximum deviation")

    monkeypatch.setattr(analysis, "simultaneous_mean_band_v3", unexpected)
    first = analysis._r15_simultaneous_families(cells, records, "fixed")
    second = analysis._r15_simultaneous_families(
        dict(reversed(list(cells.items()))), records, "fixed"
    )
    assert first == second
    assert first[0]["applied"] is True
    assert first[0]["degenerate_radius_zero"] is True
    assert first[0]["declared_methods"] == ["95% deterministic bootstrap max-deviation"]
    assert [point["estimate"] for point in first[0]["bands"]] == [0.0, 1.0]
    assert all(point["lower"] == point["estimate"] == point["upper"] for point in first[0]["bands"])


@pytest.mark.parametrize(
    "problem", ["cell", "replicate", "error", "timeout", "censored", "metric", "replicate-id"]
)
def test_partial_or_failed_cell_does_not_reduce_the_frozen_family(
    monkeypatch: pytest.MonkeyPatch, problem: str
) -> None:
    metric = "affected_branches"
    keys = [("BRANCH-06", f"branch-06-{index:03d}") for index in range(2)]
    cells = {key: _cell("deep-vector", metric) for key in keys}
    records = {key: _rows(metric, [1.0, 2.0]) for key in keys}
    if problem == "cell":
        records.pop(keys[1])
    elif problem == "replicate":
        records[keys[1]].pop()
    elif problem == "metric":
        records[keys[1]][0]["metrics"] = {}
    elif problem == "replicate-id":
        records[keys[1]][0]["replicate_id"] = 1
    else:
        records[keys[1]][0]["status"] = problem

    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("an incomplete fixed family must not be bootstrapped as a smaller family")

    monkeypatch.setattr(analysis, "simultaneous_mean_band_v3", unexpected)
    result = analysis._r15_simultaneous_families(cells, records, "fixed")[0]
    assert result["applied"] is False
    assert result["bands"] == []
    assert result["cell_refs"] == [f"{attack}/{cell}" for attack, cell in keys]
    assert result["unavailable_cell_refs"] == ["BRANCH-06/branch-06-001"]


@pytest.mark.parametrize(
    ("attack", "family", "metric", "declared", "reason"),
    [
        ("RED-03", "preimage", "queries", "95% deterministic bootstrap max-deviation", "Q50/RMST"),
        (
            "HIST-01",
            "history-crossing",
            "next_state_match_rate",
            "Holm across width/round cells",
            "null hypotheses",
        ),
        (
            "PARAM-01",
            "parameter-uniformity",
            "max_deviation",
            "simultaneous multinomial/Monte-Carlo 95%",
            "93 joint counts",
        ),
        (
            "PARAM-02",
            "parameter-correlation",
            "mutual_information",
            "Holm over candidate/persistent MI endpoints",
            "Holm is applied separately",
        ),
        (
            "STAT-01",
            "statistical-controls",
            "adjusted_anomaly_rate",
            "battery-family calibrated summary",
            "raw stream anomaly flags",
        ),
    ],
)
def test_unavailable_or_differently_implemented_method_remains_explicit(
    attack: str, family: str, metric: str, declared: str, reason: str
) -> None:
    cell = _cell(family, metric)
    cell["analysis"]["simultaneous_band"] = declared
    if attack == "RED-03":
        cell["factors"]["max_candidates"] = 10
    original = copy.deepcopy(cell)
    result = analysis._r15_simultaneous_families({(attack, "cell"): cell}, {}, "fixed")[0]
    assert result["applied"] is False
    assert result["declared_methods"] == [declared]
    assert reason in result["reason"]
    assert cell == original


def test_parameter_grinding_band_is_mean_of_within_replicate_ratios() -> None:
    cells = {
        ("PARAM-03", f"param-03-{index:03d}"): _cell("parameter-grinding", "net_work_ratio")
        for index in range(2)
    }
    records = {key: _rows("net_work_ratio", [0.5, 0.5]) for key in cells}
    result = analysis._r15_simultaneous_families(cells, records, "fixed")[0]
    assert result["applied"] is True
    assert "mean of within-replicate" in result["estimand"]
    assert "separate paired_work_ratio is a ratio of sums" in result["estimand"]


def test_r15_analysis_exposes_simultaneous_families_without_changing_primary_intervals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    metric = "full_collision_pairs"
    cells = {
        ("HIST-05", f"hist-05-{index:03d}"): _cell("history-truncation", metric)
        for index in range(2)
    }
    records = {key: _rows(metric, [3, 3]) for key in cells}
    monkeypatch.setattr(analysis, "_config_cells", lambda _: cells)
    monkeypatch.setattr(
        analysis,
        "_r15_load",
        lambda *_: (records, [], {"config_sha256": {"HIST-05": "f" * 64}}),
    )
    report = analysis.r15_analysis([], Path("unused-configs"))
    assert report["simultaneous_families"][0]["applied"] is True
    assert len(report["simultaneous_families"][0]["bands"]) == 2
    assert all(
        cell["metrics"][metric]["ci95"] == {"lower": 3.0, "upper": 3.0, "level": 0.95}
        for cell in report["cells"]
    )


def _survival_inputs(
    samples: list[tuple[list[int], list[bool]]], tau: int
) -> tuple[dict[Any, Any], dict[Any, Any], dict[Any, Any]]:
    cells, records, summaries = {}, {}, {}
    for index, (times, events) in enumerate(samples):
        key = ("RED-03", f"red-03-{index:03d}")
        cell = _cell("preimage", "queries", len(times))
        cell["factors"]["max_candidates"] = 10
        cell["region"] = "stress" if index else "estimable"
        cells[key] = cell
        records[key] = [
            {
                "replicate_id": replicate,
                "status": "success" if event else "censored",
                "metrics": {"queries": time, "censored": not event},
            }
            for replicate, (time, event) in enumerate(zip(times, events, strict=True))
        ]
        curve = analysis.kaplan_meier_v3(times, events)
        summaries[key] = {
            "survival": {
                "tau": tau,
                "q50": analysis.km_q50_v3(curve),
                "rmst": analysis.km_rmst_v3(curve, tau=tau),
            }
        }
    return cells, records, summaries


@pytest.mark.parametrize(
    ("times", "events", "tau", "expected"),
    [
        ([0, 2, 10, 10], [True, True, True, False], 5, 3.0),
        ([10, 10], [True, False], 10, 10.0),
        ([0, 0], [True, True], 5, 0.0),
    ],
)
def test_rmst_mean_identity_handles_administrative_censoring_ties_and_zero(
    monkeypatch: pytest.MonkeyPatch,
    times: list[int],
    events: list[bool],
    tau: int,
    expected: float,
) -> None:
    samples = [(times, events), ([10] * len(times), [False] * len(times))]
    cells, records, summaries = _survival_inputs(samples, tau)
    calls = []

    def band(groups: Any, **kwargs: Any) -> tuple[SimultaneousBandPointV3, ...]:
        calls.append((groups, kwargs))
        return tuple(
            SimultaneousBandPointV3(x, sum(values) / len(values), -1.0, 20.0)
            for x, values in groups
        )

    monkeypatch.setattr(analysis, "simultaneous_mean_band_v3", band)
    result = analysis._r15_survival_simultaneous_families(cells, records, summaries, "fixed")
    rmst, q50 = result
    assert rmst["applied"] is True
    assert rmst["bands"][0]["estimate"] == expected
    assert rmst["bands"][1]["estimate"] == tau
    assert all(point["tau"] == tau for point in rmst["bands"])
    assert rmst["region_scope"] == "all frozen cells, including stress"
    for groups, kwargs in calls:
        assert groups[0][1] == [float(min(time, tau)) for time in times]
        assert kwargs["replicates"] == 10_000
        assert kwargs["label"] == "fixed/simultaneous/preimage/queries/rmst"
    assert q50["applied"] is False
    assert q50["unavailable_cell_refs"] == ["RED-03/red-03-001"]
    assert len(q50["cell_refs"]) == 2


@pytest.mark.parametrize("problem", ["early-censor", "tau", "identity", "missing", "error"])
def test_invalid_rmst_conditions_do_not_produce_a_band(problem: str) -> None:
    cells, records, summaries = _survival_inputs(
        [([2, 10], [True, False]), ([10, 10], [False, False])], 5
    )
    key = ("RED-03", "red-03-000")
    if problem == "early-censor":
        records[key][1]["metrics"]["queries"] = 4
    elif problem == "tau":
        summaries[key]["survival"]["tau"] = 11
    elif problem == "identity":
        summaries[key]["survival"]["rmst"] += 1
    elif problem == "missing":
        records[key].pop()
    else:
        records[key][0]["status"] = "error"
    rmst, _ = analysis._r15_survival_simultaneous_families(cells, records, summaries, "fixed")
    assert rmst["applied"] is False
    assert rmst["bands"] == []
    assert rmst["unavailable_cell_refs"] == ["RED-03/red-03-000"]


def test_constant_fully_observed_q50_has_zero_radius_without_random_draws(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cells, records, summaries = _survival_inputs(
        [([0, 0], [True, True]), ([3, 3], [True, True])], 5
    )

    def unexpected(*args: Any, **kwargs: Any) -> None:
        pytest.fail("point-mass empirical distributions have exact zero bootstrap deviation")

    monkeypatch.setattr(analysis, "derived_random", unexpected)
    monkeypatch.setattr(analysis, "simultaneous_mean_band_v3", unexpected)
    _, q50 = analysis._r15_survival_simultaneous_families(cells, records, summaries, "fixed")
    assert q50["applied"] is True
    assert q50["radius"] == 0
    assert q50["finite"] is True
    assert q50["finite_draws"] == 10_000
    assert q50["non_estimable_draws"] == 0
    assert [point["estimate"] for point in q50["bands"]] == [0.0, 3.0]


@pytest.mark.parametrize(("draws", "finite_radius"), [(4, False), (100, True)])
def test_q50_non_estimable_draws_remain_in_the_maximum_deviation_distribution(
    monkeypatch: pytest.MonkeyPatch, draws: int, finite_radius: bool
) -> None:
    cells, records, summaries = _survival_inputs(
        [([1, 10], [True, False]), ([1, 10], [True, False])], 5
    )
    sequence = [0] * ((draws - 1) * 4) + [1, 1, 0, 0]

    class Draws:
        def __init__(self) -> None:
            self.consumed = 0

        def randrange(self, size: int) -> int:
            assert size == 2
            value = sequence[self.consumed]
            self.consumed += 1
            return value

    randomizer = Draws()

    def rng(*labels: str) -> Draws:
        assert labels == (
            "fixed/simultaneous/preimage/queries/q50",
            "q50-simultaneous-bootstrap",
        )
        return randomizer

    def mean_band(groups: Any, **kwargs: Any) -> tuple[SimultaneousBandPointV3, ...]:
        return tuple(
            SimultaneousBandPointV3(x, sum(values) / len(values), 0.0, 10.0) for x, values in groups
        )

    # Small deterministic unit draws exercise infinite-tail handling, rather than
    # acquiring observations or replacing the production 10,000-draw setting.
    monkeypatch.setattr(analysis, "BOOTSTRAP_REPLICATES", draws)
    monkeypatch.setattr(analysis, "derived_random", rng)
    monkeypatch.setattr(analysis, "simultaneous_mean_band_v3", mean_band)
    _, q50 = analysis._r15_survival_simultaneous_families(cells, records, summaries, "fixed")
    assert q50["applied"] is True
    assert q50["bootstrap_replicates"] == draws
    assert q50["non_estimable_draws"] == 1
    assert q50["finite_draws"] == draws - 1
    assert randomizer.consumed == draws * 4
    assert q50["finite"] is finite_radius
    assert q50["radius"] == (0.0 if finite_radius else None)
    assert all(point["lower"] == (1.0 if finite_radius else None) for point in q50["bands"])
    assert len(q50["cell_refs"]) == 2


@pytest.mark.parametrize("non_estimable", [20, 0])
def test_pointwise_q50_keeps_every_draw_with_the_exact_historical_rng(
    monkeypatch: pytest.MonkeyPatch, non_estimable: int
) -> None:
    times = [1, 10] if non_estimable else [1, 3]
    events = [True, False] if non_estimable else [True, True]
    sequence = [0, 0] * 80 + [1, 1] * 20 if non_estimable else [0, 0] * 50 + [1, 1] * 50

    class Draws:
        def __init__(self) -> None:
            self.consumed = 0

        def randrange(self, size: int) -> int:
            assert size == 2
            value = sequence[self.consumed]
            self.consumed += 1
            return value

    randomizer = Draws()

    def historical_rng(label: str) -> Draws:
        assert label == "fixture/survival/q50"
        return randomizer

    def frozen_rmst(*args: Any, **kwargs: Any) -> Any:
        assert kwargs["statistic"] == "rmst"
        assert kwargs["label"] == "fixture/survival/rmst"
        return analysis.IntervalV3(0.0, 10.0, 0.95)

    monkeypatch.setattr(analysis, "BOOTSTRAP_REPLICATES", 100)
    monkeypatch.setattr(analysis, "_r15_bootstrap_rng", historical_rng)
    monkeypatch.setattr(analysis, "bootstrap_survival_statistic_v3", frozen_rmst)
    rows = [
        {
            "status": "success" if event else "censored",
            "metrics": {"queries": time, "censored": not event},
        }
        for time, event in zip(times, events, strict=True)
    ]
    cell = {"analysis": {"primary_metric": "queries"}, "factors": {"max_candidates": 10}}
    result = analysis._r15_survival("RED-03", cell, rows, 5, "fixture/survival")
    bootstrap = result["q50_interval_bootstrap"]
    assert bootstrap["bootstrap_replicates"] == 100
    assert bootstrap["non_estimable_draws"] == non_estimable
    assert bootstrap["finite_draws"] == 100 - non_estimable
    assert bootstrap["rng"] == "experiments.r15_estimators._bootstrap_rng"
    assert bootstrap["bounds"] == {
        "lower": 1.0,
        "upper": None if non_estimable else 3.0,
        "level": 0.95,
    }
    assert result["q50_ci95"] == (None if non_estimable else bootstrap["bounds"])
    assert ("q50_interval_unavailable" in result) is bool(non_estimable)
    assert randomizer.consumed == 200
    assert result["rmst_ci95"] == {"lower": 0.0, "upper": 10.0, "level": 0.95}
    json.dumps(result, allow_nan=False)


@pytest.mark.parametrize("unknown", [10, 0])
def test_scaling_interval_keeps_unknown_slopes_and_the_frozen_rng_break_order(
    monkeypatch: pytest.MonkeyPatch, unknown: int
) -> None:
    cells = [
        analysis.ScalingCellV3(
            4.0, (1, 10) if unknown else (1, 3), (True, False) if unknown else (True, True)
        ),
        analysis.ScalingCellV3(6.0, (2, 6), (True, True)),
    ]
    sequence = (
        [0, 0, 0, 0] * 190 + [1, 1] * 10 if unknown else [0, 0, 0, 0] * 100 + [1, 1, 0, 0] * 100
    )

    class Draws:
        def __init__(self) -> None:
            self.consumed = 0

        def randrange(self, size: int) -> int:
            assert size == 2
            value = sequence[self.consumed]
            self.consumed += 1
            return value

    randomizer = Draws()

    def historical_rng(label: str) -> Draws:
        assert label == "fixture/scaling"
        return randomizer

    monkeypatch.setattr(analysis, "BOOTSTRAP_REPLICATES", 200)
    monkeypatch.setattr(analysis, "_r15_bootstrap_rng", historical_rng)
    result = analysis._r15_scaling_pointwise_interval(cells, "fixture/scaling")
    metadata = result["interval_bootstrap"]
    assert metadata["bootstrap_replicates"] == 200
    assert metadata["finite_draws"] == 200 - unknown
    assert metadata["non_estimable_draws"] == unknown
    assert randomizer.consumed == len(sequence)
    if unknown:
        # 95% estimable draws passed the historical >=80%/100-draw threshold,
        # but their conditional percentile is not an unconditional slope CI.
        assert metadata["finite_draws"] >= max(100, 0.8 * 200)
        assert result["ci95"] is None
        assert metadata["bounds"] == {"lower": None, "upper": None, "level": 0.95}
        assert "unknown slope" in result["interval_unavailable"]
    else:
        assert result["ci95"]["lower"] == pytest.approx(
            analysis.scaling_slope_v3([4.0, 6.0], [3.0, 2.0])
        )
        assert result["ci95"]["upper"] == 0.5
        assert result["ci95"]["level"] == 0.95
        assert "interval_unavailable" not in result
    json.dumps(result, allow_nan=False)
