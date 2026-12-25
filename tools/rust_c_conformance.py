"""Compare a linked C client with authenticated original-only public ABI fields."""

import argparse
import hashlib
from pathlib import Path
import subprocess

from conformance.driver import canonical, expected_outputs, verified_file
from conformance.native import materialize_input, selected_cases, sha256
from conformance.generate import source_manifest

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {1: "digest", 2: "context", 3: "header", 4: "window", 5: "binding",
          8: "init_layout", 13: "parameters"}


def parse_response(raw):
    info, direct, fields = None, None, {}
    for row in raw.decode("ascii").splitlines():
        parts = row.split(" ")
        if parts[0] == "info":
            if info is not None or len(parts) != 6:
                raise ValueError("duplicate or malformed C result metadata")
            info = tuple(map(int, parts[1:]))
        elif parts[0] == "direct":
            if direct is not None or len(parts) != 2:
                raise ValueError("duplicate or malformed direct hash")
            direct = bytes.fromhex(parts[1])
        else:
            if len(parts) != 4:
                raise ValueError("malformed C result field")
            key = tuple(map(int, parts[:3]))
            value = bytes.fromhex(parts[3])
            if key in fields or value.hex() != parts[3]:
                raise ValueError("duplicate or noncanonical C result field")
            fields[key] = value
    if info is None:
        raise ValueError("missing C metadata")
    return info, direct, fields


def public_fields(expected, case, trace):
    values = {(field, 0, 0): bytes.fromhex(expected[name]["hex"])
              for field, name in FIELDS.items() if trace or field in (1, 2, 3, 4, 13)}
    if trace:
        for field, name in [(6, "histories"), (7, "states"), (9, "round_layouts")]:
            values.update({(field, index, 0): bytes.fromhex(value["hex"])
                           for index, value in enumerate(expected[name])})
        for index, branches in enumerate(expected["branch_outputs"]):
            values.update({(10, index, branch): bytes.fromhex(value["hex"])
                           for branch, value in enumerate(branches)})
        values[14, 0, 0] = bytes.fromhex(case["input"]["message"]["sha256"])
    return values


def field_difference(wanted, actual):
    if actual.keys() != wanted.keys():
        return {"reason": "field-inventory", "missing": sorted(wanted.keys() - actual.keys()),
                "unexpected": sorted(actual.keys() - wanted.keys())}
    for key, expected in wanted.items():
        value = actual[key]
        if value != expected:
            offset = next((index for index, (left, right) in enumerate(zip(expected, value))
                           if left != right), min(len(expected), len(value)))
            return {"reason": "field-bytes", "field_index_branch": key, "offset": offset,
                    "expected_length": len(expected), "actual_length": len(value),
                    "expected_hex": expected[offset:offset + 32].hex(),
                    "actual_hex": value[offset:offset + 32].hex()}
    return None


