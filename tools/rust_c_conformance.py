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


def result_info(expected, case, trace):
    if "target_round" in expected:
        target, count = expected["target_round"], expected["state_count"]
    else:
        parameters = bytes.fromhex(expected["parameters"]["hex"])
        if (len(parameters) != 42 or parameters[:20] != b"SIGMA3TP\x00\x03\x00\x00\x00\x1c\x00\x01\x00\x00\x00\x08"
                or parameters[28:34] != b"\x00\x02\x00\x00\x00\x08"):
            raise ValueError("unsupported sealed parameter envelope")
        target, count = int.from_bytes(parameters[20:28], "big"), int.from_bytes(parameters[34:42], "big")
    return (case["input"]["suite_id"], target, count, case["input"]["message"]["size"], int(trace))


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


def run_negatives(binary, destination, *, custody=()):
    # Import after this module loads: the wrapper checker also uses our field transport.
    from tools.rust_wrapper_conformance import negative_fixtures

    destination = Path(destination).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    binary = Path(binary).resolve()
    manifest, fixtures = negative_fixtures()
    paths = (binary, Path(__file__), ROOT / "tools/rust_wrapper_conformance.py",
             ROOT / "conformance/c/producer.c", ROOT / "crates/sigma-ffi/include/sigma.h",
             ROOT / "conformance/negative-fixtures/manifest.json",
             ROOT / "conformance/negative-fixtures/cases.bin", *map(Path, custody))
    identities = {str(path.resolve()): sha256(path) for path in paths}
    original = source_manifest()
    inputs = destination / "inputs"
    raw = destination / "responses"
    clean = destination / "empty"
    for folder in (inputs, raw, clean):
        folder.mkdir()
    completed, current, difference = [], "setup", None
    rows = 0
    with (destination / "results.jsonl").open("x") as output:
        def write(name, data):
            path = inputs / name.replace("/", "-")
            with path.open("xb") as stream:
                stream.write(data)
            return path

        def command(case_id, arguments, borrowed, expected):
            nonlocal current, difference, rows
            current, difference = case_id, None
            before = {str(path): sha256(path) for path in borrowed}
            stdout = raw / f"{rows:04d}.stdout"
            stderr = raw / f"{rows:04d}.stderr"
            argv = [str(binary), *map(str, arguments)]
            with stdout.open("xb") as outgoing, stderr.open("xb") as errors:
                process = subprocess.run(argv, cwd=clean, env={"PATH": "", "LANG": "C"},
                                         stdout=outgoing, stderr=errors)
            rows += 1
            unchanged = before == {str(path): sha256(path) for path in borrowed}
            bounded = stdout.stat().st_size <= 16 << 20
            response = stdout.read_bytes() if bounded else None
            # Preserve the command before checking status, borrowed inputs or response bytes.
            output.write(canonical({"case_id": case_id, "command": argv,
                "status": process.returncode, "inputs": before,
                "expected_stdout_hex": expected.hex(),
                "verdict": "PASS" if unchanged and process.returncode == 0 and response == expected else "FAIL",
                "stdout": sha256(stdout), "stderr": sha256(stderr)}) + "\n")
            output.flush()
            if not unchanged:
                raise ValueError("C client changed a borrowed negative input")
            if process.returncode:
                raise ValueError("C negative command failed; full streams preserved")
            if not bounded:
                raise ValueError("C negative result exceeds bounded transport")
            difference = field_difference({(0, 0, 0): expected}, {(0, 0, 0): response})
            if difference:
                raise ValueError("C original negative verdict differs; first offset preserved")
            completed.append(case_id)
            print(f"C-negative {len(completed)} {case_id}", flush=True)

        try:
            for fixture in fixtures:
                for case_id, wire in fixture["structural"]:
                    evidence = write(case_id, wire)
                    command(case_id, ["--inspect", 1, evidence], (evidence,), b"status 2\n")
                for case_id, altered, wire, expected_context in fixture["full"]:
                    message = write(case_id + "-message", altered)
                    evidence = write(case_id + "-wire", wire)
                    context = write(case_id + "-context", expected_context)
                    command(case_id, ["--verify", context, message, 1, evidence],
                            (context, message, evidence), b"status 0\nmatch 0\n")
            if completed != manifest["cases"] or rows != 48:
                raise ValueError("incomplete original C rejection matrix")
            if (source_manifest() != original
                    or any(sha256(Path(path)) != digest for path, digest in identities.items())):
                raise ValueError("C original negative run custody changed")
            receipt = {"schema": "sigma-c-original-negatives-v1", "status": "ok",
                "cases": len(completed), "syntax_rejections": 36, "verification_mismatches": 12,
                "selected_case_ids": completed, "identity": identities,
                "original_sources": original, "results": sha256(destination / "results.jsonl")}
            (destination / "receipt.json").write_text(canonical(receipt) + "\n")
            return receipt
        except Exception as error:
            (destination / "first-diagnostic.json").write_text(canonical({"case_id": current,
                "completed": completed, "error": str(error), "difference": difference,
                "response_index": rows - 1}) + "\n")
            raise


