"""Paper estimators, extracted from the validated historical implementations.

No historical records, configurations or runners are imported. Independent
blocks are the sampling units. Primary inputs are selected-cell records with
``block_id``, terminal ``status`` and ``metrics``; their expected identities are
explicit. Missing blocks never become scientific negative observations.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from statistics import fmean, stdev
from typing import Any, Literal

from .seeds import SeedStream, canonical_json
from .windows import finite_second_preimage_survival as finite_second_preimage_survival

BOOTSTRAP_REPLICATES = 10_000
PRIMARY_IDS = tuple(f"H{index}" for index in range(1, 10))


@dataclass(frozen=True)
class Interval:
    lower: float
    upper: float
    level: float


@dataclass(frozen=True)
class SurvivalPoint:
    time: int
    at_risk: int
    events: int
    censored: int
    survival: float


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("counts must be nonnegative integers")
    return value


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("observations must be finite numbers")
    return float(value)


def _level(level: float) -> None:
    if not 0 < level < 1:
        raise ValueError("confidence level must be in (0,1)")


def clopper_pearson_interval(successes: int, trials: int, *, level: float = 0.95) -> Interval:
    """Two-sided exact binomial interval; trials are independent units."""
    if not _count(trials) or not 0 <= _count(successes) <= trials:
        raise ValueError("invalid binomial counts")
    _level(level)
    from scipy.stats import beta

    alpha = 1 - level
    lower = 0.0 if successes == 0 else float(beta.ppf(alpha / 2, successes, trials - successes + 1))
    upper = (
        1.0
        if successes == trials
        else float(beta.ppf(1 - alpha / 2, successes + 1, trials - successes))
    )
    return Interval(lower, upper, level)


def zero_event_upper_bound(trials: int, *, level: float = 0.99) -> float:
    if not _count(trials):
        raise ValueError("trials must be positive")
    _level(level)
    return -math.expm1(math.log1p(-level) / trials)


def kaplan_meier(times: Sequence[int], events: Sequence[bool]) -> tuple[SurvivalPoint, ...]:
    """Events precede censor removals at ties, as in the original estimator."""
    if len(times) != len(events) or not times:
        raise ValueError("time/event observations must be equal and nonempty")
    grouped: dict[int, list[int]] = {}
    for time, event in zip(times, events, strict=True):
        _count(time)
        if type(event) is not bool:
            raise ValueError("event indicators must be booleans")
        counts = grouped.setdefault(time, [0, 0])
        counts[0 if event else 1] += 1
    at_risk, survival = len(times), 1.0
    points = []
    for time in sorted(grouped):
        successes, censored = grouped[time]
        survival *= 1 - successes / at_risk
        points.append(SurvivalPoint(time, at_risk, successes, censored, survival))
        at_risk -= successes + censored
    return tuple(points)


def km_q50(points: Sequence[SurvivalPoint]) -> int | None:
    return next((point.time for point in points if point.survival <= 0.5), None)


def km_rmst(points: Sequence[SurvivalPoint], *, tau: int) -> float:
    """Integrate to a supported explicit horizon, without extending follow-up."""
    _count(tau)
    if not points or (tau > points[-1].time and points[-1].survival > 0):
        raise ValueError("RMST horizon is beyond observed survival support")
    area, previous_time, previous_survival = 0.0, 0, 1.0
    for point in points:
        if point.time > tau:
            break
        area += (point.time - previous_time) * previous_survival
        previous_time, previous_survival = point.time, point.survival
    return area + max(0, tau - previous_time) * previous_survival


def _rng(seed: bytes, label: str, replicates: int, level: float) -> SeedStream:
    if type(replicates) is not int or replicates < 1 or not isinstance(label, str) or not label:
        raise ValueError("positive bootstrap replicates and a nonempty label required")
    _level(level)
    return SeedStream(seed, "bootstrap", label.encode("utf-8"))


def _percentile(ordered: Sequence[float], probability: float) -> float | None:
    position = probability * (len(ordered) - 1)
    low, high = math.floor(position), math.ceil(position)
    # Non-estimable draws stay in the full denominator, including interpolation.
    if not math.isfinite(ordered[high]):
        return None
    weight = position - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def _interval(
    estimates: list[float], level: float
) -> tuple[Interval | None, dict[str, float | None]]:
    estimates.sort()
    alpha = 1 - level
    lower = _percentile(estimates, alpha / 2)
    upper = _percentile(estimates, 1 - alpha / 2)
    bounds = {"lower": lower, "upper": upper}
    return (
        Interval(lower, upper, level) if lower is not None and upper is not None else None
    ), bounds


def bootstrap_mean_interval(
    values: Sequence[float],
    *,
    seed: bytes,
    label: str,
    replicates: int = BOOTSTRAP_REPLICATES,
    level: float = 0.95,
) -> Interval:
    rng = _rng(seed, label, replicates, level)
    observations = tuple(_number(value) for value in values)
    if not observations:
        raise ValueError("bootstrap requires independent observations")
    if min(observations) == max(observations):
        return Interval(observations[0], observations[0], level)
    n = len(observations)
    estimates = [fmean(observations[rng.randbelow(n)] for _ in range(n)) for _ in range(replicates)]
    interval, _bounds = _interval(estimates, level)
    assert interval is not None
    return interval


def cluster_mean_interval(
    clusters: Sequence[Sequence[float]],
    *,
    seed: bytes,
    label: str,
    replicates: int = BOOTSTRAP_REPLICATES,
    level: float = 0.95,
) -> dict[str, Any]:
    """Equal-weight mean of cluster means, resampling whole independent units.

    This is not a pooled per-pair/bit mean. The caller supplies one cluster per
    independent context, message pair, base state or benchmark block.
    """
    if not clusters or any(not cluster for cluster in clusters):
        raise ValueError("clusters must be nonempty")
    means = [fmean(_number(value) for value in cluster) for cluster in clusters]
    return {
        "estimate": fmean(means),
        "clusters": len(clusters),
        "cluster_sizes": [len(cluster) for cluster in clusters],
        "estimand": "equal-weight mean of independent cluster means",
        "interval": asdict(
            bootstrap_mean_interval(
                means, seed=seed, label=label, replicates=replicates, level=level
            )
        ),
        "bootstrap_replicates": replicates,
    }


def cluster_mean_intervals(
    groups: Mapping[str, Mapping[str, Sequence[float]]],
    *,
    seed: bytes,
    label: str,
    replicates: int = BOOTSTRAP_REPLICATES,
    level: float = 0.95,
) -> dict[str, dict[str, Any]]:
    """Share whole-unit resamples across metrics with exactly the same unit IDs.

    Each column is still the equal-weight mean of independent cluster means.
    Shared resamples preserve pairing between metrics; different unit sets have
    distinct SHAKE streams. Vectorized arithmetic does not create new samples.
    Matrices are local to this call, never persisted or reused across seeds.
    """
    import numpy as np

    _rng(seed, label, replicates, level)  # Validate even empty/constant input.
    unit_groups: dict[tuple[str, ...], list[str]] = {}
    means: dict[str, list[float]] = {}
    result: dict[str, dict[str, Any]] = {}
    for metric, clusters in groups.items():
        ids = tuple(sorted(clusters))
        if not ids or any(not isinstance(key, str) or not key or not clusters[key] for key in ids):
            raise ValueError("nonempty identified independent clusters required")
        values = [fmean(_number(value) for value in clusters[key]) for key in ids]
        means[metric] = values
        result[metric] = {
            "estimate": fmean(values),
            "clusters": len(ids),
            "cluster_sizes": [len(clusters[key]) for key in ids],
            "estimand": "equal-weight mean of independent cluster means",
            "bootstrap_replicates": replicates,
            "resampling_unit_ids": list(ids),
        }
        if min(values) == max(values):
            result[metric]["interval"] = asdict(Interval(values[0], values[0], level))
        else:
            unit_groups.setdefault(ids, []).append(metric)
    for ids, metrics in unit_groups.items():
        identity = hashlib.sha256(canonical_json(ids)).hexdigest()
        rng = _rng(seed, label + "/units/" + identity, replicates, level)
        n = len(ids)
        # A bounded counts matrix avoids a Python RNG call for every metric.
        weights = _resampling_weights(rng, n, replicates)
        matrix = np.asarray([means[metric] for metric in metrics], dtype=np.float64).T
        # einsum's direct C loop avoids starting a native BLAS worker pool.
        draws = np.einsum("ru,um->rm", weights, matrix, optimize=False) / n
        bounds = np.quantile(draws, ((1 - level) / 2, 1 - (1 - level) / 2), axis=0, method="linear")
        for index, metric in enumerate(metrics):
            result[metric]["interval"] = asdict(
                Interval(float(bounds[0, index]), float(bounds[1, index]), level)
            )
            result[metric]["shared_resampling_unit_set_sha256"] = identity
    return result


def _resampling_weights(rng: SeedStream, units: int, replicates: int) -> Any:
    """The exact scalar randbelow sequence/state, read in bounded byte batches.

    At most the number of still-needed accepted values is read per batch. A
    rejection causes another read, so no trailing accepted bytes are discarded.
    Count encoding is row-major replicate/unit. This changes neither RNG pages
    nor rejection thresholds, and creates no additional random observations.
    """
    import numpy as np

    if units == 1:
        return np.ones((replicates, 1), dtype=np.float64)
    width = ((units - 1).bit_length() + 7) // 8
    if width not in (1, 2, 4, 8):
        weights = np.zeros((replicates, units), dtype=np.float64)
        for replicate in range(replicates):
            for _ in range(units):
                weights[replicate, rng.randbelow(units)] += 1
        return weights
    space = 1 << (8 * width)
    limit = space - space % units
    total, filled = units * replicates, 0
    indices = np.empty(total, dtype=np.intp)
    while filled < total:
        count = min(262144, total - filled)
        values = np.frombuffer(rng.read(count * width), dtype=f">u{width}")
        if limit != space:
            values = values[values < limit]
        accepted = values if units == space else values % units
        indices[filled : filled + len(accepted)] = accepted
        filled += len(accepted)
    offsets = np.arange(total, dtype=np.intp) // units * units
    return (
        np.bincount(offsets + indices, minlength=total)
        .reshape(replicates, units)
        .astype(np.float64)
    )


def paired_bootstrap_ratio_interval(
    numerator: Sequence[float],
    denominator: Sequence[float],
    *,
    seed: bytes,
    label: str,
    replicates: int = BOOTSTRAP_REPLICATES,
    level: float = 0.95,
) -> Interval:
    rng = _rng(seed, label, replicates, level)
    a, b = tuple(map(_number, numerator)), tuple(map(_number, denominator))
    if len(a) != len(b) or not a or any(value <= 0 for value in b):
        raise ValueError("paired observations and positive denominators required")
    n = len(a)
    estimates = []
    for _ in range(replicates):
        indices = [rng.randbelow(n) for _ in range(n)]
        estimates.append(
            math.fsum(a[index] for index in indices) / math.fsum(b[index] for index in indices)
        )
    interval, _bounds = _interval(estimates, level)
    assert interval is not None
    return interval


def bootstrap_survival_interval(
    times: Sequence[int],
    events: Sequence[bool],
    *,
    statistic: Literal["q50", "rmst"],
    seed: bytes,
    label: str,
    tau: int | None = None,
    replicates: int = BOOTSTRAP_REPLICATES,
    level: float = 0.95,
) -> dict[str, Any]:
    rng = _rng(seed, label, replicates, level)
    curve = kaplan_meier(times, events)
    if statistic not in ("q50", "rmst") or (statistic == "rmst" and tau is None):
        raise ValueError("Q50 or RMST with an explicit horizon required")
    if tau is not None:
        _count(tau)
    estimate = km_q50(curve) if statistic == "q50" else km_rmst(curve, tau=tau)  # type: ignore[arg-type]
    n = len(times)
    draws = []
    if statistic == "q50" and not any(events):
        draws = [math.inf] * replicates
    else:
        for _ in range(replicates):
            indices = [rng.randbelow(n) for _ in range(n)]
            sampled = kaplan_meier(
                [times[index] for index in indices], [events[index] for index in indices]
            )
            try:
                value = km_q50(sampled) if statistic == "q50" else km_rmst(sampled, tau=tau)  # type: ignore[arg-type]
            except ValueError:
                value = None
            draws.append(float(value) if value is not None else math.inf)
    non_estimable = sum(not math.isfinite(value) for value in draws)
    bounds: dict[str, float | None]
    if statistic == "rmst" and non_estimable:
        interval, bounds = None, {"lower": None, "upper": None}
    else:
        interval, bounds = _interval(draws, level)
    return {
        "estimate": estimate,
        "interval": asdict(interval) if interval is not None else None,
        "bounds": bounds,
        "level": level,
        "tau": tau if statistic == "rmst" else None,
        "bootstrap_replicates": replicates,
        "non_estimable_draws": non_estimable,
        "policy": "all draws retained; Q50 infinity enters percentiles; unsupported RMST draw makes interval unavailable",
    }


def holm_adjust(p_values: Sequence[float]) -> tuple[float, ...]:
    values = tuple(_number(value) for value in p_values)
    if any(not 0 <= value <= 1 for value in values):
        raise ValueError("p-values must be in [0,1]")
    adjusted, running = [0.0] * len(values), 0.0
    for rank, (index, value) in enumerate(sorted(enumerate(values), key=lambda item: item[1])):
        running = max(running, min(1.0, (len(values) - rank) * value))
        adjusted[index] = running
    return tuple(adjusted)


def pareto_frontier(points: Iterable[tuple[int, int, int]]) -> tuple[tuple[int, int, int], ...]:
    """Exact three-cost frontier within a group of comparable properties."""
    values = tuple(points)
    if any(len(point) != 3 or any(_count(value) != value for value in point) for point in values):
        raise ValueError("three nonnegative integer costs required")
    return tuple(
        sorted(
            {
                point
                for point in values
                if not any(
                    other != point and all(a <= b for a, b in zip(other, point, strict=True))
                    for other in values
                )
            }
        )
    )


def _coverage(
    records: Sequence[Mapping[str, Any]],
    expected_blocks: Sequence[str],
    planned: int,
) -> tuple[list[Mapping[str, Any]], str | None]:
    if (
        len(expected_blocks) != planned
        or any(not isinstance(key, str) or not key for key in expected_blocks)
        or len(set(expected_blocks)) != planned
    ):
        raise ValueError(f"the frozen contrast requires exactly {planned} distinct block IDs")
    by_id = {}
    for record in records:
        key = record.get("block_id")
        if not isinstance(key, str) or key not in expected_blocks or key in by_id:
            return [], "unexpected, invalid or duplicate independent block"
        if record.get("status") not in ("completed", "no-match"):
            return [], "an independent block is missing, invalid or not scientifically complete"
        by_id[key] = record
    if set(by_id) != set(expected_blocks):
        return [], "missing planned independent blocks"
    return [by_id[key] for key in expected_blocks], None


def _unavailable(hypothesis: str, reason: str, observed: int, planned: int) -> dict[str, Any]:
    return {
        "hypothesis": hypothesis,
        "status": "unavailable",
        "reason": reason,
        "observed_blocks": observed,
        "planned_blocks": planned,
        "p_value": 1.0,
    }


def favorable_block(hypothesis: str, metrics: Mapping[str, Any]) -> bool:
    """Integer predicates H1–H6, including strict H5/H6 and unresolved zeros."""

    def count(name: str) -> int:
        value = _count(metrics[name])
        maximum = 32640 if hypothesis in ("H1", "H2") else 8386560
        if hypothesis != "H6" and value > maximum:
            raise ValueError("collision count exceeds the frozen finite domain")
        return value

    if hypothesis in ("H1", "H3"):
        binding, history = count("C_binding"), count("C_history")
        return binding > 0 and 2 * history <= binding
    if hypothesis == "H2":
        a, b = count("C_history"), count("C_hidden")
        return a > 0 and b > 0 and a <= 2 * b and b <= 2 * a
    if hypothesis == "H4":
        anchor, window = count("C_anchor"), count("C_anchor_window")
        if window > anchor:
            raise ValueError("anchor-plus-window cannot increase collision pairs")
        return anchor > 0 and 2 * window <= anchor
    if hypothesis == "H5":
        xof, window = count("C_anchor_xof"), count("C_anchor_window")
        return xof > 0 and window < 2 * xof
    if hypothesis == "H6":
        value = count("off_diagonal_changed_bits")
        if value > 12 * 512:
            raise ValueError("off-diagonal Hamming count exceeds twelve 512-bit distances")
        return value > 1536
    raise ValueError("a binomial hypothesis must be H1-H6")


def binomial_contrast(
    hypothesis: str,
    records: Sequence[Mapping[str, Any]],
    *,
    expected_blocks: Sequence[str],
) -> dict[str, Any]:
    if hypothesis not in PRIMARY_IDS[:6]:
        raise ValueError("a binomial hypothesis must be H1-H6")
    ordered, reason = _coverage(records, expected_blocks, 40)
    if reason:
        return _unavailable(hypothesis, reason, len(records), 40)
    try:
        if hypothesis == "H1" and any(
            record["metrics"]["C_binding"] not in (0, 32640) for record in ordered
        ):
            raise ValueError("positive T1 BindingOnly baseline must represent all256 histories")
        favorable = [favorable_block(hypothesis, record["metrics"]) for record in ordered]
    except (KeyError, TypeError, ValueError) as exc:
        return _unavailable(hypothesis, f"invalid primary endpoint: {exc}", len(records), 40)
    from scipy.stats import binomtest

    successes = sum(favorable)
    return {
        "hypothesis": hypothesis,
        "status": "available",
        "planned_blocks": 40,
        "observed_blocks": 40,
        "favorable_blocks": successes,
        "p_value": float(binomtest(successes, 40, 0.5, alternative="greater").pvalue),
        "q_ci95": asdict(clopper_pearson_interval(successes, 40)),
        "null": "q <= 0.5",
        "unit": "independent context/base-state",
    }


def tost_contrast(
    hypothesis: str,
    records: Sequence[Mapping[str, Any]],
    *,
    expected_blocks: Sequence[str],
    margin_bits: int = 4,
) -> dict[str, Any]:
    if hypothesis not in PRIMARY_IDS[6:] or type(margin_bits) is not int or margin_bits != 4:
        raise ValueError("H7-H9 use the frozen strict four-bit margin")
    ordered, reason = _coverage(records, expected_blocks, 400)
    if reason:
        return _unavailable(hypothesis, reason, len(records), 400)
    differences = []
    try:
        for record in ordered:
            metrics = record["metrics"]
            a, b = _count(metrics["sigma_changed_bits"]), _count(metrics["xof_changed_bits"])
            if a > 512 or b > 512:
                raise ValueError("projected Hamming count exceeds 512 bits")
            differences.append(a - b)
    except (KeyError, TypeError, ValueError) as exc:
        return _unavailable(hypothesis, f"invalid primary endpoint: {exc}", len(records), 400)
    mean, sd = fmean(differences), stdev(differences)
    if sd == 0:
        left, right = float(mean <= -margin_bits), float(mean >= margin_bits)
    else:
        from scipy.stats import t

        se = sd / math.sqrt(400)
        left = float(t.sf((mean + margin_bits) / se, 399))
        right = float(t.cdf((mean - margin_bits) / se, 399))
    return {
        "hypothesis": hypothesis,
        "status": "available",
        "observed_blocks": 400,
        "planned_blocks": 400,
        "mean_difference_bits": mean,
        "sd_difference_bits": sd,
        "margin_bits": margin_bits,
        "p_left": left,
        "p_right": right,
        "p_value": max(left, right),
        "zero_variance": sd == 0,
        "zero_variance_convention": "zero p strictly inside both margins; one at/outside a boundary",
        "unit": "independent paired message",
        "model": "paired Student-t TOST; normal-model limitations apply",
    }


def adjust_primary_family(results: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    if set(results) - set(PRIMARY_IDS):
        raise ValueError("only the frozen nine primary hypotheses belong to this family")
    complete = {
        key: dict(results[key])
        if key in results
        else _unavailable(key, "primary contrast absent", 0, 40 if key in PRIMARY_IDS[:6] else 400)
        for key in PRIMARY_IDS
    }
    for key, value in complete.items():
        if value.get("hypothesis", key) != key:
            raise ValueError("hypothesis identity differs from family key")
        if value.get("status") != "available":
            value["p_value"] = 1.0
    p_values = [
        value["p_value"] if value.get("status") == "available" else 1.0
        for value in complete.values()
    ]
    adjusted = holm_adjust(p_values)
    for value, p in zip(complete.values(), adjusted, strict=True):
        value.update(
            p_holm=p, family_size=9, reject=value.get("status") == "available" and p <= 0.05
        )
    return complete
