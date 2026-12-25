"""Reproduce the sealed functional checks in an isolated Python environment."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys


def main():
    root, output = (Path(value).resolve() for value in sys.argv[1:])
    if sys.prefix == sys.base_prefix:
        raise RuntimeError("An isolated Python environment is required")
    output.mkdir()
    commands = []
    runtime_metadata = {}
    for name, extension in (("baseline", "json"), ("windows", "csv"), ("large_io", "json")):
        command = [sys.executable, "-I", str(root / f"docs/rust/checks/{name}.py")]
        path = output / f"{name}.{extension}"
        print(f"Replaying sealed functional check: {name}", flush=True)
        with path.open("xb") as stdout, (output / f"{name}.stderr").open("xb") as stderr:
            result = subprocess.run(command, cwd=root, stdout=stdout, stderr=stderr, check=False)
        commands.append(dict(command=command, exit_code=result.returncode))
        if result.returncode:
            raise RuntimeError(f"Reference check failed: {name}; original diagnostic preserved")
        expected = (root / f"docs/rust/evidence/{name}.{extension}").read_bytes()
        actual = path.read_bytes()
        if extension == "json":
            actual_value, expected_value = json.loads(actual), json.loads(expected)
            if name == "baseline":
                # The second environment has its own interpreter patch version.
                runtime_metadata = dict(actual=actual_value.pop("runtime"), sealed=expected_value.pop("runtime"))
            equal = actual_value == expected_value
        else:
            equal = actual == expected
        if not equal:
            raise RuntimeError(f"Reference result differs: {name}; original evidence preserved")
        print(f"Matched sealed reference: {name}", flush=True)
    receipt = dict(schema="sigma-rust-second-environment-reference-replay-v1",
                   status="pass", python=sys.version, isolated_environment=True,
                   reference_import="pinned checkout, as enforced by the original baseline",
                   runtime_metadata=runtime_metadata,
                   commands=commands, candidate_executed=False, scientific_acquisition=False,
                   full_phase_acceptance=False,
                   files_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                                 for p in sorted(output.iterdir()) if p.is_file()})
    (output / "receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps(receipt, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()
