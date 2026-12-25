"""Check the plan and its pinned Python receipts. Never certifies a native implementation."""
import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
EVIDENCE = HERE / "evidence"
SUITES = {"WIDE", "DEEP", "DEEP_VECTOR"}
RECEIPTS = ("baseline.json", "windows.csv", "codecs.json", "contracts.json", "large_io.json")


def require(ok, label):
    if not ok:
        raise ValueError(label)


def read(path):
    return path.read_text(encoding="utf-8")


def invoke(name):
    cmd = [sys.executable, "-B", str(HERE / "checks" / name)]
    return subprocess.check_output(cmd, cwd=ROOT, text=True, encoding="utf-8")


def graph():
    seen = set()
    for line in read(HERE / "MIGRATION-PLAN.md").splitlines():
        if not re.match(r"^\| \d+\.\d+ ", line):
            continue
        key, deps, work, proof = [item.strip() for item in line.split("|")[1:-1]]
        require(key not in seen and work and proof, line)
        parents = set() if deps == "—" else set(deps.split(", "))
        require(parents <= seen and (parents or key == "0.1"), (key, deps))
        seen.add(key)
    expected = {f"{i}.{j+1}" for i, count in enumerate([3,4,5,5,4,4,4]) for j in range(count)}
    require(seen == expected, "campaign tasks")
    for p in HERE.glob("*.md"):
        for link in re.findall(r"\]\(([^)]+)\)", read(p)):
            if not link.startswith("https://"):
                target = (p.parent / link.split("#")[0]).resolve()
                require(target.is_relative_to(ROOT) and target.is_file(), (p.name, link))
    return seen


def inventory(tasks):
    raw = read(EVIDENCE / "inventory.jsonl")
    require(invoke("inventory.py") == raw, "source or inventory drift")
    rows = [json.loads(line) for line in raw.splitlines()]
    by_path = {r["path"]: r for r in rows}
    require(len(rows) == len(by_path) == 125, "inventory cardinality")
    for row in rows:
        path = row["path"]
        if path.startswith(("sigma/", "tests/")):
            require(row["ticket"] in tasks, path)
        if path.startswith("sigma/"):
            require(row["destination"], path)
    core = [k for k in by_path if k.startswith("sigma/")]
    tests = [k for k in by_path if k.startswith("tests/")]
    require((len(core), len(tests), sum(len(by_path[k]["tests"]) for k in tests))
            == (38, 52, 356), "module/test coverage")
    exports = by_path["sigma/__init__.py"]["exports"]
    require(len(set(exports)) == 11 and exports == by_path["sigma/api.py"]["exports"], "root exports")
    matrix = read(HERE / "CAPABILITY-MATRIX.md")
    for name in exports:
        require(f"| {name} |" in matrix, name)
    consumers = [k for k in by_path if k.startswith("experiments/") and by_path[k].get("imports_sigma")]
    require(len(consumers) == 7 and all(Path(k).name in matrix for k in consumers), "consumer inventory")
    require(not by_path["reference/sigma_reference.py"].get("imports_sigma"), "reference imports")


def header():
    path = HERE / "design/sigma.h"
    symbols = re.findall(r"^SIGMA_API .*? SIGMA_CALL (sigma_v1_\w+)\(", read(path), re.M)
    require(len(symbols) == len(set(symbols)) == 43, "ABI design declarations")
    client = '#include "sigma.h"\n#include "sigma.h"\n'
    client += "int main(void) {\n" + "".join(f"  (void)&{s};\n" for s in symbols) + "  return 0;\n}\n"
    client += "\n"
    for compiler, lang, standard in [("cc", "c", "c11"), ("c++", "c++", "c++17")]:
        command = [compiler, "-x", lang, "-std=" + standard, "-pedantic-errors",
                   "-Wall", "-Wextra", "-Werror", "-fsyntax-only", "-I", str(path.parent)]
        subprocess.run(command + ["-"], input=client, text=True, check=True)
        subprocess.run(command + [str(path.parent / "client.c")], check=True)


