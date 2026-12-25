"""Reproduce the engineering baseline only. No scientific runner, acquisition or timings."""
import collections
import hashlib
import json
import platform
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def require(ok, label):
    if not ok:
        raise RuntimeError(label)


def seed(label):
    return hashlib.sha256(("sigma-port/check-1/" + label).encode("ascii")).digest()


def main():
    require(__debug__, "Run without -O. Existing KAT tests use assertions.")
    from experiments.conformity import check_route, negative_cases, reference_vector
    from sigma import Suite
    import sigma

    require(Path(sigma.__file__).resolve() == ROOT / "sigma/__init__.py", "wrong package")
    kat = runpy.run_path(str(ROOT / "tests/vectors/test_sigma_vectors.py"))
    kat["test_r125_corpus_covers_all_history_suites_and_kats"]()
    kat["test_r125_corpus_matches_productive_digest_and_history"]()
    sizes = json.loads((ROOT / "experiments/plan.json").read_text())["batteries"]["C"]
    c2 = sizes["C2"]
    report = {}
    totals = collections.Counter()
    fingerprint = hashlib.sha256()
    for suite in Suite:
        pairs = set()
        counts = collections.Counter()
        for size in sizes["C1"]["sizes"]:
            for index in range(2):
                key = f"{int(suite):04x}/{size}/{index}"
                vector = reference_vector(seed(key), suite, size, index)
                ref = vector["reference"]
                pairs.add((ref["target_round"], ref["state_count"]))
                counts["vectors"] += 1
                routes = ["bytes", "file", "reader-4096", "reader-65536",
                          "incremental-4096", "incremental-1048576"]
                if size in c2["one_byte_sizes"]:
                    routes.append("incremental-1")
                if suite != Suite.WIDE and index == 0:
                    routes.extend(c2["parallel"]["backends"])
                for route in routes:
                    result = check_route(vector, route)
                    require(result["equal"], (key, result))
                    if route == "bytes":
                        require(len(result["intermediate_checks"]) == 25, "check set changed")
                    counts["routes"] += 1
                    fingerprint.update((key + "/" + route + "/" + result["digest_sha256"] + "\n").encode())
        negatives = negative_cases(seed(suite.name), suite)
        require(negatives["status"] == "completed", suite)
        for row in negatives["cases"]:
            require(row["satisfied"], row["case"])
            counts[row["contract"]] += 1
        totals.update(counts)
        report[suite.name] = {**counts, "distinct_t_k": len(pairs),
                              "min_r": min(t+k-1 for t,k in pairs),
                              "max_r": max(t+k-1 for t,k in pairs)}
    require(totals == {"vectors": 102, "routes": 814, "structural-rejection": 36,
                       "full-verification-rejection": 12}, totals)
    print(json.dumps({"scope": "python-engineering-only", "runtime": platform.python_version(),
                      "system": platform.system(), "machine": platform.machine(),
                      "kat_cases": len(kat["_document"]()["cases"]), "totals": totals,
                      "by_suite": report, "route_fingerprint": fingerprint.hexdigest()},
                     sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
