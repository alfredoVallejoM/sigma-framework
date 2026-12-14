#!/usr/bin/env python3
"""Run the authoritative local Sigma validation gate in isolated work areas."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import venv
from dataclasses import asdict, dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
COVERAGE_TARGETS = {
    "core_formats": (("sigma/spec", "sigma/validation.py"), 95.0),
    "history_feedback": (
        (
            "sigma/binding/history.py",
            "sigma/layout/history.py",
            "sigma/rounds/framing.py",
            "sigma/rounds/trajectory.py",
        ),
        90.0,
    ),
    "release_tooling": (
        ("scripts/fuzz_codecs.py", "scripts/generate_corpus.py", "scripts/release_artifacts.py"),
        85.0,
    ),
}
ACTIVE_SCRIPTS = (
    "scripts/validate_project.py",
    "scripts/fuzz_codecs.py",
    "scripts/fuzz_atheris.py",
    "scripts/generate_corpus.py",
    "scripts/release_artifacts.py",
    "scripts/check_paper_plan.py",
)


def engineering_sources() -> dict[str, str]:
    # One authority owns the scientific/normative contract. The gate also
    # binds every Python input covered by its lint, types, compile and tests.
    from experiments.runner import source_manifest

    sources = source_manifest()
    paths = [
        p
        for name in ("sigma", "reference", "tests", "experiments")
        for p in (PROJECT_ROOT / name).rglob("*.py")
    ]
    paths += [PROJECT_ROOT / name for name in ACTIVE_SCRIPTS]
    if any(not p.is_file() or p.is_symlink() for p in paths):
        raise ValueError("engineering sources must be regular files without symlinks")
    sources.update(
        {
            p.relative_to(PROJECT_ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(set(paths))
        }
    )
    return dict(sorted(sources.items()))


@dataclass(frozen=True)
class StageResult:
    name: str
    command: list[str]
    seconds: float
    returncode: int


def _run(
    name: str,
    command: list[str],
    *,
    cwd: Path = PROJECT_ROOT,
    env: dict[str, str] | None = None,
) -> StageResult:
    started = time.monotonic()
    completed = subprocess.run(command, cwd=cwd, env=env, check=False)
    result = StageResult(name, command, time.monotonic() - started, completed.returncode)
    if completed.returncode != 0:
        raise RuntimeError(f"gate stage failed: {name} (exit {completed.returncode})")
    return result


def _coverage_percent(report: dict[str, object], paths: tuple[str, ...]) -> float:
    files = report.get("files")
    if not isinstance(files, dict):
        raise ValueError("coverage JSON has no files object")
    covered = 0
    statements = 0
    for name, value in files.items():
        if not isinstance(name, str) or not any(
            name == path or name.startswith(path + "/") for path in paths
        ):
            continue
        if not isinstance(value, dict) or not isinstance(value.get("summary"), dict):
            raise ValueError(f"invalid coverage entry: {name}")
        summary = value["summary"]
        covered += int(summary["covered_lines"])
        statements += int(summary["num_statements"])
    if statements == 0:
        raise ValueError(f"coverage group contains no statements: {paths}")
    return covered * 100.0 / statements


def _check_coverage(path: Path) -> dict[str, float]:
    report = json.loads(path.read_text(encoding="utf-8"))
    measured = {
        label: _coverage_percent(report, paths)
        for label, (paths, _minimum) in COVERAGE_TARGETS.items()
    }
    failed = {
        label: (measured[label], minimum)
        for label, (_paths, minimum) in COVERAGE_TARGETS.items()
        if measured[label] < minimum
    }
    if failed:
        details = ", ".join(
            f"{label}={actual:.2f}% < {minimum:.2f}%" for label, (actual, minimum) in failed.items()
        )
        raise RuntimeError(f"coverage targets not met: {details}")
    measured["overall_observed"] = _coverage_percent(
        report, ("sigma", "experiments", "scripts", "reference")
    )
    return measured


def _check_artifact_cleanliness() -> None:
    completed = subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all", "--ignored"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    forbidden = []
    for line in completed.stdout.splitlines():
        path = line[3:].removesuffix("/")
        if (
            path == "build"
            or path.startswith(("build/", "dist/", "htmlcov/"))
            or path.endswith(".egg-info")
            or ".egg-info/" in path
            or path in {".coverage", "coverage.json"}
        ):
            forbidden.append(path)
    if forbidden:
        raise RuntimeError(f"accidental project artifacts detected: {sorted(forbidden)}")


def _check_wheel_contents(wheel: Path) -> None:
    import zipfile

    with zipfile.ZipFile(wheel) as archive:
        names = archive.namelist()
    if not names or any(
        not (
            name.startswith("sigma/") or re.fullmatch(r"sigma_framework-[^/]+\.dist-info/.+", name)
        )
        or any(part in {"..", ".", ""} for part in name.rstrip("/").split("/"))
        for name in names
    ):
        raise ValueError("wheel contains files outside sigma and its distribution metadata")
    if "sigma/api.py" not in names or "sigma/cli.py" not in names:
        raise ValueError("wheel lacks the public API or CLI")


def _check_sdist_contents(sdist: Path) -> None:
    import tarfile

    allowed = {
        "LICENSE",
        "README.md",
        "SECURITY.md",
        "pyproject.toml",
        "MANIFEST.in",
        "PKG-INFO",
        "setup.cfg",
        "setup.py",
    }
    roots: set[str] = set()
    with tarfile.open(sdist, "r:gz") as archive:
        for member in archive.getmembers():
            parts = Path(member.name).parts
            if (
                not parts
                or Path(member.name).is_absolute()
                or any(part in {"..", ".", ""} for part in parts)
                or not (member.isfile() or member.isdir())
            ):
                raise ValueError("sdist contains unsafe paths or links")
            roots.add(parts[0])
            relative = "/".join(parts[1:])
            if relative and not (
                relative in allowed
                or relative in {"sigma", "sigma_framework.egg-info"}
                or relative.startswith(("sigma/", "sigma_framework.egg-info/"))
            ):
                raise ValueError(
                    "library sdist contains files outside its package/metadata contract"
                )
    if len(roots) != 1:
        raise ValueError("sdist must contain exactly one package root")


def _isolated_install_and_cli(wheel: Path, root: Path) -> list[StageResult]:
    _check_wheel_contents(wheel)
    environment = root / "venv"
    venv.EnvBuilder(with_pip=True, clear=True).create(environment)
    binary = "Scripts" if os.name == "nt" else "bin"
    python = environment / binary / ("python.exe" if os.name == "nt" else "python")
    sigmahash = environment / binary / ("sigmahash.exe" if os.name == "nt" else "sigmahash")
    scratch = root / "outside-checkout"
    scratch.mkdir()
    results = [
        _run(
            "install-wheel",
            [str(python), "-m", "pip", "install", "--no-deps", str(wheel)],
            cwd=scratch,
        )
    ]
    smoke = """