def run(binary, destination, group, *, client="C", custody=None):
    destination.mkdir(parents=True, exist_ok=False)
    binary = binary.resolve()
    catalog = ROOT / "conformance/fixtures/cases.jsonl"
    cases = {}
    scopes = {"both": ("core", "routes"), "all": ("core", "routes", "large")}.get(group, (group,))
    for scope in scopes:
        manifest, selected = selected_cases(catalog, scope, set())
        for case in selected:
            if case["case_id"] in cases and cases[case["case_id"]] != case:
                raise ValueError("conflicting original case identity")
            cases[case["case_id"]] = case
    expected_count = {"core": 384, "routes": 814, "both": 1096, "large": 12, "all": 1108}[group]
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
                large = case["case_class"] == "engineering-large-operational"
                key = (case["input"]["context_hex"], case["input"]["message"]["sha256"])
                if large:
                    expected = sealed
                else:
                    if key not in reference_cache:
                        reference_cache[key] = expected_outputs(catalog.parent, byte_cases[key], manifest)
                    expected = reference_cache[key]
                if any(expected[name] != sealed[name] for name in ("context", "digest")):
                    raise ValueError("original route and bytes reference disagree")
                message = materialize_input(case, catalog.parent, manifest, destination)
                context.write_bytes(bytes.fromhex(case["input"]["context_hex"]))
                route = {"bytes": "bytes-untraced", "file-snapshot": "file",
                         "reader-spool": "reader-1048576"}.get(case["route"], case["route"]) if large else case["route"]
                command = [str(binary), str(context), str(message), route]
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
                trace = case["route"] == "bytes" and not large
                wanted = public_fields(expected, case, trace)
                disagreement = field_difference(wanted, actual)
                if disagreement:
                    raise ValueError("C public fields differ; first disagreement and raw output preserved")
                wanted_info = result_info(expected, case, trace)
                if info != wanted_info:
                    raise ValueError(f"C result metadata differs: {info} != {wanted_info}")
                if ((case["route"] == "bytes" and direct != wanted[1, 0, 0])
                        or (case["route"] != "bytes" and direct is not None)):
                    raise ValueError("C direct hash and evaluate differ")
                output.write(canonical({"case_id": current, "status": "ok", "route": case["route"],
                    "info": info, "outputs": {":".join(map(str, key)): value.hex() for key, value in actual.items()},
                    "command": command, "inputs": inputs_before,
                    "stdout": sha256(stdout), "stderr": sha256(stderr)}) + "\n")
                output.flush()
                completed.append(current)
                print(f"{client}-conformance {len(completed)} {current}", flush=True)
        negatives = None
        if client == "C":
            current = "original-negatives"
            negatives = run_negatives(binary, destination / "original-negatives", custody=custody or ())
        verified_file(catalog.parent, catalog.name, manifest)
        if (sha256(binary) != identity["binary"] or sha256(Path(__file__)) != identity["checker"]
                or sha256(catalog.parent / "manifest.json") != identity["manifest"]
                or source_manifest() != identity["original_sources"]
                or any(sha256(Path(path)) != expected for path, expected in extra.items())):
            raise ValueError("C run custody changed")
        receipt = {"schema": "sigma-c-functional-run-v1", "status": "ok", "group": group,
                   "cases": len(completed), "selected_case_ids": completed, "identity": identity,
                   "large_cases": sum(case["case_class"] == "engineering-large-operational" for case in cases.values()),
                   "results": sha256(destination / "results.jsonl"),
                   "scope": "Actual C client; all public ABI fields, byte hash and operational routes. Internal frames/codecs are accredited separately in Rust."}
        if client != "C":
            receipt["client"] = client
            receipt["scope"] = f"Actual {client} wrapper client using the common C transport/comparator; all public ABI fields and direct byte hash. Internal frames/codecs are accredited separately in Rust."
        if negatives is not None:
            receipt["original_negative_ids"] = negatives["selected_case_ids"]
            receipt["negative_cases"] = negatives["cases"]
            receipt["negative_receipt"] = sha256(destination / "original-negatives/receipt.json")
            receipt["scope"] += " Exact original 36 syntax rejections and 12 full-verification mismatches are included."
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
    parser.add_argument("--group", choices=("core", "routes", "both", "large", "all"), default="all")
    args = parser.parse_args()
    print(canonical(run(args.binary, args.run.resolve(), args.group)))
