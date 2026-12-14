"""Check arithmetic and design invariants without running experiments.

This is a planning check, not a conformant implementation or acquisition gate.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def validate(plan: dict[str, Any]) -> dict[str, Any]:
    require(plan["schema"] == "sigma-paper-experimental-plan-v1", "unknown plan schema")
    require(plan["plan_id"] == "SIGMA-PAPER", "wrong experiment identity")
    suites = plan["public_suites"]
    require(
        [(s["name"], s["wire_id"]) for s in suites]
        == [("Sigma-Wide", 0x0321), ("Sigma-Deep", 0x0323), ("Sigma-DeepVector", 0x0324)],
        "public identities drifted",
    )
    b = plan["batteries"]
    c = b["C"]
    v = len(c["C1"]["suites"]) * len(c["C1"]["sizes"]) * c["C1"]["contexts_per_size"]
    cp = c["C2"]["parallel"]
    t = b["T"]["T1"]
    t2 = b["T"]["T2"]
    nt1 = t["contexts"] * (2 * sum(2**h for h in t["h"]) + len(t["h"]))
    nt2 = t2["contexts"] * (1 + 2 * t2["binding_values"])
    w = b["W"]
    nc = w["contexts"] * w["candidates"]
    require(len(w["dynamics"]) == 3, "W dynamics changed")
    for row in w["rows"]:
        require(row["transitions"] == w["t"] + max(row["k"]) - 1, "W horizon mismatch")
        require(all(row["n"] * k <= 16 for k in row["k"]), "W resolution exceeded")
    d = b["D"]
    dp = sum(row["pairs"] for row in d["D1"]["rows"])
    dn = len(d["D1"]["suites"])
    d4 = d["D4"]
    db = d4["contexts"] * d4["frames_per_context"]
    ds = len(d4["scenarios"])
    a = b["A"]
    la = [
        a["A3"]["contexts"]
        * len(row["base_bytes"])
        * row["histories_per_context"]
        * len(a["A3"]["treatments"])
        for row in a["A3"]["rows"]
    ]
    na1 = len(a["A1"]["suites"]) * a["A1"]["contexts"] * a["A1"]["messages_per_context"]
    p = b["P"]
    timed = {}
    for row in p["matrix"]:
        n = len(row["suites"]) * len(row["sizes"]) * row["blocks"]
        for factor in ("controls", "conditions", "chunk_bytes", "operations", "backends"):
            if factor in row:
                n *= len(row[factor])
        if "additional_ablations" in row:
            n += (
                len(row["suites"])
                * len(row["sizes"])
                * row["blocks"]
                * len(row["additional_ablations"]["treatments"])
            )
        require(n == row["planned"], f"{row['id']} count mismatch")
        if row["id"] == "P4":
            require(all(x["r"] == x["t"] + x["k"] - 1 for x in row["conditions"]), "P4 mismatch")
        require(row["id"] not in timed, "duplicate timing cell")
        timed[row["id"]] = n
    ins = p["instrumentation"]
    expected = {
        "C": {
            "reference_vectors": v,
            "implementation_evaluations": (
                v * len(c["C2"]["routes"])
                + len(c["C2"]["one_byte_sizes"]) * len(suites) * c["C1"]["contexts_per_size"]
                + len(cp["suites"]) * len(cp["sizes"]) * len(cp["backends"])
            ),
            "negative_cases": len(suites) * c["C3"]["negative_per_suite"],
            "mutations": len(c["C3"]["parsers"])
            * len(c["C3"]["mutation_classes"])
            * c["C3"]["mutations_per_class"],
        },
        "T": {"T1": nt1, "T2": nt2, "total": nt1 + nt2},
        "W": {
            "trajectories": nc * len(w["rows"]) * len(w["dynamics"]),
            "logical_transitions": nc * 3 * sum(r["transitions"] for r in w["rows"]),
            "max_transition_primitive_calls": nc * 4 * sum(r["transitions"] for r in w["rows"]),
            "xof_evaluations": nc,
            "permuted_searches": w["contexts"]
            * w["permutations_per_context"]
            * len(w["search_series"]),
        },
        "D": {
            "D1_pairs": dp * dn,
            "D1_total_evaluations": dp * dn * 2,
            "D1_sigma_evaluations": dp * len(suites) * 2,
            "D1_reference_evaluations": dp * (dn - len(suites)) * 2,
            "D3_transitions": d["D3"]["base_states"]
            * len(d["D3"]["treatments"])
            * (1 + d["D3"]["components"]),
            "D4_base_vectors": db,
            "D4_frame_scenarios": db * ds,
            "D4_representations": db * ds * len(d4["outputs"]),
            "D4_max_primitive_calls": db * (d4["branches"] + ds),
        },
        "A": {
            "preparations": na1,
            "max_continuations": len(a["A1"]["suites"]) * a["A1"]["contexts"] * 2,
            "layouts_reduced": la[0],
            "layouts_complete": la[1],
            "layouts_total": sum(la),
        },
        "P": {
            "timed": sum(timed.values()),
            "instrumentation": len(ins["suites"]) * len(ins["sizes"]) * ins["blocks"],
        },
    }
    require(plan["counts"] == expected, "derived count mismatch")
    stats = plan["statistics"]
    require(
        [h["id"] for h in stats["hypotheses"]] == [f"H{i}" for i in range(1, 10)],
        "hypothesis IDs drifted",
    )
    require(stats["primary_tests"] == 9, "test count mismatch")
    alpha = stats["familywise_alpha"] / stats["primary_tests"]
    require(math.isclose(alpha, stats["conservative_alpha"]), "alpha mismatch")
    bn = stats["binomial"]

    def tail(q: float, k: int) -> float:
        n = bn["n"]
        return sum(math.comb(n, i) * q**i * (1 - q) ** (n - i) for i in range(k, n + 1))

    critical = bn["critical_successes_bonferroni"]
    require(
        tail(bn["q0"], critical) <= alpha < tail(bn["q0"], critical - 1),
        "binomial threshold mismatch",
    )
    require(math.isclose(tail(bn["q0"], critical), bn["p_at_critical"]), "binomial size mismatch")
    require(
        math.isclose(tail(bn["q_design"], critical), bn["power_at_design"]),
        "binomial power mismatch",
    )
    budgets = plan["budgets"]
    require(
        sum(budgets["cpu_minutes"].values()) == budgets["cpu_total_minutes"] == 480,
        "CPU budget mismatch",
    )
    require(
        budgets["wall_minutes"] == 240 and budgets["max_workers"] == 4, "execution budget mismatch"
    )
    require(len(plan["figures"]) == 7 and len(plan["tables"]) == 3, "publication outputs mismatch")
    require(
        plan["scope"]["no_actions"] and plan["scope"]["no_stat_stream_campaign"], "scope mismatch"
    )
    return {
        "planning_check": "PASS",
        "counts": expected,
        "hypotheses": 9,
        "figures": 7,
        "tables": 3,
        "execution_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--plan",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "experiments" / "plan.json",
    )
    args = parser.parse_args()
    result = validate(json.loads(args.plan.read_text(encoding="utf-8")))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
