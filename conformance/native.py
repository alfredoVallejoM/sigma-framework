"""Run the native functional producer; keep all expectations in this trusted runner."""

import argparse
from collections import Counter
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

from conformance.driver import (FIXTURE_SCHEMA, MAX_RECORD, canonical, compare, difference,
                                expected_outputs, read_manifest, records, strict_json, verified_file)
from conformance.generate import source_manifest
from conformance.native_reference import StreamValue, compare_stream, evaluate_file

ROOT = Path(__file__).resolve().parents[1]
BLOCK = 1 << 20


def sha256(path):
    digest, length = hashlib.sha256(), 0
    with Path(path).open("rb") as source:
        while chunk := source.read(BLOCK):
            length += len(chunk)
            digest.update(chunk)
    return {"bytes": length, "sha256": digest.hexdigest()}


NATIVE_CRATES = ("sigma-core", "sigma-mmap", "sigma-cli")
FIXED_BUILD_INPUTS = ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml", ".cargo/config.toml",
                      "crates/sigma-core/build.rs", "crates/sigma-core/examples/conformance.rs")


def candidate_sources():
    """Inventory every native input and require its exact committed, clean tree."""
    paths = set(FIXED_BUILD_INPUTS)
    scopes = list(FIXED_BUILD_INPUTS)
    for crate in NATIVE_CRATES:
        folder = ROOT / "crates" / crate
        paths.add(f"crates/{crate}/Cargo.toml")
        scopes.extend((f"crates/{crate}/Cargo.toml", f"crates/{crate}/src", f"crates/{crate}/build.rs"))
        paths.update(path.relative_to(ROOT).as_posix() for path in (folder / "src").rglob("*") if path.is_file())
        if (folder / "build.rs").exists():
            paths.add(f"crates/{crate}/build.rs")
    if any(not (ROOT / path).is_file() or (ROOT / path).is_symlink() for path in paths):
        raise ValueError("native build inputs must be regular files inside the committed tree")
    committed = set(subprocess.check_output(["git", "ls-tree", "-r", "--name-only", "-z", "HEAD", "--", *scopes],
                                             cwd=ROOT, text=True).rstrip("\0").split("\0"))
    if paths != committed:
        raise ValueError(f"native inputs must all be committed (untracked={sorted(paths-committed)}, missing={sorted(committed-paths)})")
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", *sorted(paths)],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    return {path: sha256(ROOT / path)["sha256"] for path in sorted(paths)}


