"""Compare complete JSONL results; never evaluate or replace an expectation."""

import argparse
import gzip
import hashlib
import json
from pathlib import Path
import sys

FIXTURE_SCHEMA = "sigma-conformance-fixture-v1"
RESULT_SCHEMA = "sigma-conformance-result-v1"
MAX_RECORD = 16 * 1024 * 1024


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"duplicate JSON key: {key}")
        value[key] = item
    return value


def reject_constant(value):
    raise ValueError(f"non-finite JSON value: {value}")


def strict_json(raw):
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)


def records(path):
    with Path(path).open(encoding="utf-8") as source:
        line_number = 0
        while line := source.readline(MAX_RECORD + 1):
            line_number += 1
            if len(line) > MAX_RECORD:
                raise ValueError(f"{path}:{line_number}: record exceeds {MAX_RECORD} characters")
            try:
                row = strict_json(line)
            except ValueError as error:
                raise ValueError(f"{path}:{line_number}: invalid JSON: {error}") from error
            if not isinstance(row, dict):
                raise ValueError(f"{path}:{line_number}: object required")
            yield row


def verified_file(folder, relative, manifest):
    path = (folder / relative).resolve()
    if not path.is_relative_to(folder.resolve()):
        raise ValueError("expectation escapes the fixture directory")
    entry = manifest["files"][relative]
    size = entry["bytes"]
    if type(size) is not int or size < 0 or path.stat().st_size != size:
        raise ValueError(f"fixture size mismatch before reading: {relative}")
    digest, consumed = hashlib.sha256(), 0
    with path.open("rb") as source:
        while chunk := source.read(65536):
            consumed += len(chunk)
            if consumed > size:
                raise ValueError(f"fixture grew while reading: {relative}")
            digest.update(chunk)
    if consumed != size or digest.hexdigest() != entry["sha256"]:
        raise ValueError(f"fixture integrity mismatch: {relative}")
    return path


def read_manifest(path):
    if path.stat().st_size > MAX_RECORD:
        raise ValueError("manifest exceeds the record limit")
    with path.open(encoding="utf-8") as source:
        raw = source.read(MAX_RECORD + 1)
    if len(raw) > MAX_RECORD:
        raise ValueError("manifest exceeds the record limit")
    return strict_json(raw)


def expected_outputs(folder, case, manifest):
    path = verified_file(folder, case["expected_file"], manifest)
    with gzip.open(path, "rt", encoding="utf-8") as source:
        raw = source.read(MAX_RECORD + 1)
    if len(raw) > MAX_RECORD:
        raise ValueError("expectation exceeds the record limit")
    value = strict_json(raw)
    if not isinstance(value, dict):
        raise ValueError("expectation must be an object")
    return value


def difference(expected, actual, path="outputs"):
    if type(expected) is not type(actual):
        return path
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return path + ".keys"
        for key in sorted(expected):
            if found := difference(expected[key], actual[key], f"{path}.{key}"):
                return found
        return None
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return path + ".length"
        for index, (left, right) in enumerate(zip(expected, actual)):
            if found := difference(left, right, f"{path}[{index}]"):
                return found
        return None
    return None if expected == actual else path


def compare(fixtures, results, engine):
    """Return only the first diagnostic, or the successful case count."""
    if (not isinstance(engine, dict)
            or set(engine) != {"implementation", "artifact_sha256", "source_commit"}
            or any(not isinstance(value, str) or not value for value in engine.values())
            or len(engine["artifact_sha256"]) != 64 or len(engine["source_commit"]) != 40
            or any(c not in "0123456789abcdef" for c in engine["artifact_sha256"] + engine["source_commit"])):
        return {"status": "error", "reason": "invalid-expected-engine"}
    cases = {}
    try:
        folder = Path(fixtures).resolve().parent
        manifest = read_manifest(folder / "manifest.json")
        if not isinstance(manifest, dict) or manifest.get("schema") != "sigma-conformance-manifest-v1":
            raise ValueError("invalid fixture manifest")
        verified_file(folder, Path(fixtures).name, manifest)
        for case in records(fixtures):
            case_id = case.get("case_id")
            if case.get("schema") != FIXTURE_SCHEMA or not isinstance(case_id, str) or not case_id:
                raise ValueError("invalid fixture identity")
            if case_id in cases:
                raise ValueError(f"duplicate fixture {case_id}")
            cases[case_id] = case
        if not cases:
            raise ValueError("empty fixture set")
        seen = set()
        for row in records(results):
            case_id = row.get("case_id")
            if (set(row) != {"schema", "case_id", "engine", "status", "outputs"}
                    or row["schema"] != RESULT_SCHEMA or not isinstance(case_id, str)):
                return {"status": "error", "reason": "invalid-result", "case_id": case_id}
            if case_id in seen:
                return {"status": "error", "reason": "duplicate-result", "case_id": case_id}
            if case_id not in cases:
                return {"status": "error", "reason": "unexpected-result", "case_id": case_id}
            seen.add(case_id)
            if canonical(row["engine"]) != canonical(engine):
                return {"status": "error", "reason": "wrong-engine", "case_id": case_id}
            if row["status"] != "ok":
                return {"status": "error", "reason": "non-success-result", "case_id": case_id}
            expected = expected_outputs(folder, cases[case_id], manifest)
            if path := difference(expected, row["outputs"]):
                return {"status": "error", "reason": "different-result", "case_id": case_id, "path": path}
        if missing := cases.keys() - seen:
            return {"status": "error", "reason": "missing-result", "case_id": next(key for key in cases if key in missing)}
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as error:
        return {"status": "error", "reason": "invalid-input", "detail": str(error)}
    return {"status": "ok", "cases": len(seen)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", required=True, type=Path)
    parser.add_argument("--results", required=True, type=Path)
    parser.add_argument("--engine", required=True, type=Path, help="Trusted run's expected engine identity JSON")
    parser.add_argument("--diagnostic", required=True, type=Path, help="First failure, created exclusively and never replaced")
    args = parser.parse_args(argv)
    if args.diagnostic.exists():
        print("Existing first diagnostic preserved; choose a fresh run directory.", file=sys.stderr)
        return 2
    try:
        engine = strict_json(args.engine.read_text())
        result = compare(args.fixtures, args.results, engine)
    except (OSError, ValueError, RecursionError) as error:
        result = {"status": "error", "reason": "invalid-input", "detail": str(error)}
    if result["status"] != "ok":
        with args.diagnostic.open("x", encoding="utf-8") as target:
            target.write(canonical(result) + "\n")
    print(canonical(result))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