def run(binary, destination, group, *, client="C", custody=None):
    destination.mkdir(parents=True, exist_ok=False)
    binary = binary.resolve()
    catalog = ROOT / "conformance/fixtures/cases.jsonl"
    cases = {}
    for scope in ("core", "routes") if group == "both" else (group,):
        manifest, selected = selected_cases(catalog, scope, set())
        for case in selected:
            if case["case_id"] in cases and cases[case["case_id"]] != case:
                raise ValueError("conflicting original case identity")
            cases[case["case_id"]] = case
    expected_count = {"core": 384, "routes": 814, "both": 1096}[group]
    if len(cases) != expected_count:
        raise ValueError("incomplete unique C case matrix")
    byte_cases = {(case["input"]["context_hex"], case["input"]["message"]["sha256"]): case
                  for case in cases.values() if case["route"] == "bytes"}
    reference_cache = {}
    identity = {"binary": sha256(binary), "checker": sha256(Path(__file__)),
                "manifest": sha256(catalog.parent / "manifest.json"),
                "original_sources": source_manifest()}
    extra = {str(Path(path).resolve()): sha256(Path(path)) for path in (custody or ())}
    if extra:
        identity["custody"] = extra
    completed, current = [], "setup"
    disagreement = None
    clean = destination / "empty working directory"
    clean.mkdir()
    raw = destination / "responses"
    raw.mkdir()
    context = destination / "input-context.bin"
    try:
        with (destination / "results.jsonl").open("x") as output:
            for case in cases.values():
                current = case["case_id"]
                sealed = expected_outputs(catalog.parent, case, manifest)
                key = (case["input"]["context_hex"], case["input"]["message"]["sha256"])
                if key not in reference_cache:
                    reference_cache[key] = expected_outputs(catalog.parent, byte_cases[key], manifest)
                expected = reference_cache[key]
                if any(expected[name] != sealed[name] for name in ("context", "digest")):
                    raise ValueError("original route and bytes reference disagree")
                message = materialize_input(case, catalog.parent, manifest, destination)
                context.write_bytes(bytes.fromhex(case["input"]["context_hex"]))
                command = [str(binary), str(context), str(message), case["route"]]
                stdout = raw / f"{len(completed):04d}.stdout"
                stderr = raw / f"{len(completed):04d}.stderr"
                inputs_before = {"context": sha256(context), "message": sha256(message)}
                with stdout.open("xb") as outgoing, stderr.open("xb") as errors:
                    result = subprocess.run(command, cwd=clean, env={"PATH": "", "LANG": "C"},
                                            stdout=outgoing, stderr=errors)
                if inputs_before != {"context": sha256(context), "message": sha256(message)}:
                    raise ValueError("C client changed a borrowed input file")
                if result.returncode:
                    raise ValueError(f"C client status {result.returncode}; full stderr preserved at {stderr.name}")
                if stdout.stat().st_size > 16 << 20:
                    raise ValueError("C result exceeds its bounded transport; full output preserved")
                response = stdout.read_bytes()
                info, direct, actual = parse_response(response)
                trace = case["route"] == "bytes"
                wanted = public_fields(expected, case, trace)
                disagreement = field_difference(wanted, actual)
                if disagreement:
                    raise ValueError("C public fields differ; first disagreement and raw output preserved")
                wanted_info = (case["input"]["suite_id"], expected["target_round"],
                               expected["state_count"], case["input"]["message"]["size"], int(trace))
                if info != wanted_info:
                    raise ValueError(f"C result metadata differs: {info} != {wanted_info}")
                if (trace and direct != wanted[1, 0, 0]) or (not trace and direct is not None):
                    raise ValueError("C direct hash and evaluate differ")
                output.write(canonical({"case_id": current, "status": "ok", "route": case["route"],
                    "info": info, "outputs": {":".join(map(str, key)): value.hex() for key, value in actual.items()},
                    "command": command, "inputs": inputs_before,
                    "stdout": sha256(stdout), "stderr": sha256(stderr)}) + "\n")
                output.flush()
                completed.append(current)
                print(f"{client}-conformance {len(completed)} {current}", flush=True)
        verified_file(catalog.parent, catalog.name, manifest)
        if (sha256(binary) != identity["binary"] or sha256(Path(__file__)) != identity["checker"]
                or sha256(catalog.parent / "manifest.json") != identity["manifest"]
                or source_manifest() != identity["original_sources"]
                or any(sha256(Path(path)) != expected for path, expected in extra.items())):
            raise ValueError("C run custody changed")
        receipt = {"schema": "sigma-c-functional-run-v1", "status": "ok", "group": group,
                   "cases": len(completed), "selected_case_ids": completed, "identity": identity,
                   "results": sha256(destination / "results.jsonl"),
                   "scope": "Actual C client; all public ABI fields, byte hash and operational routes. Internal frames/codecs are accredited separately in Rust."}
        if client != "C":
            receipt["client"] = client
            receipt["scope"] = f"Actual {client} wrapper client using the common C transport/comparator; all public ABI fields and direct byte hash. Internal frames/codecs are accredited separately in Rust."
        (destination / "receipt.json").write_text(canonical(receipt) + "\n")
        return receipt
    except Exception as error:
        (destination / "first-diagnostic.json").write_text(canonical({"case_id": current,
            "completed": completed, "error": str(error), "difference": disagreement,
            "response_index": len(completed)}) + "\n")
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--group", choices=("core", "routes", "both"), default="both")
    args = parser.parse_args()
    print(canonical(run(args.binary, args.run.resolve(), args.group)))
