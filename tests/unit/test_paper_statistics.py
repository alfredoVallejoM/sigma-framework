from __future__ import annotations

import hashlib
import math
from fractions import Fraction

import pytest
from scipy.stats import binomtest, hypergeom, ttest_1samp

from experiments.statistics import (
    adjust_primary_family,
    binomial_contrast,
    bootstrap_mean_interval,
    bootstrap_survival_interval,
    clopper_pearson_interval,
    cluster_mean_interval,
    cluster_mean_intervals,
    favorable_block,
    finite_second_preimage_survival,
    holm_adjust,
    kaplan_meier,
    km_q50,
    km_rmst,
    paired_bootstrap_ratio_interval,
    pareto_frontier,
    tost_contrast,
    zero_event_upper_bound,
)

SEED = bytes(range(32))


@pytest.mark.parametrize("units", [1, 3, 129, 256, 257, 400])
def test_batched_rejection_weights_and_rng_position_equal_scalar_oracle(units: int) -> None:
    import numpy as np

    from experiments.seeds import SeedStream
    from experiments.statistics import _resampling_weights

    scalar, batched = (
        SeedStream(SEED, "bootstrap", b"rejection-oracle"),
        SeedStream(SEED, "bootstrap", b"rejection-oracle"),
    )
    expected = np.zeros((17, units), dtype=np.float64)
    for row in expected:
        for _ in range(units):
            row[scalar.randbelow(units)] += 1
    actual = _resampling_weights(batched, units, 17)
    assert np.array_equal(actual, expected)
    assert batched.read(32) == scalar.read(32)


def test_shared_unit_bootstrap_matches_scalar_oracle_and_preserves_pairing() -> None:
    from experiments.seeds import canonical_json

    clusters = {"a": [0] * 100, "b": [2], "c": [10]}
    transformed = {key: [2 * value + 7 for value in values] for key, values in clusters.items()}
    result = cluster_mean_intervals({"x": clusters, "y": transformed}, seed=SEED, label="fixture")
    identity = hashlib.sha256(canonical_json(("a", "b", "c"))).hexdigest()
    scalar = bootstrap_mean_interval([0, 2, 10], seed=SEED, label="fixture/units/" + identity)
    assert result["x"]["interval"]["lower"] == pytest.approx(scalar.lower)
    assert result["x"]["interval"]["upper"] == pytest.approx(scalar.upper)
    assert result["x"]["estimate"] == 4
    assert result["x"]["cluster_sizes"] == [100, 1, 1]
    for bound in ("lower", "upper"):
        assert result["y"]["interval"][bound] == pytest.approx(
            2 * result["x"]["interval"][bound] + 7
        )
    assert (
        result["x"]["shared_resampling_unit_set_sha256"]
        == result["y"]["shared_resampling_unit_set_sha256"]
    )
    reordered = cluster_mean_intervals(
        {"y": dict(reversed(list(transformed.items()))), "x": clusters}, seed=SEED, label="fixture"
    )
    assert result == reordered


def test_shared_bootstrap_keeps_different_unit_sets_and_constant_cases_distinct() -> None:
    result = cluster_mean_intervals(
        {"x": {"a": [0], "b": [2]}, "y": {"a": [0], "c": [2]}, "constant": {"a": [7]}},
        seed=SEED,
        label="fixture",
    )
    assert (
        result["x"]["shared_resampling_unit_set_sha256"]
        != result["y"]["shared_resampling_unit_set_sha256"]
    )
    assert result["constant"]["interval"] == {"lower": 7, "upper": 7, "level": 0.95}


def _binomial_records(favorable: int) -> list[dict]:
    return [
        {
            "block_id": str(index),
            "status": "completed",
            "metrics": {"C_binding": 32640, "C_history": 16320 if index < favorable else 16321},
        }
        for index in range(40)
    ]


def _tost_records(differences: list[int]) -> list[dict]:
    return [
        {
            "block_id": str(index),
            "status": "completed",
            "metrics": {"sigma_changed_bits": 256 + value, "xof_changed_bits": 256},
        }
        for index, value in enumerate(differences)
    ]


def test_exact_intervals_include_zero_and_all_events() -> None:
    low = clopper_pearson_interval(0, 40)
    high = clopper_pearson_interval(40, 40)
    assert low.lower == 0
    assert low.upper == pytest.approx(1 - 0.025 ** (1 / 40))
    assert high.lower == pytest.approx(0.025 ** (1 / 40))
    assert high.upper == 1
    assert zero_event_upper_bound(40) == pytest.approx(1 - 0.01 ** (1 / 40))
    with pytest.raises(ValueError):
        clopper_pearson_interval(1, 0)
    with pytest.raises(ValueError):
        zero_event_upper_bound(True)


