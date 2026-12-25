"""Paired timing screen and order planner. Never authorizes a release.

The collector, binary custody, functional checks, cross-host verification and
independent review are separate requirements. See docs/rust-performance.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import random
from statistics import geometric_mean, median

from sigma_perf_replay import ARCHIVE, percentile, read, require

CLIENTS = ("A", "B0", "C0", "D0", "B1", "C1", "D1")
PAIRS = (("A", "B1"), ("A", "C1"), ("A", "D1"),
         ("B0", "B1"), ("C0", "C1"), ("D0", "D1"))
N = 42
FAMILY = 2 * 74 * len(PAIRS)
MARGIN = 0.95
DOMAIN = "sigma-perf-recovery-confirm-v1"


def rank(n=N, family=FAMILY):
    # Largest one-based k with P[Bin(n,1/2) <= k-1] <= .05 / family.
    total = 0
    k = 0
    for i in range(n):
        total += math.comb(n, i)
        if total * 20 * family > 2**n:
            break
        k = i+1
    require(k > 0, "insufficient paired blocks")
    return k


def schedule(matrix, host):
    """Three sessions, each comprising two seven-round balanced cycles."""
    require(host in ("H1", "H2"), "host slot")
    cells = {c["cell_id"]: c for c in matrix["cells"]}
    require(len(cells) == 74, "cell count")
    for session in range(3):
        cycles = {}
        for key in sorted(cells):
            order = list(CLIENTS)
            random.Random(f"{DOMAIN}/{host}/{key}/{session}").shuffle(order)
            cycles[key] = order
        for turn in range(14):
            rep = session*14+turn
            keys = sorted(cells)
            random.Random(f"{DOMAIN}/{host}/{rep}").shuffle(keys)
            for key in keys:
                cell = cells[key]
                order = cycles[key]
                if turn >= 7:
                    order = order[::-1]
                pos = turn % 7
                family = "stream" if cell["work"] in ("P5", "P6", "file") else "p1"
                case = f"{family}/{cell['suite']}/{cell['size']}/{rep:02d}"
                yield dict(host=host, session=session, repeat=rep, cell_id=key, case_id=case,
                           domain=DOMAIN, order=order[pos:]+order[:pos], backend=cell["backend"],
                           operation=cell["operation"], chunk_size=cell["chunk_size"],
                           size=cell["size"], suite=cell["suite"])


def positive_int(x):
    return type(x) is int and x > 0


def is_digest(x):
    return isinstance(x, str) and len(x) == 64 and all(t in "0123456789abcdef" for t in x)


def check_block(spec, actual, identities, lots, cases):
    require(all(actual.get(k) == v for k,v in spec.items()), "plan or order drift")
    key = spec["cell_id"]
    results = actual["results"]
    require([r["client"] for r in results] == spec["order"], "order or missing client")
    inputs = tuple(actual[k] for k in ("input_sha256", "context_sha256", "reference_wire_sha256"))
    require(all(map(is_digest, inputs)), "case identity")
    require(cases.setdefault(spec["case_id"], inputs) == inputs, "unpaired reused case")
    times = {}
    for r in results:
        client = r["client"]
        artifact = r["artifact_sha256"]
        require(is_digest(artifact) and identities.setdefault(client, artifact) == artifact,
                "artifact drift")
        require(r["status"] == "PASS" and r["verdict"] is True and r["exit_code"] == 0
                and r["attempts"] == 1 and r["warmups"] == 2, "failed, retried or unverified")
        require(r["backend_used"] == spec["backend"] and r["operation"] == spec["operation"],
                "backend or operation")
        require((r["input_sha256"], r["context_sha256"], r["reference_wire_sha256"]) == inputs,
                "unpaired client")
        require(r["wire_sha256"] == (None if spec["operation"].endswith("from_wire") else inputs[2]),
                "wire")
        n = r["lot"]
        require(positive_int(n) and n <= 8192 and positive_int(r["elapsed_ns"])
                and lots.setdefault((key,client), n) == n, "lot or timer")
        if spec["operation"] in ("incremental", "hash_reader", "hash_file_snapshot"):
            require(n == 1, "streaming lot")
        times[client] = r["elapsed_ns"]/n
    return times


def score(rows):
    require(len(rows) == N, "incomplete sample")
    k = rank()
    outcomes = {}
    for a,b in PAIRS:
        ratios = [r[a]/r[b] for r in rows]
        require(all(math.isfinite(x) and x > 0 for x in ratios), "timings")
        lower = sorted(ratios)[k-1]
        gm = geometric_mean(ratios)
        by_session = [geometric_mean(ratios[i:i+14]) for i in range(0, N, 14)]
        reasons = []
        if min(lower, gm) < MARGIN:
            reasons.append("noninferiority")
        if a == "A" and gm < 1:
            reasons.append("slower_than_original")
        if min(by_session) < 1/1.10:
            reasons.append("session_loss")
        outcomes[a+"/"+b] = dict(lower_median=lower, paired_median=median(ratios), gm=gm,
                                 session_gm=by_session, reasons=reasons,
                                 screen="HOLD" if reasons else "CLEAR")
    return outcomes


def primary_interval(host, key, rows):
    require(len(rows) == N, "primary coverage")
    ratios = [r["A"]/r["D1"] for r in rows]
    if min(ratios) == max(ratios):
        return [ratios[0], ratios[0]]
    logs = list(map(math.log, ratios))
    rng = random.Random("sigma-perf-primary-v1/" + host + "/" + key)
    samples = sorted(math.exp(sum(logs[rng.randrange(N)] for _ in range(N))/N)
                     for _ in range(100000))
    return [percentile(samples, p) for p in (0.025/12, 1-0.025/12)]


def evaluate(matrix, host, lines):
    cells, identities, lots, cases = {}, {}, {}, {}
    for spec, raw in zip(schedule(matrix, host), lines, strict=True):
        times = check_block(spec, json.loads(raw), identities, lots, cases)
        cells.setdefault(spec["cell_id"], []).append(times)
    require(len(cells) == 74, "matrix")
    for name in "BCD":
        require(identities[name+"0"] != identities[name+"1"], "same candidate and baseline")
    scores = {key:score(rows) for key,rows in cells.items()}
    primary = [c["cell_id"] for c in matrix["cells"]
               if c["work"]=="P1" and c["size"] in (1 << 20, 64 << 20)]
    require(len(primary) == 6, "primary family")
    for key in primary:
        info = scores[key]["A/D1"]
        info["primary_interval"] = primary_interval(host, key, cells[key])
        if info["primary_interval"][0] < MARGIN:
            info["screen"] = "HOLD"
            info["reasons"].append("primary_interval")
    holds = [(k,p) for k,v in scores.items() for p,d in v.items() if d["screen"] == "HOLD"]
    return dict(host=host, screen="HOLD" if holds else "CLEAR", authorizes_default=False,
                blocked_pairs=holds, family=FAMILY, rank=rank(), identities=identities, scores=scores)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("host", choices=("H1","H2"))
    parser.add_argument("--archive", type=Path, default=ARCHIVE)
    parser.add_argument("--measurements", type=Path)
    args = parser.parse_args()
    matrix, _, _, _ = read(args.archive)
    if args.measurements is None:
        for block in schedule(matrix, args.host):
            print(json.dumps(block, sort_keys=True))
    else:
        with args.measurements.open(encoding="utf-8") as lines:
            report = evaluate(matrix, args.host, lines)
        report["input_file_sha256"] = hashlib.sha256(args.measurements.read_bytes()).hexdigest()
        print(json.dumps(report, sort_keys=True))
        if report["blocked_pairs"]:
            raise SystemExit(2)


if __name__ == "__main__":
    main()
