"""Execute the existing fixed C3 codec conformance matrix, only on the engineering base."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def main():
    from experiments.conformity import mutation_block
    plan = json.loads((ROOT / "experiments/plan.json").read_text())["batteries"]["C"]["C3"]
    cells = []
    for parser in plan["parsers"]:
        for category in plan["mutation_classes"]:
            seed = hashlib.sha256(f"sigma-port/check-1/{parser}/{category}".encode()).digest()
            row = mutation_block(seed, parser, category, mutations=plan["mutations_per_class"])
            trials = row["trials"]
            if row["status"] != "completed" or len(trials) != 256 or not all(t["satisfied"] for t in trials):
                raise RuntimeError((parser, category))
            identity = hashlib.sha256(json.dumps(trials, sort_keys=True, separators=(",", ":")).encode())
            cells.append({"parser": parser, "class": category, "trials": len(trials),
                          "accepted": sum(t["accepted"] for t in trials), "sha256": identity.hexdigest()})
    print(json.dumps(cells, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
