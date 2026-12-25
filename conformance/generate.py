"""Freeze functional reference outputs from the pinned Python base, never a candidate."""

import argparse
from collections import Counter
import contextlib
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import platform
import runpy
import subprocess
import sys

from conformance.driver import FIXTURE_SCHEMA, canonical

ROOT = Path(__file__).resolve().parents[1]
BASE = "db8d3848a1e0c43d69837d2d9385464c481193df"
PLAN = "a9ea0bf16e8a772f2d5bd6277cb69ba8f082e5a9"


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def source_manifest():
    paths = ["sigma", "reference", "experiments/conformity.py", "experiments/seeds.py",
             "experiments/plan.json", "tests/vectors/test_sigma_vectors.py",
             "specification/test-vectors/conformance-v3-r12-5.json.gz.b64"]
    planning_paths = ["docs/rust/checks", "docs/rust/evidence/baseline.json",
                      "docs/rust/evidence/windows.csv", "docs/rust/evidence/large_io.json"]
    listing = b"".join(subprocess.check_output(["git", "ls-tree", "-r", "-z", commit, "--", *selected], cwd=ROOT)
                       for commit, selected in ((BASE, paths), (PLAN, planning_paths)))
    result = {}
    for row in listing.split(b"\0"):
        if not row:
            continue
        metadata, raw_path = row.split(b"\t", 1)
        path = raw_path.decode()
        data = (ROOT / path).read_bytes()
        blob = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        require(blob == metadata.decode().split()[2], f"Pinned source changed: {path}")
        result[path] = hashlib.sha256(data).hexdigest()
    require(len(result) >= 40, "Incomplete pinned source set")
    return result


def encoded(value):
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, (list, tuple)):
        return [encoded(item) for item in value]
    if isinstance(value, dict):
        return {key: encoded(item) for key, item in value.items()}
    return value


