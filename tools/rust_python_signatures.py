"""Compare a loaded Python package with every frozen original signature/export."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.rust_freeze import SNAPSHOT


DEFAULT_EXPECTED = ROOT / "docs/rust-implementation/evidence/freeze.json"


def compare(expected: dict, actual: dict) -> dict:
    """Require every original entry verbatim; new implementation bytes may differ."""
    missing_modules = []
    missing_signatures = []
    different_signatures = []
    different_exports = []
    extra_signatures = []
    original_modules = expected["modules"]
    loaded_modules = actual["modules"]
    for name, original in sorted(original_modules.items()):
        loaded = loaded_modules.get(name)
        if loaded is None:
            missing_modules.append(name)
            missing_signatures.extend(
                {"module": name, "name": symbol, "expected": signature}
                for symbol, signature in sorted(original["signatures"].items())
            )
            continue
        for symbol, signature in sorted(original["signatures"].items()):
            if symbol not in loaded["signatures"]:
                missing_signatures.append(
                    {"module": name, "name": symbol, "expected": signature}
                )
            elif loaded["signatures"][symbol] != signature:
                different_signatures.append({
                    "module": name, "name": symbol, "expected": signature,
                    "actual": loaded["signatures"][symbol],
                })
        if loaded["exports"] != original["exports"]:
            different_exports.append({
                "module": name, "expected": original["exports"],
                "actual": loaded["exports"],
            })
        extra_signatures.extend(
            {"module": name, "name": symbol, "actual": signature}
            for symbol, signature in sorted(loaded["signatures"].items())
            if symbol not in original["signatures"]
        )
    passed = not any((missing_modules, missing_signatures,
                      different_signatures, different_exports))
    return {
        "status": "PASS" if passed else "FAIL",
        "expected_modules": len(original_modules),
        "expected_signatures": sum(len(module["signatures"])
                                   for module in original_modules.values()),
        "loaded_original_modules": sum(name in loaded_modules for name in original_modules),
        "missing_modules": missing_modules,
        "missing_signatures": missing_signatures,
        "different_signatures": different_signatures,
        "different_exports": different_exports,
        "additional_implementation_signatures": extra_signatures,
    }


def authenticate_reference(frozen: dict, reference: dict) -> list[dict]:
    """Only original module bytes in an isolated installation may define a baseline."""
    issues = []
    package_root, prefix = reference.get("package_root"), reference.get("prefix")
    if not package_root or not prefix or not Path(package_root).resolve().is_relative_to(Path(prefix).resolve()):
        issues.append({"kind": "reference-origin", "package_root": package_root, "prefix": prefix})
    for name, original in sorted(frozen["modules"].items()):
        loaded = reference["modules"].get(name)
        if loaded is None:
            issues.append({"kind": "reference-missing-module", "module": name})
        elif (loaded["sha256"], loaded["file"]) != (original["sha256"], original["file"]):
            issues.append({"kind": "reference-source-mismatch", "module": name,
                           "expected_sha256": original["sha256"], "actual_sha256": loaded["sha256"],
                           "expected_file": original["file"], "actual_file": loaded["file"]})
    return issues


def interpreter_identity(executable: Path) -> dict:
    code = ("import json,sys; print(json.dumps({"
            "'implementation':sys.implementation.name,'version':list(sys.version_info[:3]),"
            "'cache_tag':sys.implementation.cache_tag,'version_text':sys.version}))")
    return json.loads(subprocess.check_output([str(executable), "-I", "-c", code], text=True, cwd=ROOT))


def capture(executable: Path, modules: list[str], stage_root: Path | None = None) -> tuple[dict, list[dict]]:
    """Use the frozen runtime introspector, with per-module recovery after import failure."""
    def run(names):
        request = {"modules": names, "source_root": str(stage_root) if stage_root else None}
        result = subprocess.run(
            [str(executable), "-I", "-c", SNAPSHOT, json.dumps(request)],
            cwd=ROOT, text=True, capture_output=True, check=False,
        )
        if result.returncode:
            return None, {"modules": names, "returncode": result.returncode,
                          "stderr": result.stderr, "stdout": result.stdout}
        return json.loads(result.stdout), None

    result, error = run(modules)
    if error is None:
        return result, []
    # A missing late module must not conceal the remaining original entries.
    combined, errors = None, []
    for name in modules:
        row, issue = run([name])
        if issue is not None:
            errors.append(issue)
            continue
        if combined is None:
            combined = {**row, "modules": {}}
        elif (combined["package_root"], combined["prefix"]) != (row["package_root"], row["prefix"]):
            raise ValueError("runtime snapshots came from different package locations")
        combined["modules"].update(row["modules"])
    return combined or {"package_root": None, "prefix": None, "modules": {}}, errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--installed-python", type=Path)
    inputs.add_argument("--snapshot", type=Path, help="compare an already preserved runtime snapshot")
    parser.add_argument("--stage-root", type=Path,
                        help="explicit diagnostic only: insert this staging directory in isolated Python")
    parser.add_argument("--reference-python", type=Path,
                        help="original isolated installation on the same Python version as the candidate")
    parser.add_argument("--expected", type=Path, default=DEFAULT_EXPECTED)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("output already exists; preserve the first result")
    if args.stage_root is not None and args.installed_python is None:
        parser.error("--stage-root requires --installed-python")
    if args.reference_python is not None and (args.installed_python is None or args.stage_root is not None):
        parser.error("--reference-python requires an installed candidate, without --stage-root")
    expected_bytes = args.expected.read_bytes()
    frozen = json.loads(expected_bytes)
    expected = frozen["installed"]
    import_errors = []
    identity = None
    if args.snapshot:
        snapshot_bytes = args.snapshot.read_bytes()
        preserved = json.loads(snapshot_bytes)
        actual = preserved.get("actual", preserved)
        provenance = {"snapshot": str(args.snapshot.resolve()),
                      "snapshot_sha256": hashlib.sha256(snapshot_bytes).hexdigest()}
    else:
        identity = interpreter_identity(args.installed_python)
        actual, import_errors = capture(args.installed_python, sorted(expected["modules"]), args.stage_root)
        provenance = {"python": str(args.installed_python.absolute()),
                      "stage_root": str(args.stage_root.resolve()) if args.stage_root else None}
    frozen_comparison = compare(expected, actual)
    result = frozen_comparison
    reference_record = None
    if args.reference_python:
        reference_identity = interpreter_identity(args.reference_python)
        reference, reference_errors = capture(args.reference_python, sorted(expected["modules"]))
        issues = authenticate_reference(expected, reference)
        if {key: identity[key] for key in ("implementation", "version", "cache_tag")} != {
                key: reference_identity[key] for key in ("implementation", "version", "cache_tag")}:
            issues.append({"kind": "interpreter-mismatch", "reference": reference_identity,
                           "candidate": identity})
        reference_record = {
            "python": str(args.reference_python.absolute()), "interpreter": reference_identity,
            "authentication_issues": issues, "import_errors": reference_errors,
            "actual": reference, "frozen_312_to_reference": compare(expected, reference),
        }
        # No signature/default rewriting: compare the byte-authenticated original
        # to the candidate on the same interpreter. Keep all frozen-3.12 drift too.
        result = compare(reference, actual)
        if issues or reference_errors:
            result["status"] = "FAIL"
    package_root, prefix = actual.get("package_root"), actual.get("prefix")
    installed = bool(package_root and prefix and Path(package_root).resolve().is_relative_to(Path(prefix).resolve()))
    if import_errors:
        result["status"] = "FAIL"
    report = {
        "schema": "sigma-python-runtime-signatures-v1",
        "scope": "presence and exact signatures of every frozen entry; exact module __all__",
        "module_sha256_equality_required": False,
        "normalization": "only the frozen stateless SerialDeepBranchBackend default address",
        "expected_file": str(args.expected.resolve()),
        "expected_sha256": hashlib.sha256(expected_bytes).hexdigest(),
        "expected_frozen_signatures": frozen_comparison["expected_signatures"],
        "comparison_baseline": "authenticated-original-same-interpreter" if reference_record else "frozen-original-python-3.12",
        "candidate_interpreter": identity,
        "reference": reference_record,
        "frozen_312_comparison": frozen_comparison,
        "provenance": provenance,
        "installed_origin_under_prefix": installed,
        "installed_acceptance_claimed": (installed and args.stage_root is None
                                         and not args.snapshot and result["status"] == "PASS"),
        "native_engine_acceptance_claimed": False,
        **result,
        "import_errors": import_errors,
        "actual": actual,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: report[key] for key in (
        "status", "expected_modules", "expected_signatures", "loaded_original_modules",
        "installed_origin_under_prefix", "installed_acceptance_claimed",
    )}, sort_keys=True))
    for key in ("missing_modules", "missing_signatures", "different_signatures", "different_exports"):
        for item in report[key]:
            print(f"{key}: {json.dumps(item, sort_keys=True)}")
    if args.stage_root is None and not args.snapshot and not installed:
        print("installed package import did not originate under the interpreter prefix", file=sys.stderr)
        return 1
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
