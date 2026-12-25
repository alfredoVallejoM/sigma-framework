"""Audit the measured native10/wheel11 baseline offline. Never runs a candidate."""
from collections import defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import median, geometric_mean
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "docs/rust-implementation/evidence/native10-final-cost-raw-20261225-1.tar.gz"
IDENTITY = "79ba245808d9ba5740b7525ec90d991609ce97f6b2ef851ab7f5d96570594d67"
RATIOS = ("A/B", "A/D", "C/B", "D/C", "D/B")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(archive=ARCHIVE):
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == IDENTITY, "frozen archive")
    with tarfile.open(archive, "r:gz") as f:
        def data(name):
            return f.extractfile("cost-run/" + name).read()
        plan = json.loads(data("ordinary/manifest.json"))["matrix"]
        analysis = json.loads(data("analysis.json"))
        raw = list(map(json.loads, data("ordinary/confirmation.jsonl").splitlines()))
        observe = list(map(json.loads, data("ordinary/observe.jsonl").splitlines()))
    return plan, analysis, raw, observe


def checked_blocks(plan, rows):
    cells = {c["cell_id"]: c for c in plan["cells"]}
    require(len(cells) == 74 and len(plan["blocks"]) == 1030 and len(rows) == 4120, "inventory")
    grouped = defaultdict(list)
    for i, block in enumerate(plan["blocks"]):
        cell = cells[block["cell_id"]]
        group = {}
        for j, client in enumerate(block["clients"]):
            r = rows[4*i+j]
            m = r["measurement"]
            require(r["index"] == 4*i+j and r["client"] == client and r["order"] == j and
                    r["phase"] == "confirmation" and r["block_id"] == block["block_id"] and
                    r["cell_id"] == block["cell_id"] and r["case_id"] == block["case_id"], "pairing")
            require(r["status"] == "PASS" and m["verdict"] is True and r["supervisor"]["exit_code"] == 0
                    and r["operation"] == cell["operation"] and r["size"] == cell["size"]
                    and r["backend_requested"] == r["backend_used"] == cell["backend"], "route")
            require(r["lot"] == m["lot"] > 0 and m["elapsed_ns"] > 0 and
                    r["ns_per_op"] == m["elapsed_ns"] / r["lot"], "clock")
            if not r["operation"].endswith("from_wire"):
                wire = bytes.fromhex(m["wire_hex"])
                require(hashlib.sha256(wire).hexdigest() == r["wire_sha256"] ==
                        r["reference_wire_sha256"], "output identity")
            group[client] = r
        require(set(group) == set("ABCD"), "four clients")
        for field in ("input_sha256", "context_hex", "reference_wire_sha256"):
            require(len({x[field] for x in group.values()}) == 1, field)
        grouped[block["cell_id"]].append(group)
    require(set(grouped) == set(cells), "missing cell")
    return grouped


def percentile(sorted_values, p):
    i = p * (len(sorted_values)-1)
    lo = int(i)
    return sorted_values[lo] + (i-lo)*(sorted_values[math.ceil(i)]-sorted_values[lo])


def bounds(key, ratios):
    rng = random.Random(f"1299013619287137280:{key}")
    logs = list(map(math.log, ratios))
    n = len(logs)
    samples = sorted(math.exp(sum(logs[rng.randrange(n)] for _ in range(n))/n)
                     for _ in range(50000))
    return [percentile(samples, p) for p in (0.025/6, 1-0.025/6)]


def summarize(archive):
    plan, analysis, raw, observe = read(archive)
    groups = checked_blocks(plan, raw)
    observed = defaultdict(dict)
    for row in observe:
        require(row["status"] == "PASS", "observation")
        d = observed[row["block_id"]]
        require(row["client"] not in d, "observation duplicate")
        d[row["client"]] = row["measurement"]["counts"]
    require(len(observed) == 240 and len(observe) == 960, "observed profile")
    for d in observed.values():
        require(set(d) == set("ABCD") and all(v == d["A"] for v in d.values()), "logical counts")
    actual = []
    for x in analysis["cells"]:
        key = x["cell"]["cell_id"]
        blocks = groups[key]
        require(len(blocks) == x["n_planned"] == x["n_valid"], "repetitions")
        out = {"cell_id": key, "n": len(blocks)}
        for client in "ABCD":
            rows = [b[client] for b in blocks]
            time = median(r["ns_per_op"] for r in rows)
            require(time == x["clients"][client]["median"], "median")
            out[client+"_ms"] = round(time / 1e6, 6)
            out[client+"_cpu_wall"] = round(median(
                (m["own_cpu_ns"]+m["child_cpu_ns"]) / m["elapsed_ns"]
                for m in (r["measurement"] for r in rows)), 5)
            out[client+"_rss_MiB"] = round(median(r["measurement"]["rss_bytes"]
                                                   for r in rows) / 2**20, 3)
        for name in RATIOS:
            a, b = name.split("/")
            ratios = [g[a]["ns_per_op"]/g[b]["ns_per_op"] for g in blocks]
            gm = geometric_mean(ratios)
            require(math.isclose(gm, x["ratios"][name]["geometric_mean"], rel_tol=1e-12), name)
            out[name] = round(gm, 7)
            if name == "A/D":
                out["D_pct_time_vs_A"] = round((1/gm-1)*100, 3)
                out["AD_low"], out["AD_high"], out["scope"] = "", "", "descriptive"
                if key in analysis["primary_cell_ids"]:
                    limits = bounds(key, ratios)
                    expected = x["uncertainty"]["interval"]
                    require(all(math.isclose(v, w, rel_tol=1e-12) for v, w in zip(limits, expected)),
                            "interval")
                    out["AD_low"], out["AD_high"] = [round(v, 7) for v in limits]
                    out["scope"] = x["uncertainty"]["classification"]
        out["paired_D_minus_A_ms"] = round(median(
            (g["D"]["ns_per_op"]-g["A"]["ns_per_op"])/1e6 for g in blocks), 6)
        actual.append(out)
    require(len(actual) == 74 and len({d["cell_id"] for d in actual}) == 74, "cell coverage")
    return actual


if __name__ == "__main__":
    data = summarize(Path(sys.argv[1]) if len(sys.argv) > 1 else ARCHIVE)
    writer = csv.DictWriter(sys.stdout, fieldnames=data[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(data)
