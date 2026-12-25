"""Extract exact Rust test inputs from frozen fixtures; evaluate no engine."""

import collections
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from conformance.driver import expected_outputs, records, verified_file


def main():
    folder = ROOT / "conformance/fixtures"
    manifest = json.loads((folder / "manifest.json").read_text())
    verified_file(folder, "cases.jsonl", manifest)
    selected = [case for case in records(folder / "cases.jsonl")
                if case["case_class"] in {"original-kat", "engineering-window-coverage"}]
    if len(selected) != 282:
        raise ValueError("expected exactly three original KATs and 279 sealed windows")
    output = Path(__file__).with_name("trajectory-cases.bin")
    provenance = Path(__file__).with_name("trajectory-provenance.json")
    if output.exists() or provenance.exists():
        raise ValueError("preserve existing expectations; extract to a fresh checkout")
    data = bytearray(b"SIGMATJ1")
    def integer(value):
        data.extend(struct.pack(">I", value))
    def blob(value):
        integer(len(value))
        data.extend(value)
    def items(values):
        integer(len(values))
        for value in values:
            blob(bytes.fromhex(value["hex"]))
    integer(len(selected))
    sources = {}
    for case in selected:
        expected = expected_outputs(folder, case, manifest)
        message = case["input"]["message"]
        value = bytes.fromhex(message["hex"])
        if len(value) != message["size"] or hashlib.sha256(value).hexdigest() != message["sha256"]:
            raise ValueError("input integrity mismatch")
        blob(case["case_id"].encode("ascii"))
        blob(value)
        for key in ("context", "binding", "parameters", "init_layout"):
            blob(bytes.fromhex(expected[key]["hex"]))
        for key in ("states", "histories", "round_layouts", "round_bindings"):
            items(expected[key])
        integer(len(expected["branch_outputs"]))
        for group in expected["branch_outputs"]:
            items(group)
        items(expected["fold_frames"])
        for key in ("header", "window", "digest"):
            blob(bytes.fromhex(expected[key]["hex"]))
        sources[case["case_id"]] = {"expected_file": case["expected_file"],
                                     "sha256": manifest["files"][case["expected_file"]]["sha256"]}
    output.write_bytes(data)
    receipt = dict(schema="sigma-trajectory-fixture-extraction-v1", base_commit=manifest["base_commit"],
                   planning_commit=manifest["planning_commit"],
                   fixture_manifest_sha256=hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest(),
                   cases=len(selected), classes=dict(collections.Counter(case["case_class"] for case in selected)),
                   fixture_bytes=len(data), fixture_sha256=hashlib.sha256(data).hexdigest(),
                   sources=sources, candidate_evaluated=False, reference_recomputed=False,
                   format="SIGMATJ1, u32 count, then length-prefixed case id/message/context/binding/parameters/init-layout; counted states/histories/layouts/round-bindings; counted groups of branch outputs; counted fold frames; header/window/digest. Integers and blob lengths are big-endian u32.")
    provenance.write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps({key: receipt[key] for key in ("cases", "fixture_bytes", "fixture_sha256")}, sort_keys=True))


if __name__ == "__main__":
    main()
