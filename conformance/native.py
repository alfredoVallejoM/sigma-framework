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


def candidate_sources():
    """Only committed build inputs; unintegrated 3.x files are outside this run."""
    paths = subprocess.check_output([
        "git", "ls-tree", "-r", "--name-only", "HEAD", "--",
        "crates/sigma-core/src", "crates/sigma-core/examples/conformance.rs",
        "crates/sigma-core/Cargo.toml", "Cargo.toml", "Cargo.lock",
        ".cargo/config.toml", "rust-toolchain.toml",
    ], cwd=ROOT, text=True).splitlines()
    if "crates/sigma-core/examples/conformance.rs" not in paths:
        raise ValueError("native producer must be committed before recording build identity")
    subprocess.run(["git", "diff", "--exit-code", "HEAD", "--", *paths],
                   cwd=ROOT, check=True, stdout=subprocess.DEVNULL)
    return {path: sha256(ROOT / path)["sha256"] for path in paths}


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
        category = "large" if case["case_class"] == "engineering-large-operational" else "core"
        if category == "core" and case["route"] != "bytes":
            continue
        if group not in ("all", category) or (wanted and case["case_id"] not in wanted):
            continue
        chosen.append(case)
    if not wanted:
        counts = Counter("large" if case["case_class"] == "engineering-large-operational" else "core" for case in chosen)
        expected = {"core": 384, "large": 12} if group == "all" else ({group: {"core":384,"large":12}[group]} if group != "codec" else {})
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
    wanted = set(args.case_id)
    manifest, cases = selected_cases(args.fixtures, args.group, wanted)
    files, scoped, stream_results, completed = {}, [], [], set()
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
                expected_file = write_expected(scope, case["expected"], files)
                scoped.append({"schema":FIXTURE_SCHEMA, "case_id":case_id, "case_class":"original-codec-matrix", "expected_file":expected_file,
                               "parser":case["parser"], "mutation_class":case["mutation_class"], "index":case["index"], "input_sha256":case["input_sha256"]})
                completed.add(case_id)
                codec_count += 1
            if not wanted and codec_count != 12288:
                raise ValueError("incomplete original codec matrix")
            print(f"native-test codecs {codec_count}", flush=True)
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
        receipt = {"schema":"sigma-native-functional-run-v1", "status":"ok", "scope":"native-test core functional only; installed clients and 814 operational routes not accredited",
                   "group":args.group, "selected_case_ids":sorted(completed), "cases":len(completed), "engine":engine, "source_commit_is_worktree_head":True,
                   "worktree_status":subprocess.check_output(["git","status","--porcelain"],cwd=ROOT,text=True),
                   "candidate_source_sha256":native_sources,
                   "trusted_runner_sha256":{path:sha256(ROOT / path)["sha256"] for path in ("conformance/native.py", "conformance/native_reference.py", "conformance/driver.py")},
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
    parser.add_argument("--group", choices=("core","large","codec","all"), default="all")
    parser.add_argument("--case-id", action="append", default=[])
    args = parser.parse_args(argv)
    args.run = args.run.resolve()
    args.binary = args.binary.resolve()
    try:
        receipt = run(args)
    except (OSError, ValueError, KeyError, TypeError, RecursionError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(canonical({"status":receipt["status"], "cases":receipt["cases"], "receipt":str(args.run / "receipt.json")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
