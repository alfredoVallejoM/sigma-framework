"""Compile and execute real C11/C++17 ownership clients against one installed ABI."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from conformance.native import sha256

ROOT = Path(__file__).resolve().parents[1]


def run(artifacts, destination):
    destination.mkdir(parents=True, exist_ok=False)
    header = ROOT / "crates/sigma-ffi/include/sigma.h"
    sources = ROOT / "crates/sigma-ffi/tests/c"
    before = {str(path): sha256(path) for path in
              (header, sources / "ownership.c", sources / "ownership.cpp",
               artifacts / "libsigma.so", artifacts / "libsigma.a", artifacts / "sigma-worker")}
    include = destination / "include"
    include.mkdir()
    shutil.copyfile(header, include / "sigma.h")
    completed = []
    for language, compiler, standard in [("c", "cc", "c11"), ("cpp", "c++", "c++17")]:
        compiler = shutil.which(compiler)
        if compiler is None:
            raise RuntimeError(f"missing compiler: {language}")
        for linkage, sanitize in [("static", False), ("dynamic", False), ("dynamic", True)]:
            name = f"{language}-{linkage}" + ("-asan-ubsan" if sanitize else "")
            binary = artifacts / name
            command = [compiler, "-std=" + standard, "-g", "-O1", "-Wall", "-Wextra",
                       "-Wpedantic", "-Werror", "-I", str(include), str(sources / ("ownership." + language))]
            if sanitize:
                command += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
            command += [str(artifacts / ("libsigma.a" if linkage == "static" else "libsigma.so")),
                        "-ldl", "-lpthread", "-lm", "-Wl,-rpath," + str(artifacts), "-o", str(binary)]
            with (destination / (name + "-build.log")).open("xb") as log:
                subprocess.run(command, cwd=destination, stdout=log, stderr=subprocess.STDOUT, check=True)
            environment = {"PATH": "", "LANG": "C", "ASAN_OPTIONS": "detect_leaks=1:halt_on_error=1",
                           "UBSAN_OPTIONS": "halt_on_error=1:print_stacktrace=1"}
            with tempfile.TemporaryDirectory(prefix="empty-c-client-", dir=destination) as empty:
                with (destination / (name + "-run.log")).open("xb") as log:
                    subprocess.run([str(binary), str(artifacts / "c-kat")], cwd=empty,
                                   env=environment, stdout=log, stderr=subprocess.STDOUT, check=True)
            completed.append({"client": name, "command": command, "status": "ok", "binary": sha256(binary),
                              "run_log": sha256(destination / (name + "-run.log"))})
    for path, digest in before.items():
        if sha256(Path(path)) != digest:
            raise ValueError("C client source/library/worker custody changed")
    receipt = {"schema": "sigma-real-c-cpp-clients-v1", "status": "ok", "clients": completed,
               "inputs": before, "scope": "Linux x86_64 static/dynamic C11 and C++17; ASan/UBSan instrument clients, not Rust library internals."}
    (destination / "receipt.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--run", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(run(args.artifacts.resolve(), args.run.resolve()), sort_keys=True))