def expected_build_id(sources, target, profile):
    """Reproduce the fixed build.rs recipe without executing candidate build code."""
    digest = hashlib.sha256()
    def field(value):
        digest.update(len(value).to_bytes(8, "big"))
        digest.update(value)
    field(b"sigma-native-build-v1")
    for path in sorted(sources):
        data = (ROOT / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != sources[path]:
            raise ValueError("native input changed while calculating build identity")
        field(path.encode())
        field(data)
    field(target.encode())
    field(profile.encode())
    return digest.hexdigest()


def binary_build_id(binary):
    with subprocess.Popen([str(binary), "--build-id"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        data = child.stdout.read(66)
        if len(data) != 65 or data[-1:] != b"\n" or any(byte not in b"0123456789abcdef" for byte in data[:64]):
            child.kill()
            child.wait()
            raise ValueError("native producer did not report a bounded build identity")
        if child.wait() != 0:
            raise ValueError("native producer build identity query failed")
    return data[:64].decode("ascii")


def exclusive_json(path, value):
    with Path(path).open("x", encoding="utf-8") as target:
        target.write(canonical(value) + "\n")


def safe_path(root, relative):
    result = (root / relative).resolve()
    if not result.is_relative_to(root.resolve()) or result == root.resolve():
        raise ValueError("run artifact escapes its directory")
    return result


def materialize_input(case, fixtures, manifest, run):
    value = case["input"]["message"]
    size, wanted = value["size"], value["sha256"]
    if type(size) is not int or size < 0 or len(wanted) != 64 or any(c not in "0123456789abcdef" for c in wanted):
        raise ValueError("invalid frozen message identity")
    target = run / "inputs" / (wanted + ".bin")
    if target.exists():
        if sha256(target) != {"bytes":size, "sha256":wanted}:
            raise ValueError("cached message identity changed")
        return target
    target.parent.mkdir(exist_ok=True)
    digest, consumed = hashlib.sha256(), 0
    with target.open("xb") as output:
        def append(chunk):
            nonlocal consumed
            consumed += len(chunk)
            if consumed > size:
                raise ValueError("message recipe exceeded frozen size")
            output.write(chunk)
            digest.update(chunk)
        if "hex" in value:
            append(bytes.fromhex(value["hex"]))
        elif "file" in value:
            path = verified_file(fixtures, value["file"], manifest)
            if value.get("encoding") != "gzip":
                raise ValueError("unknown frozen message encoding")
            with gzip.open(path, "rb") as source:
                while chunk := source.read(BLOCK):
                    append(chunk)
        else:
            recipe = value["recipe"]
            if (recipe["kind"] != "large-io-shake-pages-v1" or recipe["page_bytes"] != BLOCK
                    or recipe["page_count"] * BLOCK != size or recipe["suffix"] != "zero-based-page-index-u8"):
                raise ValueError("unknown large input recipe")
            prefix = bytes.fromhex(recipe["prefix_hex"])
            for index in range(recipe["page_count"]):
                append(hashlib.shake_256(prefix + bytes([index])).digest(BLOCK))
    if consumed != size or digest.hexdigest() != wanted:
        raise ValueError("message recipe differs from frozen identity")
    target.chmod(0o444)
    return target


def encoded(value, stream_label=None, stream_digest=None):
    if isinstance(value, StreamValue):
        return {"stream": {"file": stream_label, "bytes": len(value), "sha256": stream_digest}}
    if isinstance(value, bytes):
        return {"hex": value.hex()}
    if isinstance(value, (tuple, list)):
        return [encoded(item, stream_label, stream_digest) for item in value]
    if isinstance(value, dict):
        return {key: encoded(item, stream_label, stream_digest) for key, item in value.items()}
    return value


def output_diagnostic(case_id, expected, actual):
    if path := difference(expected, actual):
        return {"status":"error", "reason":"different-result", "case_id":case_id, "path":path}
    return None


def write_expected(scope, outputs, files):
    data = canonical(outputs).encode()
    name = "expected/" + hashlib.sha256(data).hexdigest() + ".json.gz"
    path = scope / name
    if name not in files:
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as output, gzip.GzipFile(filename="", mode="wb", fileobj=output, mtime=0) as zipper:
            zipper.write(data)
        files[name] = sha256(path)
    return name


def copy_expected(case, original, manifest, scope, files):
    name = case["expected_file"]
    if name not in files:
        source = verified_file(original, name, manifest)
        destination = safe_path(scope, name)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as incoming, destination.open("xb") as outgoing:
            shutil.copyfileobj(incoming, outgoing, BLOCK)
        files[name] = sha256(destination)
        if files[name] != manifest["files"][name]:
            raise ValueError("copied expectation changed")
    return name


def selected_cases(fixtures, group, wanted):
    manifest = read_manifest(fixtures.parent / "manifest.json")
    if manifest.get("schema") != "sigma-conformance-manifest-v1":
        raise ValueError("invalid frozen fixture manifest")
    verified_file(fixtures.parent, fixtures.name, manifest)
    chosen = []
    for case in records(fixtures):
        if group == "routes":
            if case["case_class"] != "engineering-independent-reference":
                continue
        else:
            category = "large" if case["case_class"] == "engineering-large-operational" else "core"
            if category == "core" and case["route"] != "bytes":
                continue
            if group not in ("all", category):
                continue
        if wanted and case["case_id"] not in wanted:
            continue
        chosen.append(case)
    if not wanted:
        if group == "routes":
            expected = {"bytes":102, "file":102, "reader-4096":102, "reader-65536":102,
                        "incremental-4096":102, "incremental-1048576":102, "incremental-1":66,
                        "thread-2":34, "thread-4":34, "process-2":34, "process-4":34}
            if Counter(case["route"] for case in chosen) != expected:
                raise ValueError("incomplete original 814 operational route matrix")
        else:
            counts = Counter("large" if case["case_class"] == "engineering-large-operational" else "core" for case in chosen)
            expected = {"core":384, "large":12} if group == "all" else ({group: {"core":384,"large":12}[group]} if group != "codec" else {})
            if counts != expected:
                raise ValueError(f"incomplete native functional scope: {counts}")
    return manifest, chosen


class NativeProducer:
    def __init__(self, binary, commit, run):
        self.closed = False
        self.stderr = (run / "producer-stderr.jsonl").open("x", encoding="utf-8")
        self.raw = (run / "native-results.jsonl").open("x", encoding="utf-8")
        self.requests = (run / "native-requests.jsonl").open("x", encoding="utf-8")
        self.child = subprocess.Popen([str(binary), commit], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                      stderr=self.stderr, text=True, encoding="utf-8", bufsize=1)

    def request(self, request):
        line = canonical(request) + "\n"
        self.requests.write(line)
        self.requests.flush()
        self.child.stdin.write(line)
        self.child.stdin.flush()
        line = self.child.stdout.readline(MAX_RECORD + 1)
        self.raw.write(line)
        self.raw.flush()
        if not line or len(line) > MAX_RECORD:
            raise ValueError("native result missing or exceeds record limit")
        result = strict_json(line)
        if not isinstance(result, dict):
            raise ValueError("native result must be an object")
        return result

    def close(self, failed=False):
        if self.closed:
            return
        self.closed = True
        try:
            self.child.stdin.close()
        except BrokenPipeError:
            pass
        if failed and self.child.poll() is None:
            self.child.terminate()
        trailing = False
        try:
            while chunk := self.child.stdout.read(BLOCK):
                trailing = True
                self.raw.write(chunk)
            code = self.child.wait()
        finally:
            self.child.stdout.close()
            self.raw.close()
            self.requests.close()
            self.stderr.close()
        if not failed and (trailing or code):
            raise ValueError(f"native producer has trailing output or exit status {code}")


def run(args):
    args.run.mkdir(parents=True, exist_ok=False)
    scope = args.run / "scope"
    scope.mkdir()
    (args.run / "artifacts").mkdir()
    source_hashes = source_manifest()
    native_sources = candidate_sources()
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    binary = args.run / "native-conformance"
    with args.binary.open("rb") as source, binary.open("xb") as output:
        shutil.copyfileobj(source, output, BLOCK)
    binary.chmod(0o555)
    engine = {"implementation": "rust-core-native-test", "artifact_sha256": sha256(binary)["sha256"], "source_commit": commit}
    exclusive_json(args.run / "engine.json", engine)
    build_identity, worker = None, None
    if args.group == "routes":
        build_identity = {"target":args.build_target, "profile":args.build_profile,
                          "build_id":expected_build_id(native_sources, args.build_target, args.build_profile)}
        if binary_build_id(binary) != build_identity["build_id"]:
            raise ValueError("producer embedded build identity differs from committed source/lock/target/profile")
        if getattr(args, "worker", None) is None:
            raise ValueError("operational process routes require an explicit native worker")
        worker = args.run / "native-worker"
        with args.worker.open("rb") as source, worker.open("xb") as output:
            shutil.copyfileobj(source, output, BLOCK)
        worker.chmod(0o555)
        build_identity["worker_artifact"] = sha256(worker)
    trusted_paths = ("conformance/native.py", "conformance/native_reference.py", "conformance/driver.py", "conformance/generate.py")
    trusted_sources = {path:sha256(ROOT / path)["sha256"] for path in trusted_paths}
    wanted = set(args.case_id)
    manifest, cases = selected_cases(args.fixtures, args.group, wanted)
    files, scoped, stream_results, completed = {}, [], [], set()
    route_fingerprint = hashlib.sha256()
    sealed_baseline = None
    if args.group == "routes":
        baseline_path = "docs/rust/evidence/baseline.json"
        if sha256(ROOT / baseline_path)["sha256"] != manifest["source_sha256"].get(baseline_path):
            raise ValueError("original baseline receipt differs from the frozen source identity")
        sealed_baseline = read_manifest(ROOT / baseline_path)
    producer = NativeProducer(binary, commit, args.run)
    failure = None
    try:
        reference_cache = {}
        for case in cases:
            case_id = case["case_id"]
            source = materialize_input(case, args.fixtures.parent, manifest, args.run)
            large = case["case_class"] == "engineering-large-operational"
            request = {"schema":"sigma-native-request-v1", "case_id":case_id, "mode":"large" if large else "evaluate",
                       "context_hex":case["input"]["context_hex"], "message_file":str(source), "message_size":case["input"]["message"]["size"]}
            if args.group == "routes":
                request.update(mode="route", route=case["route"], worker_file=str(worker))
            if large:
                label = "artifacts/" + case_id + "/init-frame.bin"
                artifact = safe_path(args.run, label)
                artifact.parent.mkdir(parents=True)
                request.update(artifact_file=str(artifact), artifact_label=label)
            result = producer.request(request)
            if result.get("engine") != engine or result.get("case_id") != case_id or result.get("status") != "ok":
                raise ValueError(f"native identity or status differs for {case_id}")
            if large:
                key = (case["input"]["context_hex"], case["input"]["message"]["sha256"])
                if key not in reference_cache:
                    value = case["input"]
                    reference_cache[key] = evaluate_file(source, value["message"]["size"], suite_id=value["suite_id"],
                        salt=bytes.fromhex(value["salt_hex"]), challenge=bytes.fromhex(value["challenge_hex"]), application_context=bytes.fromhex(value["application_context_hex"]))
                expected = reference_cache[key]
                sealed = expected_outputs(args.fixtures.parent, case, manifest)
                if path := difference(sealed, {key: encoded(expected[key]) for key in sealed}):
                    raise ValueError(f"streaming independent reference differs from sealed large result: {case_id}/{path}")
                stream = compare_stream(artifact, expected["init_frame"])
                stream.update(case_id=case_id, field="init_frame", artifact=label)
                stream_results.append(stream)
                with (args.run / "stream-comparisons.jsonl").open("a", encoding="utf-8") as target:
                    target.write(canonical(stream) + "\n")
                if stream["status"] != "ok":
                    failure = {"status":"error", "reason":"different-stream-bytes", **stream}
                    raise ValueError("large INIT stream differs")
                expected = encoded(expected, label, stream["expected_sha256"])
                expected_file = write_expected(scope, expected, files)
            else:
                expected_file = copy_expected(case, args.fixtures.parent, manifest, scope, files)
                expected = expected_outputs(args.fixtures.parent, case, manifest)
            if failure := output_diagnostic(case_id, expected, result.get("outputs")):
                raise ValueError("immediate native outputs comparison failed")
            if args.group == "routes":
                digest_sha = hashlib.sha256(bytes.fromhex(result["outputs"]["digest"]["hex"])).hexdigest()
                route_fingerprint.update((case_id.removeprefix("baseline/") + "/" + digest_sha + "\n").encode())
            scoped.append({**case, "expected_file":expected_file})
            completed.add(case_id)
            print(f"native-test {len(completed)} {case_id}", flush=True)

        if args.group in ("all", "codec"):
            codec_manifest = read_manifest(args.codecs.parent / "manifest.json")
            if codec_manifest.get("schema") != "sigma-conformance-codec-manifest-v1":
                raise ValueError("invalid codec manifest")
            verified_file(args.codecs.parent, args.codecs.name, codec_manifest)
            codec_count = 0
            for case in records(args.codecs):
                case_id = case["case_id"]
                if wanted and case_id not in wanted:
                    continue
                request = {"schema":"sigma-native-request-v1", "case_id":case_id, "mode":"codec", "parser":case["parser"], "input_hex":case["input_hex"]}
                result = producer.request(request)
                if result.get("engine") != engine or result.get("case_id") != case_id or result.get("status") != "ok":
                    raise ValueError(f"native codec identity or status differs for {case_id}")
                if failure := output_diagnostic(case_id, case["expected"], result.get("outputs")):
                    raise ValueError("immediate native outputs comparison failed")
                expected_file = write_expected(scope, case["expected"], files)
                scoped.append({"schema":FIXTURE_SCHEMA, "case_id":case_id, "case_class":"original-codec-matrix", "expected_file":expected_file,
                               "parser":case["parser"], "mutation_class":case["mutation_class"], "index":case["index"], "input_sha256":case["input_sha256"]})
                completed.add(case_id)
                codec_count += 1
            if not wanted and codec_count != 12288:
                raise ValueError("incomplete original codec matrix")
            print(f"native-test codecs {codec_count}", flush=True)
        if args.group == "routes" and not wanted and route_fingerprint.hexdigest() != sealed_baseline["route_fingerprint"]:
            raise ValueError("complete native operational fingerprint differs from original 814-route receipt")
        if wanted and completed != wanted:
            raise ValueError(f"requested native cases missing: {sorted(wanted-completed)}")
        producer.close()
        producer = None
        with (scope / "cases.jsonl").open("x", encoding="utf-8") as output:
            for case in scoped:
                output.write(canonical(case) + "\n")
        files["cases.jsonl"] = sha256(scope / "cases.jsonl")
        exclusive_json(scope / "manifest.json", {"schema":"sigma-conformance-manifest-v1", "files":files})
        verdict = compare(scope / "cases.jsonl", args.run / "native-results.jsonl", engine)
        if verdict["status"] != "ok":
            failure = verdict
            raise ValueError("complete native JSONL comparison failed")
        if candidate_sources() != native_sources:
            raise ValueError("candidate source identity changed during the native run")
        if subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip() != commit:
            raise ValueError("worktree HEAD changed during the native run")
        if {path:sha256(ROOT / path)["sha256"] for path in trusted_paths} != trusted_sources:
            raise ValueError("trusted runner changed during the native run")
        receipt = {"schema":"sigma-native-functional-run-v1", "status":"ok", "scope":(("original 814 operational routes through public native API; installed CLI remains separate" if not wanted else "selected operational routes through public native API; full 814 matrix pending") if args.group == "routes" else "native-test core functional only; installed clients and 814 operational routes not accredited"),
                   "group":args.group, "selected_case_ids":sorted(completed), "cases":len(completed), "engine":engine, "source_commit_is_worktree_head":True,
                   "worktree_status":subprocess.check_output(["git","status","--porcelain"],cwd=ROOT,text=True),
                   "candidate_source_sha256":native_sources, "native_build_identity":build_identity,
                   "operational_route_counts":dict(Counter(case["route"] for case in cases)) if args.group == "routes" else {},
                   "operational_route_fingerprint":route_fingerprint.hexdigest() if args.group == "routes" else None,
                   "complete_operational_matrix":args.group == "routes" and not wanted and len(completed) == 814,
                   "trusted_runner_sha256":trusted_sources,
                   "anchored_python_sha256":source_hashes, "frozen_manifest":sha256(args.fixtures.parent / "manifest.json"),
                   "native_requests":sha256(args.run / "native-requests.jsonl"),
                   "native_results":sha256(args.run / "native-results.jsonl"), "streams":stream_results, "comparison":verdict}
        exclusive_json(args.run / "receipt.json", receipt)
        return receipt
    except Exception as error:
        if failure is None:
            failure = {"status":"error", "reason":"native-run-failed", "detail":str(error), "completed_cases":len(completed)}
        exclusive_json(args.run / "first-diagnostic.json", failure)
        raise
    finally:
        if producer is not None:
            try:
                producer.close(failed=True)
            except OSError:
                pass  # The first diagnostic above remains authoritative.


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--fixtures", type=Path, default=ROOT / "conformance/fixtures/cases.jsonl")
    parser.add_argument("--codecs", type=Path, default=ROOT / "conformance/codec-fixtures/cases.jsonl")
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--group", choices=("core","large","codec","all","routes"), default="all")
    parser.add_argument("--worker", type=Path)
    parser.add_argument("--build-target", default="x86_64-unknown-linux-gnu")
    parser.add_argument("--build-profile", choices=("debug", "release"), default="release")
    parser.add_argument("--case-id", action="append", default=[])
    args = parser.parse_args(argv)
    args.run = args.run.resolve()
    args.binary = args.binary.resolve()
    if args.worker is not None:
        args.worker = args.worker.resolve()
    try:
        receipt = run(args)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(canonical({"status":receipt["status"], "cases":receipt["cases"], "receipt":str(args.run / "receipt.json")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