def compressed(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output, gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as zipper:
        zipper.write(data)


def write_expected(folder, name, value):
    relative = f"expected/{name}.json.gz"
    compressed(folder / relative, canonical(encoded(value)).encode())
    return relative


def message_input(folder, name, message, recipe):
    value = {"size": len(message), "sha256": hashlib.sha256(message).hexdigest(), "recipe": recipe}
    if len(message) <= 4097:
        value["hex"] = message.hex()
    else:
        value.update(file=f"inputs/{name}.bin.gz", encoding="gzip")
        compressed(folder / value["file"], message)
    return value


def reference(message, context):
    from reference.sigma_reference import evaluate_suite
    result = evaluate_suite(message, suite_id=int(context.suite_id), salt=context.salt,
                            challenge=context.challenge, application_context=context.application_context)
    require(result.pop("message") == message, "Reference input mismatch")
    require(result["context"] == context.to_bytes(), "Reference context mismatch")
    return result


def fixture(case_id, kind, source, context, message, expected_file, route):
    return dict(schema=FIXTURE_SCHEMA, case_id=case_id, case_class=kind,
                provenance=dict(base_commit=BASE, oracle=source),
                input=dict(suite_id=int(context.suite_id), context_hex=context.to_bytes().hex(),
                           salt_hex=context.salt.hex(), challenge_hex=context.challenge.hex(),
                           application_context_hex=context.application_context.hex(), message=message),
                route=route, expected_file=expected_file)


def generate(folder):
    require(__debug__, "Run without -O: original KATs use assertions")
    sources = source_manifest()
    require(not folder.exists(), "Use a new output directory; frozen expectations are never overwritten")
    folder.mkdir(parents=True)
    sys.path.insert(0, str(ROOT))
    import sigma
    from sigma import Context, Suite
    from experiments.conformity import (_message, _retained, check_route, context_from_seed,
                                         negative_cases)
    require(Path(sigma.__file__).resolve() == ROOT / "sigma/__init__.py", "Wrong Python package")
    seed = runpy.run_path(str(ROOT / "docs/rust/checks/baseline.py"))["seed"]
    kat = runpy.run_path(str(ROOT / "tests/vectors/test_sigma_vectors.py"))
    kat["test_r125_corpus_covers_all_history_suites_and_kats"]()
    kat["test_r125_corpus_matches_productive_digest_and_history"]()
    cases = []
    for original in kat["_document"]()["cases"]:
        suite = Suite(int(original["suite_id"], 16))
        context = Context.for_suite(suite, salt=bytes.fromhex(original["salt_hex"]),
                                    challenge=bytes.fromhex(original["challenge_hex"]),
                                    application_context=bytes.fromhex(original["application_context_hex"]))
        message = bytes.fromhex(original["message_hex"])
        ref = reference(message, context)
        require(ref["digest"].hex() == original["digest_hex"], "Independent reference differs from historical KAT")
        name = f"kat/{int(suite):04x}"
        expected = write_expected(folder, name, ref)
        data = message_input(folder, name, message, {"kind": "original-kat", "suite_id": original["suite_id"]})
        cases.append(fixture(name, "original-kat", "historical-KAT-and-independent-reference", context, data, expected, "bytes"))

    settings = json.loads((ROOT / "experiments/plan.json").read_text())["batteries"]["C"]
    counts, fingerprint, by_suite = Counter(), hashlib.sha256(), {}
    for suite in Suite:
        suite_counts, pairs = Counter(), set()
        for size in settings["C1"]["sizes"]:
            for index in range(2):
                key = f"{int(suite):04x}/{size}/{index}"
                material = seed(key)
                message, context = _message(material, size, index), context_from_seed(material, suite)
                ref = reference(message, context)
                pairs.add((ref["target_round"], ref["state_count"]))
                suite_counts["vectors"] += 1
                name = "baseline/" + key
                expected = write_expected(folder, name, ref)
                digest_expected = write_expected(folder, name + "-digest", {"context": ref["context"], "digest": ref["digest"]})
                data = message_input(folder, name, message, dict(kind="baseline-seedstream-v1", seed_hex=material.hex(),
                                      size=size, input_index=index, source="experiments/conformity.py::_message"))
                vector = dict(seed=material.hex(), suite_id=int(suite), size=size, input_index=index,
                              message_sha256=data["sha256"], context_hex=context.to_bytes().hex(),
                              digest_hex=ref["digest"].hex(), reference=_retained(ref))
                routes = ["bytes", "file", "reader-4096", "reader-65536", "incremental-4096", "incremental-1048576"]
                if size in settings["C2"]["one_byte_sizes"]:
                    routes.append("incremental-1")
                if suite != Suite.WIDE and index == 0:
                    routes.extend(settings["C2"]["parallel"]["backends"])
                for route in routes:
                    result = check_route(vector, route)
                    require(result["equal"], (key, result))
                    if route == "bytes":
                        require(len(result["intermediate_checks"]) == 25, "Intermediate check set changed")
                    suite_counts["routes"] += 1
                    fingerprint.update((key + "/" + route + "/" + result["digest_sha256"] + "\n").encode())
                    cases.append(fixture(name + "/" + route, "engineering-independent-reference",
                                 "reference/sigma_reference.py::evaluate_suite", context, data,
                                 expected if route == "bytes" else digest_expected, route))
        negatives = negative_cases(seed(suite.name), suite)
        require(negatives["status"] == "completed", "Original negative checks failed")
        for row in negatives["cases"]:
            require(row["satisfied"], row["case"])
            suite_counts[row["contract"]] += 1
        counts.update(suite_counts)
        by_suite[suite.name] = {**suite_counts, "distinct_t_k": len(pairs),
                               "min_r": min(t + k - 1 for t, k in pairs), "max_r": max(t + k - 1 for t, k in pairs)}
    baseline = dict(totals=dict(counts), route_fingerprint=fingerprint.hexdigest(), by_suite=by_suite, kat_cases=3)
    original_baseline = json.loads((ROOT / "docs/rust/evidence/baseline.json").read_text())
    require(all(baseline[key] == original_baseline[key] for key in baseline), "Baseline receipt differs")
    print("Baseline: 102 vectors, 814 routes, 48 negative checks reproduced", flush=True)

    # Replay the sealed input indices instead of choosing any case from a candidate.
    for row in csv.DictReader((ROOT / "docs/rust/evidence/windows.csv").open()):
        suite, index = Suite(int(row["suite_id"], 16)), int(row["input_index"])
        context = Context.for_suite(suite, salt=b"\0port", challenge=b"\xff", application_context=b"engineering/window")
        message = b"window-test/" + index.to_bytes(4, "big")
        ref = reference(message, context)
        require((ref["target_round"], ref["state_count"]) == (int(row["t"]), int(row["k"])), "Window recipe changed")
        require(hashlib.sha256(ref["digest"]).hexdigest() == row["wire_sha256"], "Window receipt differs")
        trace = sigma.evaluate(message, context)
        digest = sigma.hash_bytes(message, context)
        require(digest.to_bytes() == ref["digest"], "Window production differs")
        require(trace.window.states == trace.states[int(row["t"]):int(row["t"]) + int(row["k"])], "Window indices differ")
        require(len(trace.states) == len(trace.histories) == int(row["t"]) + int(row["k"]), "Window trace length differs")
        require(len(trace.round_layouts) == int(row["t"]) + int(row["k"]) - 1, "Window transition count differs")
        require(sigma.verify(message, digest, expected_context=context), "Window verification differs")
        name = f"windows/{int(suite):04x}/{row['t']}/{row['k']}"
        data = message_input(folder, name, message, dict(kind="sealed-window-index-v1", input_index=index))
        cases.append(fixture(name, "engineering-window-coverage", "independent-reference-and-sealed-window-recipe",
                     context, data, write_expected(folder, name, ref), "bytes"))
    require(sum(case["case_class"] == "engineering-window-coverage" for case in cases) == 279, "Incomplete windows")
    print("Windows: 279 sealed recipes reproduced", flush=True)

    # Observe complete returned objects while the unchanged original script checks its two routes.
    observed, original_methods = [], {}
    def observe(method):
        def capture(*args, **kwargs):
            digest = method(*args, **kwargs)
            observed.append(digest)
            return digest
        return capture
    try:
        for name in ("hash_bytes", "hash_file", "hash_reader"):
            original_methods[name] = getattr(sigma, name)
            setattr(sigma, name, observe(original_methods[name]))
        original_methods["finalize"] = sigma.Hasher.finalize
        sigma.Hasher.finalize = observe(original_methods["finalize"])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            runpy.run_path(str(ROOT / "docs/rust/checks/large_io.py"))["main"]()
        large_receipt = json.loads(output.getvalue())
    finally:
        for name, method in original_methods.items():
            if name == "finalize":
                sigma.Hasher.finalize = method
            else:
                setattr(sigma, name, method)
    require(large_receipt == json.loads((ROOT / "docs/rust/evidence/large_io.json").read_text()), "Large-I/O receipt differs")
    require(len(observed) == 12, "Large-I/O route count differs")
    for index, row in enumerate(large_receipt):
        digest, replay = observed[index * 2:index * 2 + 2]
        require(digest.to_bytes() == replay.to_bytes(), "Large-I/O full bytes differ")
        name = f"large-io/{int(digest.context.suite_id):04x}/{row['size_mib']}"
        expected = write_expected(folder, name, dict(context=digest.context.to_bytes(), digest=digest.to_bytes(),
                                   header=digest.header.to_bytes(), window=digest.window.to_bytes(),
                                   parameters=digest.header.parameters.to_bytes()))
        message = dict(size=row["size_mib"] * (1 << 20), sha256=row["input_sha256"],
                       recipe=dict(kind="large-io-shake-pages-v1", page_bytes=1 << 20,
                                   page_count=row["size_mib"], prefix_hex=b"sigma-port-io/".hex(),
                                   suffix="zero-based-page-index-u8", source="docs/rust/checks/large_io.py"))
        for route in row["routes"]:
            cases.append(fixture(name + "/" + route, "engineering-large-operational", "pinned-original-Python-two-routes",
                         digest.context, message, expected, route))
    print("Large I/O: 12 routes, complete digest bytes captured", flush=True)

    with (folder / "cases.jsonl").open("x", encoding="utf-8") as target:
        for case in cases:
            target.write(canonical(case) + "\n")
    files = {str(path.relative_to(folder)): dict(bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
             for path in sorted(folder.rglob("*")) if path.is_file()}
    manifest = dict(schema="sigma-conformance-manifest-v1", base_commit=BASE, planning_commit=PLAN,
                    scope="functional-engineering-only-no-candidate-no-scientific-acquisition",
                    source_sha256=sources, cases=len(cases), classes=dict(Counter(case["case_class"] for case in cases)),
                    runtime=dict(python=platform.python_version(), system=platform.system(), machine=platform.machine()),
                    baseline_reproduction=baseline, large_io_reproduction=large_receipt,
                    candidate_validated=False, independent_acceptance="PENDING", files=files)
    (folder / "manifest.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    print(json.dumps({"cases": len(cases), "classes": manifest["classes"], "files": len(files)}, sort_keys=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    generate(parser.parse_args().output.resolve())


if __name__ == "__main__":
    main()
