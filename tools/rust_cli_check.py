"""Compare a privately installed CLI with frozen original results, without Python on PATH."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

from conformance.driver import canonical, expected_outputs, read_manifest, records, verified_file
from conformance.generate import source_manifest
from conformance.native import materialize_input, sha256

ROOT = Path(__file__).resolve().parents[1]
SUITES = {0x0321: "wide", 0x0323: "deep", 0x0324: "deep-vector"}


def run(binary, worker, destination):
    checker_before = sha256(Path(__file__))
    destination.mkdir(parents=True, exist_ok=False)
    install = destination / "installed with spaces"
    install.mkdir()
    cli = install / binary.name
    native_worker = install / worker.name
    shutil.copyfile(binary, cli)
    shutil.copyfile(worker, native_worker)
    cli.chmod(0o555)
    native_worker.chmod(0o555)
    clean = destination / "empty working directory"
    clean.mkdir()
    original = source_manifest()
    fixtures = ROOT / "conformance/fixtures"
    manifest = read_manifest(fixtures / "manifest.json")
    manifest_before = sha256(fixtures / "manifest.json")
    verified_file(fixtures, "cases.jsonl", manifest)
    selected = [case for case in records(fixtures / "cases.jsonl")
                if case["route"] == "bytes" and case["case_class"] in
                ("original-kat", "engineering-independent-reference")]
    if (len(selected) != 105 or len({case['case_id'] for case in selected}) != 105
            or sum(case['case_class'] == 'original-kat' for case in selected) != 3):
        raise ValueError("CLI must cover three original KAT and 102 baseline inputs")
    completed = []
    current = "setup"
    environment = {"PATH":"", "LANG":"C", "LC_ALL":"C", "PYTHONHOME":"/nonexistent"}
    with (destination / "commands.jsonl").open("x") as log:
        def command(arguments, status=0):
            value = subprocess.run([str(cli), *map(str, arguments)], cwd=clean,
                                   env=environment, capture_output=True)
            log.write(json.dumps({"case_id":current, "argv":list(map(str, arguments)),
                                 "status":value.returncode, "stdout_hex":value.stdout.hex(),
                                 "stderr_hex":value.stderr.hex()}, ensure_ascii=True, sort_keys=True) + "\n")
            log.flush()
            if value.returncode != status:
                raise ValueError(f"CLI status mismatch: {current}: {value.returncode} != {status}")
            return value.stdout

        try:
            for case in selected:
                current = case["case_id"]
                value = case["input"]
                message = materialize_input(case, fixtures, manifest, destination)
                expected = expected_outputs(fixtures, case, manifest)
                wire = bytes.fromhex(expected["digest"]["hex"])
                context = ["--suite", SUITES[value["suite_id"]], "--salt", value["salt_hex"],
                           "--challenge", value["challenge_hex"], "--application-context", value["application_context_hex"]]
                if command(["hash", message, *context]) != wire.hex().encode() + b"\n":
                    raise ValueError(f"CLI full wire differs: {current}")
                evidence = destination / "evidence.bin"
                evidence.write_bytes(wire)
                inspection = json.loads(command(["inspect", evidence]))
                wanted = {"suite": {0x0321:"Sigma-Wide",0x0323:"Sigma-Deep",0x0324:"Sigma-DeepVector"}[value["suite_id"]],
                          "suite_id":f"0x{value['suite_id']:04x}", "salt":value["salt_hex"],
                          "challenge":value["challenge_hex"], "application_context":value["application_context_hex"],
                          "state_bits":2048 if value["suite_id"] == 0x0324 else 512,
                          "state_count":int.from_bytes(bytes.fromhex(expected["parameters"]["hex"])[-8:], "big"),
                          "structure_valid":True, "message_binding_verified":False}
                if inspection != wanted:
                    raise ValueError(f"CLI inspection differs: {current}")
                if json.loads(command(["verify", message, evidence, *context])) != {"verified":True}:
                    raise ValueError(f"CLI verification differs: {current}")
                completed.append(current)

            current = "CLI-boundaries"
            case = selected[0]
            value = case["input"]
            message = materialize_input(case, fixtures, manifest, destination)
            wire = bytes.fromhex(expected_outputs(fixtures, case, manifest)["digest"]["hex"])
            evidence = destination / "boundary.bin"
            evidence.write_bytes(wire)
            wrong_context = ["--suite", "wide", "--salt", "00", "--challenge", "", "--application-context", ""]
            if json.loads(command(["verify", clean / "absent input", evidence, *wrong_context], 1)) != {"verified":False}:
                raise ValueError("mismatched context touched the absent source")
            command(["verify", message, evidence, "--suite", "wide"], 2)
            evidence.write_bytes((wire.hex() + "\n").encode())
            command(["inspect", evidence])
            evidence.write_bytes(b"not evidence")
            command(["inspect", evidence], 2)
            evidence.write_bytes(b"0" * (2 * ((1 << 20) + 14) + 1))
            command(["inspect", evidence], 2)
            output = destination / "new binary evidence"
            context = ["--suite", "wide", "--salt", value["salt_hex"], "--challenge", value["challenge_hex"],
                       "--application-context", value["application_context_hex"]]
            if command(["hash", message, *context, "--output", output]) or output.read_bytes() != wire:
                raise ValueError("binary output differs")
            command(["hash", message, *context, "-o", output], 2)
            if output.read_bytes() != wire:
                raise ValueError("existing evidence was overwritten")
            if hasattr(Path, "symlink_to"):
                link = destination / "output symlink"
                link.symlink_to(output)
                command(["hash", message, *context, "-o", link], 2)
                if output.read_bytes() != wire:
                    raise ValueError("symlink output target was overwritten")
            for arguments in [
                ["hash", message, "--suite", "invalid", "--suite", "wide"],
                ["hash", message, "--suite", "wide", "--salt", "invalid", "--salt", ""],
                ["hash", message, *context, "--output", "--not-an-option"],
                ["no-command", "--help"],
            ]:
                command(arguments, 2)
            if (clean / "--not-an-option").exists():
                raise ValueError("an option token was consumed as an output path")
            for value in ["-", "-1", "-.1"]:
                command(["hash", message, *context, "--output", value])
                if (clean / value).read_bytes() != wire:
                    raise ValueError("valid numeric-looking output path changed")
            if os.name == "posix":
                native_input = destination / os.fsdecode(b"input-\xff")
                shutil.copyfile(message, native_input)
                native_evidence = destination / os.fsdecode(b"evidence-\xfe")
                native_evidence.write_bytes(wire)
                command(["inspect", native_evidence])
                for index, form in enumerate(["separate", "short", "short-equals", "long"]):
                    native_output = destination / os.fsdecode(b"output-\xff-" + str(index).encode())
                    option = ["--output", native_output] if form == "separate" else [
                        {"short":"-o", "short-equals":"-o=", "long":"--output="}[form] + str(native_output)]
                    command(["hash", native_input, *context, *option])
                    if native_output.read_bytes() != wire:
                        raise ValueError("native output path or wire changed")
            if (source_manifest() != original or sha256(cli) != sha256(binary)
                    or sha256(native_worker) != sha256(worker)
                    or sha256(Path(__file__)) != checker_before
                    or sha256(fixtures / "manifest.json") != manifest_before):
                raise ValueError("source or installed artifact identity changed")
            verified_file(fixtures, "cases.jsonl", manifest)
            receipt = {"schema":"sigma-native-cli-check-v1", "status":"ok", "cases":len(completed),
                       "completed":completed, "installed_cli":sha256(cli), "installed_worker":sha256(native_worker),
                       "frozen_manifest":sha256(fixtures / "manifest.json"), "environment":environment,
                       "trusted_checker":checker_before, "anchored_python_sha256":original,
                       "commands":sha256(destination / "commands.jsonl"), "scope":"Linux native CLI functional compatibility; distribution matrix remains separate"}
            (destination / "receipt.json").write_text(canonical(receipt) + "\n")
            return receipt
        except Exception as error:
            with (destination / "first-diagnostic.json").open("x") as output:
                output.write(canonical({"case_id":current, "completed":completed, "error":str(error)}) + "\n")
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    arguments = parser.parse_args()
    print(canonical(run(arguments.binary.resolve(), arguments.worker.resolve(), arguments.run.resolve())))
