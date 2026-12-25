"""Extract three unchanged original KATs for the independently linked C/C++ clients."""

import argparse
import hashlib
from pathlib import Path

from conformance.driver import canonical, expected_outputs, read_manifest, records, verified_file
from conformance.generate import source_manifest

ROOT = Path(__file__).resolve().parents[1]


def prepare(destination):
    original = source_manifest()
    fixtures = ROOT / "conformance/fixtures"
    manifest = read_manifest(fixtures / "manifest.json")
    verified_file(fixtures, "cases.jsonl", manifest)
    cases = [case for case in records(fixtures / "cases.jsonl")
             if case["case_id"] in ("kat/0321", "kat/0323", "kat/0324")]
    if len(cases) != 3 or len({case["case_id"] for case in cases}) != 3:
        raise ValueError("exactly three unique frozen KATs are required")
    destination.mkdir(parents=True, exist_ok=False)
    files = {}
    for case in cases:
        value = case["input"]
        message = bytes.fromhex(value["message"]["hex"])
        if (len(message) != value["message"]["size"]
                or hashlib.sha256(message).hexdigest() != value["message"]["sha256"]):
            raise ValueError("frozen message identity differs")
        expected = expected_outputs(fixtures, case, manifest)
        if expected["context"]["hex"] != value["context_hex"]:
            raise ValueError("frozen context differs")
        folder = destination / f"{value['suite_id']:04x}"
        folder.mkdir()
        for name, content in (("context", bytes.fromhex(value["context_hex"])),
                              ("message", message),
                              ("digest", bytes.fromhex(expected["digest"]["hex"]))):
            path = folder / (name + ".bin")
            path.write_bytes(content)
            files[str(path.relative_to(destination))] = {
                "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    if source_manifest() != original:
        raise ValueError("original source identity changed")
    receipt = {"schema": "sigma-ffi-client-kat-v1", "cases": [case["case_id"] for case in cases],
               "files": files, "original_sources": original}
    (destination / "manifest.json").write_text(canonical(receipt) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    print(canonical(prepare(parser.parse_args().destination.resolve())))