def test_km_ties_and_rmst_match_exact_area_without_imputed_median() -> None:
    curve = kaplan_meier([1, 1, 3], [True, False, True])
    assert curve[0].at_risk == 3
    assert curve[0].events == curve[0].censored == 1
    assert curve[0].survival == pytest.approx(2 / 3)
    assert km_q50(curve) == 3
    assert km_rmst(curve, tau=2) == pytest.approx(1 + 2 / 3)
    assert km_q50(kaplan_meier([1, 3], [False, False])) is None
    assert km_rmst(kaplan_meier([1, 3], [False, False]), tau=3) == 3
    with pytest.raises(ValueError):
        km_rmst(kaplan_meier([1], [False]), tau=2)


def test_q50_bootstrap_retains_every_non_estimable_draw() -> None:
    result = bootstrap_survival_interval(
        [1, 10], [True, False], statistic="q50", seed=SEED, label="q50", replicates=256
    )
    assert result["estimate"] == 1
    assert 0 < result["non_estimable_draws"] < 256
    assert result["interval"] is None
    assert result["bounds"] == {"lower": 1.0, "upper": None}
    absent = bootstrap_survival_interval(
        [1, 10], [False, False], statistic="q50", seed=SEED, label="absent"
    )
    assert absent["non_estimable_draws"] == absent["bootstrap_replicates"] == 10000
    assert absent["estimate"] is None
    assert absent["bounds"] == {"lower": None, "upper": None}
    rmst = bootstrap_survival_interval(
        [2, 2], [False, False], statistic="rmst", tau=2, seed=SEED, label="rmst", replicates=32
    )
    assert rmst["interval"] == {"lower": 2.0, "upper": 2.0, "level": 0.95}
    unsupported = bootstrap_survival_interval(
        [1, 10],
        [False, True],
        statistic="rmst",
        tau=5,
        seed=SEED,
        label="rmst-support",
        replicates=128,
    )
    assert unsupported["estimate"] == 5
    assert unsupported["non_estimable_draws"] > 0
    assert unsupported["interval"] is None


def test_cluster_bootstrap_weights_clusters_not_internal_observations() -> None:
    result = cluster_mean_interval([[0] * 100, [100]], seed=SEED, label="cluster", replicates=128)
    assert result["estimate"] == 50
    assert result["clusters"] == 2
    assert result["cluster_sizes"] == [100, 1]
    assert result["interval"] == {"lower": 0, "upper": 100, "level": 0.95}
    assert result == cluster_mean_interval(
        [[0] * 100, [100]], seed=SEED, label="cluster", replicates=128
    )
    constant = bootstrap_mean_interval([3, 3], seed=SEED, label="constant")
    assert constant.lower == constant.upper == 3


def test_paired_ratio_resamples_pairs_and_estimates_ratio_of_sums() -> None:
    interval = paired_bootstrap_ratio_interval(
        [2, 20], [1, 10], seed=SEED, label="ratio", replicates=128
    )
    assert interval.lower == interval.upper == 2
    with pytest.raises(ValueError):
        paired_bootstrap_ratio_interval([1], [0], seed=SEED, label="zero")


def test_integer_predicates_preserve_strict_and_unresolved_boundaries() -> None:
    assert favorable_block("H1", {"C_binding": 2, "C_history": 1})
    assert not favorable_block("H1", {"C_binding": 0, "C_history": 0})
    assert not favorable_block("H2", {"C_history": 0, "C_hidden": 0})
    assert favorable_block("H2", {"C_history": 1, "C_hidden": 2})
    assert favorable_block("H4", {"C_anchor": 2, "C_anchor_window": 1})
    assert not favorable_block("H5", {"C_anchor_xof": 1, "C_anchor_window": 2})
    assert favorable_block("H5", {"C_anchor_xof": 1, "C_anchor_window": 1})
    assert not favorable_block("H6", {"off_diagonal_changed_bits": 1536})
    assert favorable_block("H6", {"off_diagonal_changed_bits": 1537})


def test_binomial_critical_count_matches_integer_enumeration() -> None:
    result = binomial_contrast(
        "H1", _binomial_records(29), expected_blocks=[str(index) for index in range(40)]
    )
    exact = Fraction(sum(math.comb(40, k) for k in range(29, 41)), 2**40)
    assert result["status"] == "available"
    assert result["p_value"] == pytest.approx(float(exact))
    assert result["p_value"] == pytest.approx(0.003213288047845708)
    assert binomtest(28, 40, 0.5, alternative="greater").pvalue > 0.05 / 9
    assert result["p_value"] < 0.05 / 9


