"""Capture the original C3 codec matrix without recreating its mutations.

Run with the isolated installed reference Python and ``-I -B``. The original
PARSERS calls supply every input, verdict and accepted canonical encoding.
Existing output directories are never overwritten.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import sigma


BASE_COMMIT = "db8d3848a1e0c43d69837d2d9385464c481193df"
ANCHORS = {
    "conformance/fixtures/manifest.json": "48bb4385012542ed001bc05842bfa2025fac8679f7e49e5b09b1ffc357aaff52",
    "docs/rust/checks/codecs.py": "1c57c337cc8593320b8b032d77d054e2c30d42541aa7292529bac97fe0a91c66",
    "docs/rust/evidence/codecs.json": "ebb1cfd82177dfcba4e669ee06003ecc2b02f2c134d288f50ad85220acff89c5",
}
PARSERS = ("context", "binding", "history", "layout-plan", "window", "digest")
CLASSES = (
    "truncate", "extend", "identifier", "field-count", "length",
    "duplicate-or-order", "value", "boundary",
)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def verify_reference(root):
    installed = Path(sigma.__file__).resolve().parent
    if not sys.flags.isolated or not installed.is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Use the installed isolated Python reference with -I -B")
    for relative, expected in ANCHORS.items():
        if sha256((root / relative).read_bytes()) != expected:
            raise ValueError(f"Reference anchor changed: {relative}")
    manifest = json.loads((root / "conformance/fixtures/manifest.json").read_text())
    if manifest["base_commit"] != BASE_COMMIT:
        raise ValueError("Unexpected engineering reference base")
    sources = manifest["source_sha256"]
    installed_count = 0
    for relative, expected in sources.items():
        if sha256((root / relative).read_bytes()) != expected:
            raise ValueError(f"Original source changed: {relative}")
        if relative.startswith("sigma/"):
            if sha256((installed.parent / relative).read_bytes()) != expected:
                raise ValueError(f"Installed reference changed: {relative}")
            installed_count += 1
    return sources, installed_count


def capture_cell(conformity, seed, parser, category):
    original = conformity.PARSERS[parser]
    captured = []

    def capture(raw):
        try:
            value = original(raw)
            canonical = value.to_bytes()
        except (ValueError, TypeError):
            captured.append((raw, False, None))
            raise
        captured.append((raw, True, canonical))
        return value

    with patch.dict(conformity.PARSERS, {parser: capture}):
        result = conformity.mutation_block(seed, parser, category, mutations=256)
    trials = result["trials"]
    if result["status"] != "completed" or len(trials) != 256 or len(captured) != 256:
        raise ValueError(f"Incomplete original mutation cell: {parser}/{category}")
    for index, (trial, (raw, accepted, canonical)) in enumerate(zip(trials, captured)):
        if (trial["index"] != index or trial["sha256"] != sha256(raw)
                or trial["accepted"] != accepted or not trial["satisfied"]
                or (accepted and canonical != raw)):
            raise ValueError(f"Capture differs from original trial: {parser}/{category}/{index}")
    cell = {
        "parser": parser,
        "class": category,
        "trials": len(trials),
        "accepted": sum(trial["accepted"] for trial in trials),
        "sha256": sha256(json.dumps(trials, sort_keys=True, separators=(",", ":")).encode()),
    }
    return captured, cell


def main():
    root = Path(__file__).resolve().parents[1]
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output-dir", type=Path, default=root / "conformance/codec-fixtures")
    args = cli.parse_args()
    sources, installed_count = verify_reference(root)
    plan = json.loads((root / "experiments/plan.json").read_text())["batteries"]["C"]["C3"]
    if (tuple(plan["parsers"]) != PARSERS or tuple(plan["mutation_classes"]) != CLASSES
            or plan["mutations_per_class"] != 256):
        raise ValueError("Original C3 design changed")
    expected_cells = json.loads((root / "docs/rust/evidence/codecs.json").read_text())
    if len(expected_cells) != len(PARSERS) * len(CLASSES):
        raise ValueError("Incomplete frozen codec evidence")

    # sigma has already been loaded from the hash-checked installed package.
    # Only the frozen experiments are imported from this checkout.
    sys.path.insert(0, str(root))
    from experiments import conformity
    if (Path(conformity.__file__).resolve() != root / "experiments/conformity.py"
            or tuple(conformity.PARSERS) != PARSERS
            or tuple(conformity.MUTATION_CLASSES) != CLASSES):
        raise ValueError("Unexpected original mutation implementation")

    folder = args.output_dir.resolve()
    folder.mkdir()
    temporary = folder / "cases.jsonl.incomplete"
    corpus_hash = hashlib.sha256()
    ids_hash = hashlib.sha256()
    byte_count = count = accepted_count = 0
    cells = []
    with temporary.open("xb") as output:
        for parser in PARSERS:
            for category in CLASSES:
                seed = hashlib.sha256(f"sigma-port/check-1/{parser}/{category}".encode()).digest()
                captured, cell = capture_cell(conformity, seed, parser, category)
                if cell != expected_cells[len(cells)]:
                    raise ValueError(f"Frozen codec aggregate differs: {parser}/{category}")
                cells.append(cell)
                for index, (raw, accepted, canonical) in enumerate(captured):
                    case_id = f"codec/{parser}/{category}/{index:03d}"
                    row = {
                        "schema": "sigma-conformance-codec-fixture-v1",
                        "case_id": case_id,
                        "parser": parser,
                        "mutation_class": category,
                        "index": index,
                        "seed": seed.hex(),
                        "input_hex": raw.hex(),
                        "input_sha256": sha256(raw),
                        "expected": {
                            "accepted": accepted,
                            "canonical_hex": canonical.hex() if accepted else None,
                        },
                    }
                    encoded = (json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n").encode()
                    output.write(encoded)
                    corpus_hash.update(encoded)
                    ids_hash.update((case_id + "\n").encode())
                    byte_count += len(encoded)
                    count += 1
                    accepted_count += accepted
                print(f"Captured {parser}/{category}: {cell['accepted']}/256 accepted", flush=True)
    if count != 12288 or cells != expected_cells:
        raise ValueError("Incomplete codec corpus")
    # Recheck sources after acquisition so a concurrent reference edit is fatal.
    verify_reference(root)
    temporary.rename(folder / "cases.jsonl")
    receipt = {
        "schema": "sigma-conformance-codec-manifest-v1",
        "base_commit": BASE_COMMIT,
        "installed_reference": True,
        "candidate_executed": False,
        "capture": "Original experiments.conformity.PARSERS calls inside mutation_block",
        "seed_recipe": "sha256('sigma-port/check-1/{parser}/{mutation_class}')",
        "generator_sha256": sha256(Path(__file__).read_bytes()),
        "anchors_sha256": ANCHORS,
        "source_sha256": sources,
        "validated_source_files": len(sources),
        "validated_installed_sigma_files": installed_count,
        "cases": count,
        "accepted": accepted_count,
        "rejected": count - accepted_count,
        "case_ids_sha256": ids_hash.hexdigest(),
        "cells": cells,
        "files": {"cases.jsonl": {"bytes": byte_count, "sha256": corpus_hash.hexdigest()}},
    }
    with (folder / "manifest.json").open("x") as output:
        output.write(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps({key: receipt[key] for key in ("schema", "cases", "accepted", "rejected", "files")}, sort_keys=True))


if __name__ == "__main__":
    main()
