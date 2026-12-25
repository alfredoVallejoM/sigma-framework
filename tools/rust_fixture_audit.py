"""Independently audit frozen fixtures without evaluating the Rust candidate.

Run with the isolated, installed Python reference, not a candidate binding.
"""

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import sys

from sigma.binding import TrajectoryParameters
from sigma.outputs.digest import Digest
from sigma.spec.context import Context


def sha256_file(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(65536):
            value.update(chunk)
    return value.hexdigest()


def require(condition, label):
    if not condition:
        raise ValueError(label)


def audit(root):
    import sigma
    require(sys.prefix != sys.base_prefix, "reference must run in an isolated environment")
    installed = Path(sigma.__file__).resolve().parent
    require(installed.is_relative_to(Path(sys.prefix).resolve()), "reference must be installed")
    folder = root / "conformance/fixtures"
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    actual = {str(p.relative_to(folder)) for p in folder.rglob("*") if p.is_file()}
    require(actual == set(manifest["files"]) | {"manifest.json"}, "fixture file set")
    for relative, entry in manifest["files"].items():
        path = folder / relative
        require(path.stat().st_size == entry["bytes"], f"size: {relative}")
        require(sha256_file(path) == entry["sha256"], f"sha256: {relative}")
    for relative, expected in manifest["source_sha256"].items():
        require(sha256_file(root / relative) == expected, f"oracle source: {relative}")
        if relative.startswith("sigma/"):
            require(sha256_file(installed / relative.removeprefix("sigma/")) == expected,
                    f"installed oracle source: {relative}")

    with (folder / "cases.jsonl").open() as catalog:
        cases = [json.loads(line) for line in catalog]
    require(len(cases) == len({case["case_id"] for case in cases}) == 1108, "case identity")
    counts = dict(Counter(case["case_class"] for case in cases))
    require(counts == manifest["classes"], "case classes")
    expected_cache, messages, windows = {}, {}, set()
    for case in cases:
        item = case["input"]
        context = Context.from_bytes(bytes.fromhex(item["context_hex"]))
        require(context.to_bytes().hex() == item["context_hex"], "context canonical encoding")
        require(int(context.suite_id) == item["suite_id"], "context suite")
        for field in ("salt", "challenge", "application_context"):
            require(getattr(context, field).hex() == item[field + "_hex"], f"context {field}")
        relative = case["expected_file"]
        if relative not in expected_cache:
            with gzip.open(folder / relative, "rt") as source:
                expected_cache[relative] = json.load(source)
        expected = expected_cache[relative]
        wire = bytes.fromhex(expected["digest"]["hex"])
        digest = Digest.from_bytes(wire)
        require(digest.to_bytes() == wire, "digest canonical encoding")
        require(digest.context == context, "expected context")
        require(expected["context"]["hex"] == item["context_hex"], "oracle context bytes")
        if "parameters" in expected:
            parameters = TrajectoryParameters.from_bytes(bytes.fromhex(expected["parameters"]["hex"]))
            require(digest.header.parameters == parameters, "parameters")
        if "states" in expected:
            t, k = digest.window.parameters.target_round, digest.window.parameters.state_count
            states = tuple(bytes.fromhex(value["hex"]) for value in expected["states"])
            require(digest.window.states == states[t:t + k], "public window in full trace")
        if case["case_class"] == "engineering-window-coverage":
            _, suite, t, k = case["case_id"].split("/")
            require((digest.header.parameters.target_round, digest.header.parameters.state_count)
                    == (int(t), int(k)), "window recipe shape")
            windows.add((int(suite, 16), int(t), int(k)))
        message = item["message"]
        identity = json.dumps(message, sort_keys=True, separators=(",", ":"))
        if identity in messages:
            continue
        value = hashlib.sha256()
        if "hex" in message:
            raw = bytes.fromhex(message["hex"])
            size = len(raw)
            value.update(raw)
        elif "file" in message:
            size = 0
            with gzip.open(folder / message["file"], "rb") as source:
                while chunk := source.read(65536):
                    size += len(chunk)
                    value.update(chunk)
        else:
            recipe = message["recipe"]
            require(recipe["kind"] == "large-io-shake-pages-v1", "large recipe")
            require(recipe["page_bytes"] == 1048576 and recipe["page_count"] in (64, 256),
                    "sealed page dimensions")
            size = 0
            for index in range(recipe["page_count"]):
                page = hashlib.shake_256(bytes.fromhex(recipe["prefix_hex"]) + bytes([index])).digest(1048576)
                size += len(page)
                value.update(page)
        require(size == message["size"] and value.hexdigest() == message["sha256"], "message recipe")
        messages[identity] = True
    require(windows == {(s, t, k) for s in (0x0321, 0x0323, 0x0324)
                        for t in range(2, 33) for k in range(2, 5)}, "279 legal windows")
    return dict(schema="sigma-rust-fixture-independent-audit-v1", status="pass",
                manifest_sha256=sha256_file(manifest_path), files=len(actual),
                cases=len(cases), classes=counts, expectations=len(expected_cache),
                validated_message_descriptors=len(messages), window_shapes=len(windows),
                installed_reference=True, rust_candidate_executed=False,
                full_phase_acceptance=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = audit(args.root.resolve())
    result["audit_source_sha256"] = sha256_file(Path(__file__))
    with args.output.open("x") as output:
        json.dump(result, output, indent=2, sort_keys=True)
        output.write("\n")
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
