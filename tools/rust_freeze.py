"""Bind the Rust port to its frozen Python sources and a clean installed package."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
BASE = "db8d3848a1e0c43d69837d2d9385464c481193df"

SNAPSHOT = r'''
import importlib, inspect, json, pathlib, re, sys
request = json.loads(sys.argv[1])
if request.get("source_root"):
    sys.path.insert(0, request["source_root"])
import sigma
root = pathlib.Path(sigma.__file__).resolve().parent
result = {}
def signature(value):
    # This stateless default backend has a different address in each interpreter.
    return re.sub(
        r"(<sigma\.backends\.branches\.SerialDeepBranchBackend object) at 0x[0-9a-f]+>",
        r"\1>", str(inspect.signature(value)),
    )
for name in request["modules"]:
    module = importlib.import_module(name)
    members = {}
    for symbol, value in vars(module).items():
        if not (inspect.isfunction(value) or inspect.isclass(value)):
            continue
        if getattr(value, "__module__", None) != name:
            continue
        try:
            members[symbol] = signature(value)
        except (ValueError, TypeError):
            members[symbol] = None
        if inspect.isclass(value):
            for method, raw in vars(value).items():
                if isinstance(raw, (staticmethod, classmethod)):
                    raw = raw.__func__
                if inspect.isfunction(raw):
                    members[symbol + "." + method] = signature(raw)
    result[name] = {
        "file": str(pathlib.Path(module.__file__).resolve().relative_to(root)),
        "sha256": __import__("hashlib").sha256(pathlib.Path(module.__file__).read_bytes()).hexdigest(),
        "exports": getattr(module, "__all__", None),
        "signatures": members,
    }
print(json.dumps({"package_root":str(root),"prefix":sys.prefix,"modules":result},sort_keys=True))
'''


def snapshot(executable, modules, source_root=None):
    request = {"modules": modules, "source_root": source_root}
    raw = subprocess.check_output(
        [str(executable), "-I", "-c", SNAPSHOT, json.dumps(request)],
        cwd=ROOT, text=True,
    )
    return json.loads(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-python", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("output already exists; preserve the first result")
    raw = subprocess.check_output(
        [sys.executable, "-B", "docs/rust/checks/inventory.py"], cwd=ROOT, text=True
    )
    expected = (ROOT / "docs/rust/evidence/inventory.jsonl").read_text()
    if raw != expected:
        raise ValueError("frozen inventory differs")
    rows = [json.loads(line) for line in raw.splitlines()]
    modules = []
    for row in rows:
        path = row["path"]
        original = subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT)
        if hashlib.sha256(original).hexdigest() != row["sha256"]:
            raise ValueError(f"source differs from pinned base: {path}")
        if path.startswith("sigma/"):
            name = path[:-3].replace("/", ".")
            modules.append(name.removesuffix(".__init__"))
    source = snapshot(sys.executable, modules, str(ROOT))
    installed = snapshot(args.installed_python, modules)
    if source["modules"] != installed["modules"]:
        raise ValueError("installed module bytes, exports or runtime signatures differ")
    if not Path(installed["package_root"]).is_relative_to(Path(installed["prefix"])):
        raise ValueError("installed import did not originate in the isolated environment")
    result = {
        "schema": "sigma-rust-source-freeze-v1",
        "base_commit": BASE,
        "plan_commit": "a9ea0bf16e8a772f2d5bd6277cb69ba8f082e5a9",
        "inventory_files": len(rows),
        "inventory_sha256": hashlib.sha256(raw.encode()).hexdigest(),
        "source": source,
        "installed": installed,
        "matches": True,
        "signature_normalization": "Only interpreter addresses of the stateless SerialDeepBranchBackend default are omitted; default type and source bytes still match.",
        "scientific_acquisition_performed": False,
        "native_acceptance_claimed": False,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(f"Frozen {len(rows)} files and {len(modules)} installed module contracts match.")


if __name__ == "__main__":
    main()