import importlib.util, io, pathlib, sigma
from sigma import Context, Digest, Hasher, Suite, hash_bytes, hash_reader, verify
assert all(importlib.util.find_spec(name) is None for name in ('experiments', 'reference'))
assert pathlib.Path(sigma.__file__).resolve().is_relative_to(pathlib.Path(__import__('sys').prefix))
for suite in Suite:
    c = Context.for_suite(suite, salt=b'gate')
    d = hash_bytes(b'wheel-smoke', c)
    assert Digest.from_bytes(d.to_bytes()) == d
    assert hash_reader(io.BytesIO(b'wheel-smoke'), c) == d
    with Hasher(c) as h:
        h.update(b'wheel-'); h.update(b'smoke'); assert h.finalize() == d
    assert verify(b'wheel-smoke', d, expected_context=c)
    assert not verify(b'wheel-smoke', d, expected_context=Context.for_suite(suite))
"""
    results.append(
        _run("import-and-api-isolated-wheel", [str(python), "-I", "-c", smoke], cwd=scratch)
    )
    message = scratch / "input.bin"
    message.write_bytes(b"CLI wheel smoke")
    for suite in ("wide", "deep", "deep-vector"):
        evidence = scratch / f"{suite}.bin"
        results.append(
            _run(
                f"cli-hash-{suite}",
                [str(sigmahash), "hash", str(message), "--suite", suite, "--output", str(evidence)],
                cwd=scratch,
            )
        )
        results.append(
            _run(f"cli-inspect-{suite}", [str(sigmahash), "inspect", str(evidence)], cwd=scratch)
        )
        results.append(
            _run(
                f"cli-verify-{suite}",
                [
                    str(sigmahash),
                    "verify",
                    str(message),
                    str(evidence),
                    "--suite",
                    suite,
                    "--salt",
                    "",
                    "--challenge",
                    "",
                    "--application-context",
                    "",
                ],
                cwd=scratch,
            )
        )
    return results


def validate(*, fuzz_iterations: int, report_path: Path | None = None) -> dict[str, object]:
    stages: list[StageResult] = []
    sources = engineering_sources()
    _check_artifact_cleanliness()
    with tempfile.TemporaryDirectory(prefix="sigma-local-gate-") as temporary:
        root = Path(temporary)
        coverage_data, coverage_json = root / ".coverage", root / "coverage.json"
        distribution, source_copy = root / "dist", root / "source"
        distribution.mkdir()
        shutil.copytree(
            PROJECT_ROOT,
            source_copy,
            ignore=shutil.ignore_patterns(
                ".git",
                ".coverage*",
                ".mypy_cache",
                ".pytest_cache",
                ".ruff_cache",
                ".hypothesis",
                "__pycache__",
                "build",
                "dist",
                "*.egg-info",
            ),
        )
        coverage_environment = {
            **os.environ,
            "COVERAGE_FILE": str(coverage_data),
            "COVERAGE_PROCESS_START": str(PROJECT_ROOT / "pyproject.toml"),
        }
        targets = ["sigma", "reference", "tests", "experiments", *ACTIVE_SCRIPTS]
        for name, command in (
            ("format", [sys.executable, "-m", "ruff", "format", "--check", *targets]),
            ("lint", [sys.executable, "-m", "ruff", "check", *targets]),
            (
                "types",
                [
                    sys.executable,
                    "-m",
                    "mypy",
                    "sigma",
                    "reference",
                    "experiments",
                    *ACTIVE_SCRIPTS,
                ],
            ),
            (
                "compileall",
                [
                    sys.executable,
                    "-m",
                    "compileall",
                    "-q",
                    "sigma",
                    "reference",
                    "tests",
                    "experiments",
                    *ACTIVE_SCRIPTS,
                ],
            ),
            ("plan-arithmetic-only", [sys.executable, "-m", "scripts.check_paper_plan"]),
            ("frozen-corpus", [sys.executable, "-m", "scripts.generate_corpus", "--check"]),
        ):
            if name == "frozen-corpus":
                command = [
                    sys.executable,
                    "-m",
                    "coverage",
                    "run",
                    "-m",
                    "scripts.generate_corpus",
                    "--check",
                ]
                stages.append(_run(name, command, env=coverage_environment))
            else:
                stages.append(_run(name, command))
        stages.append(
            _run(
                "tests-with-coverage",
                [sys.executable, "-m", "coverage", "run", "-m", "pytest", "-q"],
                env=coverage_environment,
            )
        )
        stages.append(
            _run(
                "mutation-fuzz",
                [
                    sys.executable,
                    "-m",
                    "coverage",
                    "run",
                    "-m",
                    "scripts.fuzz_codecs",
                    "--iterations",
                    str(fuzz_iterations),
                ],
                env=coverage_environment,
            )
        )
        stages.append(
            _run(
                "build",
                [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(distribution)],
                cwd=source_copy,
            )
        )
        stages.append(
            _run(
                "research-and-release-metadata",
                [
                    sys.executable,
                    "-m",
                    "coverage",
                    "run",
                    "-m",
                    "scripts.release_artifacts",
                    str(distribution),
                    "--research",
                ],
                env=coverage_environment,
            )
        )
        stages.append(
            _run(
                "coverage-combine",
                [
                    sys.executable,
                    "-m",
                    "coverage",
                    "combine",
                    f"--data-file={coverage_data}",
                    str(root),
                ],
                env=coverage_environment,
            )
        )
        stages.append(
            _run(
                "coverage-json",
                [
                    sys.executable,
                    "-m",
                    "coverage",
                    "json",
                    f"--data-file={coverage_data}",
                    "-o",
                    str(coverage_json),
                ],
            )
        )
        wheels = sorted(distribution.glob("*.whl"))
        if len(wheels) != 1 or len(list(distribution.glob("*.tar.gz"))) != 2:
            raise RuntimeError(
                "expected one library wheel, one library sdist, and one research archive"
            )
        stages.extend(_isolated_install_and_cli(wheels[0], root))
        _check_sdist_contents(
            next(
                p for p in distribution.glob("*.tar.gz") if not p.name.startswith("sigma-research-")
            )
        )
        if report_path is not None:
            shutil.copyfile(coverage_json, report_path.with_suffix(".coverage.json"))
        coverage = _check_coverage(coverage_json)
        _check_artifact_cleanliness()
    if engineering_sources() != sources:
        raise RuntimeError(
            "engineering sources changed during validation; a fresh complete gate is required"
        )
    report: dict[str, object] = {
        "coverage": coverage,
        "fuzz_iterations_per_codec": fuzz_iterations,
        "passed": True,
        "schema": "sigma-library-engineering-gate-v1",
        "scientific_acquisition_authorized": False,
        "stages": [asdict(stage) for stage in stages],
        "source_files": sources,
    }
    if report_path is not None:
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fuzz-iterations", type=int, default=10_000)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if args.fuzz_iterations <= 0:
        parser.error("--fuzz-iterations must be positive")
    try:
        report = validate(fuzz_iterations=args.fuzz_iterations, report_path=args.report)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