def check_evidence():
    base = json.loads(read(EVIDENCE / "baseline.json"))
    require(base["scope"] == "python-engineering-only" and base["kat_cases"] == 3, "scope")
    require(set(base["by_suite"]) == SUITES, "suite set")
    require(base["totals"] == {"vectors":102, "routes":814, "structural-rejection":36,
                               "full-verification-rejection":12}, "baseline")
    for suite, item in base["by_suite"].items():
        require(item["vectors"] == 34 and item["routes"] == (226 if suite == "WIDE" else 294)
                and item["structural-rejection"] == 12 and item["full-verification-rejection"] == 4, suite)
    cases = list(csv.DictReader(read(EVIDENCE / "windows.csv").splitlines()))
    keys = {(r["suite_id"], int(r["t"]), int(r["k"])) for r in cases}
    require(keys == set(itertools.product(("0x0321","0x0323","0x0324"),range(2,33),range(2,5)))
            and len(cases) == len(keys), "window coverage")
    require(all(0 <= int(r["input_index"]) < 4096 and re.fullmatch("[0-9a-f]{64}", r["wire_sha256"])
                for r in cases), "window recipes")
    c3 = json.loads(read(ROOT / "experiments/plan.json"))["batteries"]["C"]["C3"]
    cells = json.loads(read(EVIDENCE / "codecs.json"))
    expected = set(itertools.product(c3["parsers"], c3["mutation_classes"]))
    require({(c["parser"], c["class"]) for c in cells} == expected and len(cells) == len(expected) == 48,
            "codec cells")
    require(all(c["trials"] == 256 and 0 <= c["accepted"] <= 256
                and (c["class"] == "value" or c["accepted"] == 0) for c in cells)
            and sum(c["accepted"] for c in cells) == 820, "codec counts")
    require(json.loads(read(EVIDENCE / "contracts.json")) == {s:"matched" for s in SUITES}, "contracts")
    large = json.loads(read(EVIDENCE / "large_io.json"))
    require(len(large) == 6 and {(r["suite"],r["size_mib"]) for r in large} ==
            set(itertools.product(SUITES, (64,256))), "large I/O cases")
    for row in large:
        require(row["routes"] == (["bytes","incremental-4096"] if row["size_mib"] == 64
                                 else ["file-snapshot","reader-spool"]), "large I/O routes")
    perf = read(HERE / "PERFORMANCE.md")
    blocks = [int(x) for x in re.findall(r"^\| (?:P[15678]|Archivo público) \| .*? \| (\d+) \|$", perf, re.M)]
    require(blocks == [3*4*20,3*3*5,3*2*2*5,3*2*2*20,2*2*5*20,3*3*5]
            and f"{sum(blocks)} bloques" in perf and f"| {4*sum(blocks)} |" in perf, "performance count")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    require(sys.version_info[:2] == (3,12), "Use CPython 3.12 for the pinned AST output")
    inventory(graph())
    check_evidence()
    header()
    manifest = json.loads(read(EVIDENCE / "manifest.json"))
    actual = {p.relative_to(HERE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in HERE.rglob("*") if p.is_file() and p != EVIDENCE / "manifest.json"
              and "__pycache__" not in p.parts}
    require(actual == manifest["sha256"] and manifest["base"] ==
            "db8d3848a1e0c43d69837d2d9385464c481193df", "plan manifest mismatch")
    print("Plan integrity, source inventory, 29 tasks and 43 C declarations checked.", flush=True)
    if args.replay:
        for name in RECEIPTS:
            actual = invoke(Path(name).stem + ".py")
            expected = read(EVIDENCE / name)
            if name == "baseline.json":
                got, saved = json.loads(actual), json.loads(expected)
                for key in ("runtime", "system", "machine"):
                    got.pop(key)
                    saved.pop(key)
                require(got == saved, name)
            else:
                require(actual == expected, name)
            print("Matched Python receipt:", name, flush=True)
    print("Scope: engineering plan and Python baseline only. Native acceptance pending.")


if __name__ == "__main__":
    main()