@pytest.mark.parametrize(
    "hypothesis,metrics",
    [
        ("H1", {"C_binding": 32641, "C_history": 0}),
        ("H1", {"C_binding": 1234, "C_history": 0}),
        ("H2", {"C_history": 32641, "C_hidden": 32641}),
        ("H3", {"C_binding": 8386561, "C_history": 0}),
        ("H4", {"C_anchor": 8386561, "C_anchor_window": 0}),
        ("H4", {"C_anchor": 1, "C_anchor_window": 2}),
        ("H5", {"C_anchor_xof": 8386561, "C_anchor_window": 0}),
    ],
)
def test_impossible_primary_counts_are_unavailable(hypothesis: str, metrics: dict) -> None:
    records = [
        {"block_id": str(index), "status": "completed", "metrics": metrics} for index in range(40)
    ]
    result = binomial_contrast(
        hypothesis, records, expected_blocks=[str(index) for index in range(40)]
    )
    assert result["status"] == "unavailable"
    assert result["p_value"] == 1


def test_zero_reference_remains_non_favorable_under_explicit_plan_rule() -> None:
    records = [
        {"block_id": str(index), "status": "completed", "metrics": {"C_binding": 0, "C_history": 0}}
        for index in range(40)
    ]
    result = binomial_contrast("H1", records, expected_blocks=[str(index) for index in range(40)])
    assert result["status"] == "available"
    assert result["favorable_blocks"] == 0
    assert result["p_value"] == 1


@pytest.mark.parametrize("mutation", ["missing", "duplicate", "timeout", "bad-metric"])
def test_incomplete_or_invalid_primary_blocks_are_unavailable(mutation: str) -> None:
    records = _binomial_records(40)
    if mutation == "missing":
        records.pop()
    elif mutation == "duplicate":
        records[-1] = records[0]
    elif mutation == "timeout":
        records[-1]["status"] = "timeout"
    else:
        records[-1]["metrics"] = {"C_binding": 0, "C_history": -1}
    result = binomial_contrast("H1", records, expected_blocks=[str(index) for index in range(40)])
    assert result["status"] == "unavailable"
    assert result["p_value"] == 1


def test_tost_matches_two_independent_scipy_t_tests() -> None:
    differences = [-18, 18] * 200
    result = tost_contrast(
        "H7", _tost_records(differences), expected_blocks=[str(index) for index in range(400)]
    )
    assert result["p_left"] == pytest.approx(
        ttest_1samp(differences, -4, alternative="greater").pvalue
    )
    assert result["p_right"] == pytest.approx(
        ttest_1samp(differences, 4, alternative="less").pvalue
    )
    assert result["p_value"] == max(result["p_left"], result["p_right"])
    assert result["p_value"] < 0.05 / 9


@pytest.mark.parametrize("difference,p_value", [(-4, 1), (-3, 0), (0, 0), (3, 0), (4, 1), (10, 1)])
def test_tost_zero_variance_has_strict_margins(difference: int, p_value: int) -> None:
    result = tost_contrast(
        "H9",
        _tost_records([difference] * 400),
        expected_blocks=[str(index) for index in range(400)],
    )
    assert result["zero_variance"]
    assert result["p_value"] == p_value


def test_tost_missing_pairs_and_opposite_effect_are_not_equivalence() -> None:
    records = _tost_records([20] * 399)
    missing = tost_contrast("H8", records, expected_blocks=[str(index) for index in range(400)])
    assert missing["status"] == "unavailable"
    assert missing["p_value"] == 1
    opposite = tost_contrast(
        "H8", _tost_records([19, 21] * 200), expected_blocks=[str(index) for index in range(400)]
    )
    assert opposite["p_value"] > 0.99


def test_holm_keeps_all_nine_and_does_not_treat_missing_as_null_evidence() -> None:
    adjusted = adjust_primary_family({"H1": {"status": "available", "p_value": 0.006}})
    assert len(adjusted) == 9
    assert adjusted["H1"]["p_holm"] == pytest.approx(0.054)
    assert not adjusted["H1"]["reject"]
    assert adjusted["H2"]["status"] == "unavailable"
    assert adjusted["H2"]["p_holm"] == 1
    assert holm_adjust([0.03, 0.001, 0.02]) == pytest.approx((0.04, 0.003, 0.04))


def test_finite_survival_matches_hypergeometric_mixture() -> None:
    values = (0, 0, 1, 2)
    for q in range(4):
        independent = 0.5 * hypergeom.pmf(0, 3, 1, q) + 0.5 * hypergeom.pmf(0, 3, 0, q)
        assert float(finite_second_preimage_survival(values, q)) == pytest.approx(independent)


def test_pareto_preserves_ties_and_incomparable_points_without_scoring() -> None:
    assert pareto_frontier([(1, 5, 2), (1, 5, 2), (2, 6, 3), (3, 1, 2)]) == ((1, 5, 2), (3, 1, 2))
    with pytest.raises(ValueError):
        pareto_frontier([(1, -1, 3)])
