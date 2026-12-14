"""Frozen paper matrix, atomic evidence and a bounded campaign entry point."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import itertools
import json
import os
import platform
import secrets
import sys
import tempfile
import time
from array import array
from dataclasses import asdict, dataclass, is_dataclass
from fractions import Fraction
from pathlib import Path
from typing import Any

from .seeds import canonical_json, derive_seed, index_bytes

ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "experiments" / "plan.json"
FROZEN_PLAN_HASH = "097dd358126f2b4c2db5f97b0e4d1773d7eb6783598af3e1abd73c7e718a2e1a"
STATUSES = frozenset({"completed", "no-match", "censored", "timeout", "error", "not-applicable"})
TECHNICAL_REPORT_SECTIONS = frozenset(
    {
        "terminal-evidence-custody",
        "incomplete-pilot-resource-diagnostic",
        "development-package-and-custody",
        "post-pilot-operational-custody",
        "engineering-validation",
    }
)


@dataclass(frozen=True)
class Block:
    battery: str
    cell: str
    block: int
    parameters: dict[str, Any]

    def key(self, plan_hash: str) -> tuple[str, str, str, int]:
        return plan_hash, self.battery, self.cell, self.block

    def identity(self, plan_hash: str) -> str:
        return hashlib.sha256(canonical_json(self.key(plan_hash))).hexdigest()


def plan_hash(plan: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(plan)).hexdigest()


def expand_plan(plan: dict[str, Any]) -> tuple[Block, ...]:
    """Paired treatments and shared arrays live in one block, never per candidate."""
    if (
        plan.get("schema") != "sigma-paper-experimental-plan-v1"
        or plan.get("plan_id") != "SIGMA-PAPER"
    ):
        raise ValueError("unsupported experimental plan")
    rows: list[Block] = []

    def add(battery: str, section: str, block: int, **parameters: Any) -> None:
        cell = section + ":" + canonical_json(parameters).decode()
        rows.append(Block(battery, cell, block, {"section": section, **parameters}))

    batteries = plan["batteries"]
    c = batteries["C"]
    for suite, size, index in itertools.product(
        c["C1"]["suites"], c["C1"]["sizes"], range(c["C1"]["contexts_per_size"])
    ):
        add("C", "C1-C2", index, suite=suite, size=size)
    for suite in c["C1"]["suites"]:
        add("C", "C3-negative", 0, suite=suite)
    for parser, mutation in itertools.product(c["C3"]["parsers"], c["C3"]["mutation_classes"]):
        add(
            "C",
            "C3-mutation",
            0,
            parser=parser,
            mutation_class=mutation,
            mutations=c["C3"]["mutations_per_class"],
        )
    for section in ("T1", "T2"):
        for index in range(batteries["T"][section]["contexts"]):
            add("T", section, index)
    for index in range(batteries["W"]["contexts"]):
        add("W", "shared-tables", index)
    d = batteries["D"]
    for row in d["D1"]["rows"]:
        for index in range(row["pairs"]):
            add("D", "D1-D2", index, size=row["bytes"], corpus=row["corpus"])
    for index in range(d["D3"]["base_states"]):
        add("D", "D3", index)
    for index in range(d["D4"]["contexts"]):
        add("D", "D4", index)
    a = batteries["A"]
    for section in ("A1", "A2"):
        for suite, index in itertools.product(a["A1"]["suites"], range(a["A1"]["contexts"])):
            add("A", section, index, suite=suite)
    for row in a["A3"]["rows"]:
        for size, index in itertools.product(row["base_bytes"], range(a["A3"]["contexts"])):
            add("A", "A3", index, size=size, histories=row["histories_per_context"])
    p = batteries["P"]
    for row in p["matrix"]:
        factors = {
            name: row[name]
            for name in ("controls", "conditions", "chunk_bytes", "operations", "backends")
            if name in row
        }
        conditions = [
            dict(zip(factors, values, strict=True))
            for values in itertools.product(*factors.values())
        ]
        if "additional_ablations" in row:
            ablation = row["additional_ablations"]
            for treatment in ablation["treatments"]:
                conditions.append(
                    {
                        "conditions": {k: ablation[k] for k in ("r", "t", "k")},
                        "treatment": treatment,
                    }
                )
        for suite, size, index, condition in itertools.product(
            row["suites"], row["sizes"], range(row["blocks"]), conditions
        ):
            add("P", row["id"], index, suite=suite, size=size, **condition)
    instrumentation = p["instrumentation"]
    for suite, size, index in itertools.product(
        instrumentation["suites"], instrumentation["sizes"], range(instrumentation["blocks"])
    ):
        add("P", "instrumentation", index, suite=suite, size=size)
    identity = plan_hash(plan)
    keys = [row.key(identity) for row in rows]
    if len(set(keys)) != len(keys):
        raise ValueError("matrix contains duplicate RunKeys")
    return tuple(rows)


def block_seed(master: bytes, phase: str, block: Block) -> bytes:
    return derive_seed(
        master,
        phase,
        "block",
        block.battery.encode(),
        block.cell.encode(),
        index_bytes(block.block),
    )


def input_seed(master: bytes, phase: str, block: Block) -> bytes:
    """Inputs are paired across treatments; observation identities stay distinct."""
    fields: tuple[bytes, ...]
    section = block.parameters["section"]
    if block.battery == "P":
        fields = (b"P-input", index_bytes(block.parameters["size"]), index_bytes(block.block))
    elif section in {"T1", "T2"}:
        fields = (b"T-input", index_bytes(block.block))
    elif section in {"A1", "A2"}:
        fields = (b"A1-input", index_bytes(block.block))
    elif section == "C1-C2":
        fields = (b"C-input", index_bytes(block.parameters["size"]), index_bytes(block.block))
    else:
        return block_seed(master, phase, block)
    return derive_seed(master, phase, "input", *fields)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as writer:
            writer.write(data)
            writer.flush()
            os.fsync(writer.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    descriptor = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as reader:
        for chunk in iter(lambda: reader.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def encode_payload(value: Any, directory: Path) -> Any:
    """Store each compact typed array once, with hashes and canonical byte order."""
    if isinstance(value, array):
        copied = array(value.typecode, value)
        if sys.byteorder == "little" and copied.itemsize > 1:
            copied.byteswap()
        blob = encode_payload(copied.tobytes(), directory)
        return {
            "$array": blob,
            "typecode": value.typecode,
            "shape": [len(value)],
            "itemsize": value.itemsize,
            "byteorder": "big",
        }
    if isinstance(value, bytes):
        if len(value) <= 4096:
            return {"$bytes": value.hex()}
        digest = hashlib.sha256(value).hexdigest()
        filename = digest + ".bin"
        path = directory / filename
        if not path.exists():
            atomic_write(path, value)
        elif sha256_file(path) != digest:
            raise ValueError("existing blob hash mismatch")
        return {"$blob": filename, "sha256": digest, "bytes": len(value)}
    if isinstance(value, Fraction):
        return {"$fraction": [value.numerator, value.denominator]}
    if is_dataclass(value) and not isinstance(value, type):
        return encode_payload(asdict(value), directory)
    if isinstance(value, dict):
        if value and all(type(key) is int for key in value):
            return {
                "$intmap": [
                    [key, encode_payload(item, directory)] for key, item in sorted(value.items())
                ]
            }
        if any(not isinstance(key, str) for key in value):
            raise TypeError("evidence JSON keys must be strings")
        return {key: encode_payload(item, directory) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [encode_payload(item, directory) for item in value]
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    raise TypeError(f"unsupported evidence value: {type(value).__name__}")


def decode_payload(value: Any, directory: Path) -> Any:
    if isinstance(value, list):
        return [decode_payload(item, directory) for item in value]
    if not isinstance(value, dict):
        return value
    if "$bytes" in value:
        return bytes.fromhex(value["$bytes"])
    if "$blob" in value:
        filename = value["$blob"]
        if filename != value["sha256"] + ".bin" or Path(filename).name != filename:
            raise ValueError("invalid blob reference")
        path = directory / filename
        if (
            path.is_symlink()
            or path.stat().st_size != value["bytes"]
            or sha256_file(path) != value["sha256"]
        ):
            raise ValueError("blob integrity failure")
        return path.read_bytes()
    if "$array" in value:
        result = array(value["typecode"])
        result.frombytes(decode_payload(value["$array"], directory))
        if (
            result.itemsize != value["itemsize"]
            or value["shape"] != [len(result)]
            or value["byteorder"] != "big"
        ):
            raise ValueError("array metadata mismatch")
        if sys.byteorder == "little" and result.itemsize > 1:
            result.byteswap()
        return result
    if "$fraction" in value:
        return Fraction(*value["$fraction"])
    if "$intmap" in value:
        rows = value["$intmap"]
        if any(type(key) is not int for key, _item in rows) or len(
            {key for key, _item in rows}
        ) != len(rows):
            raise ValueError("invalid integer map")
        return {key: decode_payload(item, directory) for key, item in rows}
    return {key: decode_payload(item, directory) for key, item in value.items()}


def load_plan() -> dict[str, Any]:
    plan = json.loads(PLAN_PATH.read_text())
    if plan_hash(plan) != FROZEN_PLAN_HASH:
        raise ValueError("the frozen experimental plan changed; explicit redesign review required")
    from scripts.check_paper_plan import validate

    validate(plan)
    return plan


def save_block(
    root: Path, block: Block, identity: str, manifest_hash: str, result: dict[str, Any]
) -> Path:
    """Commit payload and receipt, then expose the complete directory atomically."""
    status = result.get("status", "completed")
    if status not in STATUSES:
        raise ValueError("unknown scientific status")
    parent = root / block.battery
    destination = parent / block.identity(identity)
    if destination.exists():
        load_block(destination, block, identity, manifest_hash)
        return destination
    parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".attempt-", dir=parent))
    data = encode_payload(result, staging)
    record = {
        "schema": "sigma-paper-block-v1",
        "run_key": block.key(identity),
        "manifest_hash": manifest_hash,
        "status": status,
        "data": data,
    }
    atomic_write(staging / "record.json", canonical_json(record))
    receipt = {
        "schema": "sigma-paper-block-receipt-v1",
        "run_key": block.key(identity),
        "manifest_hash": manifest_hash,
        "files": {
            path.name: {"sha256": sha256_file(path), "bytes": path.stat().st_size}
            for path in sorted(staging.iterdir())
        },
    }
    atomic_write(staging / "receipt.json", canonical_json(receipt))
    os.rename(staging, destination)
    descriptor = os.open(parent, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return destination


def load_block(directory: Path, block: Block, identity: str, manifest_hash: str) -> dict[str, Any]:
    if directory.is_symlink():
        raise ValueError("evidence directory must not be a symlink")
    receipt = json.loads((directory / "receipt.json").read_text())
    if (
        receipt.get("schema") != "sigma-paper-block-receipt-v1"
        or receipt.get("run_key") != list(block.key(identity))
        or receipt.get("manifest_hash") != manifest_hash
    ):
        raise ValueError("block receipt identity mismatch")
    expected = receipt["files"]
    if "record.json" not in expected or set(expected) | {"receipt.json"} != {
        p.name for p in directory.iterdir()
    }:
        raise ValueError("block files do not match receipt")
    for name, metadata in expected.items():
        path = directory / name
        if (
            Path(name).name != name
            or path.is_symlink()
            or path.stat().st_size != metadata["bytes"]
            or sha256_file(path) != metadata["sha256"]
        ):
            raise ValueError("block file integrity failure")
    record = json.loads((directory / "record.json").read_text())
    if (
        record.get("schema") != "sigma-paper-block-v1"
        or record.get("run_key") != list(block.key(identity))
        or record.get("manifest_hash") != manifest_hash
        or record.get("status") not in STATUSES
    ):
        raise ValueError("block record identity or status mismatch")
    return {"status": record["status"], "data": decode_payload(record["data"], directory)}


def source_manifest() -> dict[str, str]:
    """Bind executable and normative inputs; the later article is a separate artifact."""
    files = [p for name in ("sigma", "reference") for p in (ROOT / name).rglob("*.py")]
    files += [
        ROOT / "experiments" / name
        for name in (
            "seeds.py",
            "reduced.py",
            "trajectory.py",
            "windows.py",
            "conformity.py",
            "dependency.py",
            "adaptivity.py",
            "construction.py",
            "performance.py",
            "statistics.py",
            "figures.py",
            "resources.py",
            "runner.py",
            "automatic.py",
            "plan.json",
            "REDUCED-MODEL.md",
            "CONFORMITY-DEPENDENCY.md",
            "REPORTING.md",
        )
    ]
    files += [
        ROOT / name
        for name in (
            "pyproject.toml",
            "requirements-paper.lock",
            "specification/SIGMA.md",
            "specification/SECURITY-ANALYSIS.md",
            "docs/paper-performance-adaptivity-protocol.md",
            "docs/SIGMA-PAPER-PLAN.md",
            "AGENTS.md",
            "MANIFEST.in",
            "scripts/check_paper_plan.py",
            "scripts/validate_project.py",
            "scripts/generate_corpus.py",
            "scripts/fuzz_codecs.py",
            "scripts/fuzz_atheris.py",
            "scripts/release_artifacts.py",
        )
    ]
    if any(not p.is_file() or p.is_symlink() for p in files):
        raise ValueError("the complete reviewed source contract is required before execution")
    return {p.relative_to(ROOT).as_posix(): sha256_file(p) for p in sorted(set(files))}


def _automatic_authorization(root: Path) -> dict[str, Any] | None:
    path = root / "resource-ledger.json"
    if not path.exists():
        return None
    envelope = json.loads(path.read_bytes()).get("automatic_campaign_authorization")
    if envelope is None:
        return None
    receipt = envelope["receipt"]
    if (
        envelope["receipt_sha256"] != hashlib.sha256(canonical_json(receipt)).hexdigest()
        or receipt["plan_hash"] != FROZEN_PLAN_HASH
        or receipt["source_hash"] != hashlib.sha256(canonical_json(source_manifest())).hexdigest()
    ):
        raise ValueError("automatic authorization differs from current sources/plan")
    return envelope


def _scientific_attempts(attempts: list[dict[str, Any]]) -> bool:
    return any(
        attempt["phase"] != "pilot"
        and not (
            attempt["phase"] == "report"
            and attempt.get("section") in TECHNICAL_REPORT_SECTIONS
            and "_report" not in attempt.get("command", [])
            and "_worker" not in attempt.get("command", [])
        )
        for attempt in attempts
    )


def freeze_manifest(root: Path, phase: str, *, master: bytes) -> dict[str, Any]:
    if phase not in {"pilot", "confirmatory"}:
        raise ValueError("explicit experiment phase required")
    if not isinstance(master, bytes) or len(master) != 32:
        raise ValueError("a 256-bit master seed is required")
    plan = load_plan()
    sources = source_manifest()
    blocks = expand_plan(plan)
    source_hash = hashlib.sha256(canonical_json(sources)).hexdigest()
    manifest = {
        "schema": "sigma-paper-manifest-v1",
        "plan_hash": plan_hash(plan),
        "phase": phase,
        "master_seed_hex": master.hex(),
        "source_hash": source_hash,
        "source_files": sources,
        "seed_contract": "experiments/seeds.py; SHAKE256 typed pages v1",
        "environment": observed_environment(),
        "dispatch_order": [
            block.identity(FROZEN_PLAN_HASH) for block in ordered_blocks(blocks, master, phase)
        ],
        "blocks": [
            {
                **asdict(block),
                "block_id": block.identity(FROZEN_PLAN_HASH),
                "block_seed_hex": block_seed(master, phase, block).hex(),
                "input_seed_hex": input_seed(master, phase, block).hex(),
            }
            for block in blocks
        ],
    }
    authorization = _automatic_authorization(root)
    if authorization is not None:
        manifest["execution_authorization_sha256"] = authorization["receipt_sha256"]
    if phase == "confirmatory":
        manifest["dependencies"] = _confirmatory_dependencies(root)
    digest = hashlib.sha256(canonical_json(manifest)).hexdigest()
    directory = root / phase / digest
    path = directory / "manifest.json"
    data = canonical_json(manifest)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("frozen manifest changed")
    else:
        atomic_write(path, data)
    return {**manifest, "manifest_hash": digest, "directory": str(directory)}


def load_manifest(path: Path, *, expected_phase: str | None = None) -> dict[str, Any]:
    raw = path.read_bytes()
    manifest = json.loads(raw)
    digest = hashlib.sha256(canonical_json(manifest)).hexdigest()
    if (
        raw != canonical_json(manifest)
        or manifest.get("schema") != "sigma-paper-manifest-v1"
        or manifest.get("plan_hash") != FROZEN_PLAN_HASH
        or path.parent.name != digest
    ):
        raise ValueError("manifest integrity or identity failure")
    if expected_phase is not None and manifest.get("phase") != expected_phase:
        raise ValueError("active manifest phase differs from its pointer")
    sources = source_manifest()
    if manifest.get("source_files") != sources:
        raise ValueError("source changed after freeze; reviewed sources required")
    authorization = _automatic_authorization(path.parent.parent.parent)
    if manifest.get("execution_authorization_sha256") != (
        authorization["receipt_sha256"] if authorization else None
    ):
        raise ValueError("manifest execution authorization differs from its ledger")
    if authorization is not None and (
        manifest.get("phase") not in {"pilot", "confirmatory"}
        or manifest.get("master_seed_hex")
        != authorization["receipt"][manifest["phase"] + "_master_seed_hex"]
    ):
        raise ValueError("manifest differs from its preselected authorized seed")
    if manifest.get("environment") != observed_environment():
        raise ValueError("execution environment differs from the frozen manifest")
    master = bytes.fromhex(manifest["master_seed_hex"])
    if (
        manifest.get("phase") not in {"pilot", "confirmatory"}
        or len(master) != 32
        or manifest.get("source_hash") != hashlib.sha256(canonical_json(sources)).hexdigest()
    ):
        raise ValueError("manifest phase, seed or source identity mismatch")
    expected = [
        {
            **asdict(block),
            "block_id": block.identity(FROZEN_PLAN_HASH),
            "block_seed_hex": block_seed(master, manifest["phase"], block).hex(),
            "input_seed_hex": input_seed(master, manifest["phase"], block).hex(),
        }
        for block in expand_plan(load_plan())
    ]
    if manifest.get("blocks") != expected:
        raise ValueError("frozen block/seed set differs from exact plan expansion")
    if manifest.get("dispatch_order") != [
        block.identity(FROZEN_PLAN_HASH)
        for block in ordered_blocks(expand_plan(load_plan()), master, manifest["phase"])
    ]:
        raise ValueError("frozen timing/dependency order changed")
    if manifest["phase"] == "confirmatory" and manifest.get(
        "dependencies"
    ) != _confirmatory_dependencies(path.parent.parent.parent):
        raise ValueError("frozen pilot/calibration dependencies changed")
    return {**manifest, "manifest_hash": digest, "directory": str(path.parent)}


def _confirmatory_dependencies(root: Path) -> dict[str, str]:
    pointer = json.loads((root / "active-pilot.json").read_text())
    pilot = Path(pointer["manifest"])
    if not pilot.resolve().is_relative_to((root / "pilot").resolve()) or any(
        p.is_symlink() for p in (pilot, *pilot.parents)
    ):
        raise ValueError("pilot dependency escapes workspace or uses symlinks")
    checked = load_manifest(pilot, expected_phase="pilot")
    return {
        "pilot_manifest_hash": checked["manifest_hash"],
        "pilot_projection_sha256": sha256_file(root / "pilot-projection.json"),
        "calibration_sha256": sha256_file(root / "calibration.json"),
    }


def _suite(name: str) -> Any:
    from sigma import Suite

    return {
        "Sigma-Wide": Suite.WIDE,
        "Sigma-Deep": Suite.DEEP,
        "Sigma-DeepVector": Suite.DEEP_VECTOR,
    }[name]


def _related(block: Block, section: str) -> Block:
    parameters = {**block.parameters, "section": section}
    cell_parameters = {key: value for key, value in parameters.items() if key != "section"}
    return Block(
        block.battery,
        section + ":" + canonical_json(cell_parameters).decode(),
        block.block,
        parameters,
    )


def _window_payload(result: dict[str, Any], prepared: Any) -> dict[str, Any]:
    from dataclasses import fields

    tables = result["tables"]
    result["prepared"] = asdict(prepared)
    result["tables"] = {
        name: {
            field.name: getattr(table, field.name)
            for field in fields(table)
            if field.name != "prepared"
        }
        for name, table in tables.items()
    }
    return result


def performance_job(block: Block) -> dict[str, Any]:
    p = block.parameters
    section = p["section"]
    job = {
        "battery": "P1" if section == "instrumentation" else section,
        "suite": p["suite"],
        "bytes": p["size"],
    }
    for source, target in (
        ("controls", "control"),
        ("operations", "operation"),
        ("backends", "backend"),
        ("chunk_bytes", "chunk_bytes"),
    ):
        if source in p:
            job[target] = p[source]
    if "conditions" in p:
        job.update({key: value for key, value in p["conditions"].items() if key in {"t", "k"}})
        job["mode"] = p.get("treatment", "HistoryAdaptive")
    return job


def ordered_blocks(blocks: tuple[Block, ...], master: bytes, phase: str) -> tuple[Block, ...]:
    """Random order within fixed dependency layers; timings have no competing battery."""
    from .seeds import SeedStream

    groups = [
        [b for b in blocks if b.battery == "C"],
        [
            b
            for b in blocks
            if b.battery in {"T", "W"} or b.parameters["section"] in {"D1-D2", "D4", "A3"}
        ],
        [b for b in blocks if b.parameters["section"] == "D3"],
        [b for b in blocks if b.parameters["section"] == "A1"],
        [b for b in blocks if b.parameters["section"] == "A2"],
        [b for b in blocks if b.parameters["section"] in {"P1", "instrumentation"}],
        [
            b
            for b in blocks
            if b.battery == "P" and b.parameters["section"] not in {"P1", "instrumentation"}
        ],
    ]
    result: list[Block] = []
    for index, group in enumerate(groups):
        result.extend(
            group[i]
            for i in SeedStream(
                master, "timing-order", phase.encode(), index_bytes(index)
            ).permutation(len(group))
        )
    return tuple(result)


def observed_environment() -> dict[str, Any]:
    import ssl

    return {
        "python": sys.version,
        "executable": sys.executable,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count(),
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
        "cpu_model": next(
            (
                line.split(":", 1)[1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            "unavailable",
        ),
        "byteorder": sys.byteorder,
        "openssl": ssl.OPENSSL_VERSION,
        "packages": {
            dist.metadata["Name"]: dist.version for dist in importlib.metadata.distributions()
        },
    }


def execute_block(
    block: Block,
    manifest: dict[str, Any],
    *,
    calibration: dict[str, Any] | None = None,
    pilot: bool = False,
) -> dict[str, Any]:
    """A worker runs exactly its frozen block; it never schedules another block."""
    from .seeds import SeedStream

    parameters = block.parameters
    section = parameters["section"]
    master = bytes.fromhex(manifest["master_seed_hex"])
    seed = input_seed(master, manifest["phase"], block)
    directory = Path(manifest["directory"])
    if block.battery == "C":
        from . import conformity

        if section == "C3-negative":
            return conformity.negative_cases(seed, _suite(parameters["suite"]))
        if section == "C3-mutation":
            return conformity.mutation_block(
                seed,
                parameters["parser"],
                parameters["mutation_class"],
                mutations=parameters["mutations"],
            )
        vector = conformity.reference_vector(
            seed, _suite(parameters["suite"]), parameters["size"], block.block
        )
        plan = load_plan()["batteries"]["C"]
        routes = [
            "bytes",
            "file",
            "reader-4096",
            "reader-65536",
            "incremental-4096",
            "incremental-1048576",
        ]
        if parameters["size"] in plan["C2"]["one_byte_sizes"]:
            routes.append("incremental-1")
        if parameters["suite"] in plan["C2"]["parallel"]["suites"] and block.block == 0:
            routes += plan["C2"]["parallel"]["backends"]
        results = [conformity.check_route(vector, route) for route in routes]
        return {
            "status": "completed"
            if all(row["status"] == "completed" for row in results)
            else "error",
            "vector": vector,
            "routes": results,
            "reference_vectors": 1,
            "implementation_evaluations": len(results),
        }
    if block.battery == "T":
        from .trajectory import trajectory_t1, trajectory_t2

        context = SeedStream(seed, "context").read(32)
        return (trajectory_t1 if section == "T1" else trajectory_t2)(context)
    if block.battery == "W":
        from .reduced import prepare_candidates
        from .windows import build_window_block

        count = (
            load_plan()["pilot"]["W"]["candidates"]
            if pilot
            else load_plan()["batteries"]["W"]["candidates"]
        )
        prepared = prepare_candidates(SeedStream(seed, "context").read(32), range(count))
        permutations = [
            SeedStream(seed, "permutation", index_bytes(index)).permutation(count)
            for index in range(load_plan()["batteries"]["W"]["permutations_per_context"])
        ]
        result = build_window_block(prepared, permutations=permutations)
        return _window_payload(result, prepared)
    if block.battery == "D":
        from . import dependency

        if section == "D4":
            return dependency.d4_block(seed, frames=256 if pilot else 4096)
        if section == "D3":
            source = next(
                b
                for b in expand_plan(load_plan())
                if b.parameters == {"section": "D1-D2", "size": 128, "corpus": "uniform"}
                and b.block == block.block
            )
            primary = load_block(
                directory / "D" / source.identity(FROZEN_PLAN_HASH),
                source,
                FROZEN_PLAN_HASH,
                manifest["manifest_hash"],
            )
            return dependency.d3_block(primary["data"])
        return dependency.d1_block(seed, parameters["size"], parameters["corpus"], block.block)
    if block.battery == "A":
        from . import adaptivity

        if section == "A3":
            return adaptivity.a3_block(seed, parameters["size"], parameters["histories"])
        if section == "A1":
            return adaptivity.a1_block(seed, _suite(parameters["suite"]))
        source = _related(block, "A1")
        preparation = load_block(
            directory / "A" / source.identity(FROZEN_PLAN_HASH),
            source,
            FROZEN_PLAN_HASH,
            manifest["manifest_hash"],
        )
        if preparation["status"] != "completed":
            raise ValueError("A2 requires a complete validated A1 block")
        return adaptivity.a2_block(preparation["data"])
    if block.battery == "P":
        from . import performance

        if calibration is None:
            raise ValueError("explicit calibration record required for performance")
        job = performance_job(block)
        baseline = None
        if section in {"P2", "P3", "P7", "P8"}:
            baseline_block = next(
                b
                for b in expand_plan(load_plan())
                if b.parameters
                == {"section": "P1", "suite": parameters["suite"], "size": parameters["size"]}
                and b.block == block.block
            )
            loaded = load_block(
                directory / "P" / baseline_block.identity(FROZEN_PLAN_HASH),
                baseline_block,
                FROZEN_PLAN_HASH,
                manifest["manifest_hash"],
            )
            if loaded["status"] != "completed":
                raise ValueError("performance requires a complete paired P1 block")
            baseline = dict(loaded["data"]["metrics"])
            if section == "P3":
                instrument = _related(baseline_block, "instrumentation")
                counted = load_block(
                    directory / "P" / instrument.identity(FROZEN_PLAN_HASH),
                    instrument,
                    FROZEN_PLAN_HASH,
                    manifest["manifest_hash"],
                )
                if counted["status"] != "completed" or any(
                    counted["data"]["metrics"][key] != baseline[key]
                    for key in ("input_sha256", "context_hex", "wire_hex")
                ):
                    raise ValueError("instrumentation differs from paired P1 construction")
                baseline["primitive_counts"] = counted["data"]["metrics"]["primitive_counts"]
        limits = load_plan()["budgets"]
        return performance.run_block(
            job,
            seed,
            calibration,
            scratch=directory / "scratch",
            baseline=baseline,
            timeout_seconds=limits["wall_minutes"] * 60,
            cpu_limit_ns=limits["cpu_minutes"]["P"] * 60_000_000_000,
            instrumentation=section == "instrumentation",
            managed_process_group=True,
        )
    raise ValueError("unknown scientific battery")


def pilot_blocks(blocks: tuple[Block, ...]) -> tuple[Block, ...]:
    """The approved pilot plus explicit short coverage of every remaining component."""
    selected = []
    for block in blocks:
        p, index = block.parameters, block.block
        section, size = p["section"], p.get("size", 0)
        include = (
            (
                block.battery == "C"
                and (section != "C1-C2" or (index == 0 and size in {1, 137, 1048577}))
            )
            or (block.battery == "T" and index < 2)
            or (block.battery == "W" and index < 2)
            or (
                section == "D1-D2"
                and ((index < 13 and size == 128 and p["corpus"] == "uniform") or index == 0)
            )
            or (section in {"D3", "D4"} and index < 2)
            or (section in {"A1", "A2"} and index == 0)
            or (section == "A3" and index < 2)
            or (section == "P1" and index < 3)
            or (section == "P5" and index == 0 and size == 268435456)
            or (block.battery == "P" and section not in {"P1", "P5"} and index == 0)
        )
        if include:
            selected.append(block)
    return tuple(selected)


def _block_from_manifest(row: dict[str, Any]) -> Block:
    return Block(row["battery"], row["cell"], row["block"], row["parameters"])


def _depths(value: Any) -> list[int]:
    depths: list[int] = []
    if isinstance(value, dict):
        if type(value.get("target_round")) is int and type(value.get("state_count")) is int:
            depths.append(value["target_round"] + value["state_count"] - 1)
        elif type(value.get("t")) is int and type(value.get("k")) is int:
            depths.append(value["t"] + value["k"] - 1)
        for item in value.values():
            if isinstance(item, (dict, list, tuple)):
                depths.extend(_depths(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, (dict, list, tuple)):
                depths.extend(_depths(item))
    return depths


def _worker(
    manifest_path: Path, block_id: str, output: Path, calibration_path: Path | None
) -> None:
    started, cpu = time.perf_counter_ns(), time.process_time_ns()
    manifest = load_manifest(manifest_path)
    if manifest["phase"] == "pilot" and block_id not in {
        b.identity(FROZEN_PLAN_HASH) for b in pilot_blocks(expand_plan(load_plan()))
    }:
        raise ValueError("block is outside the frozen pilot subset")
    block = next(
        _block_from_manifest(row) for row in manifest["blocks"] if row["block_id"] == block_id
    )
    calibration = json.loads(calibration_path.read_text()) if calibration_path else None
    try:
        result = execute_block(
            block, manifest, calibration=calibration, pilot=manifest["phase"] == "pilot"
        )
    except Exception as exc:
        result = {"status": "error", "reason": str(exc), "error_class": type(exc).__name__}
        import traceback

        result["traceback"] = traceback.format_exc()
    directory = save_block(
        Path(manifest["directory"]), block, FROZEN_PLAN_HASH, manifest["manifest_hash"], result
    )
    atomic_write(
        output,
        canonical_json(
            {
                "schema": "sigma-paper-worker-summary-v1",
                "block_id": block_id,
                "block_wall_ns": time.perf_counter_ns() - started,
                "worker_self_cpu_ns": time.process_time_ns() - cpu,
                "status": result.get("status", "completed"),
                "receipt_sha256": sha256_file(directory / "receipt.json"),
                "retained_bytes": sum(p.stat().st_size for p in directory.iterdir()),
                "metrics": result.get(
                    "metrics", {"physical_transitions": result.get("physical_transitions")}
                ),
                "observed_depths": _depths(result),
            }
        ),
    )
    if result.get("status", "completed") in {"error", "timeout"}:
        raise SystemExit(1)


def _calibration_provisional(blocks: tuple[Block, ...]) -> dict[str, Any]:
    from .performance import calibrate_lot, calibration_key

    cells = {}
    for block in blocks:
        if block.battery == "P":
            job = performance_job(block)
            cells[calibration_key(job)] = calibrate_lot(
                job,
                100_000_000,
                control_iterations=1 if job.get("control") == "IteratedHash-Time" else None,
            )
    return {
        "schema": "sigma-paper-provisional-calibration-v1",
        "frozen": True,
        "purpose": "pilot single-operation measurement only; not confirmatory calibration",
        "cells": cells,
    }


def _dispatch(
    ledger: Any, manifest: dict[str, Any], block: Block, calibration_path: Path | None
) -> dict[str, Any]:
    from .resources import Job

    block_id = block.identity(FROZEN_PLAN_HASH)
    root = Path(manifest["directory"])
    output, log = root / "jobs" / (block_id + ".json"), root / "logs" / (block_id + ".log")
    command = [
        sys.executable,
        "-m",
        "experiments.runner",
        "_worker",
        "--manifest",
        str(root / "manifest.json"),
        "--block-id",
        block_id,
        "--output",
        str(output),
    ]
    if calibration_path is not None:
        command += ["--calibration", str(calibration_path)]
    backend = block.parameters.get("backends", "")
    workers = int(backend.rsplit("-", 1)[1]) if backend.startswith(("thread-", "process-")) else 1
    attempt = ledger.run(
        Job(
            tuple(command),
            "pilot" if manifest["phase"] == "pilot" else block.battery,
            output,
            log,
            workers=workers,
            section=block.parameters["section"],
            cwd=ROOT,
        )
    )
    if attempt["status"] != "completed":
        raise RuntimeError(f"dispatch stopped: {attempt['status']}: {attempt['reason']}")
    summary = json.loads(output.read_text())
    record = load_block(
        root / block.battery / block_id, block, FROZEN_PLAN_HASH, manifest["manifest_hash"]
    )
    if record["status"] != summary["status"] or summary["receipt_sha256"] != sha256_file(
        root / block.battery / block_id / "receipt.json"
    ):
        raise ValueError("worker summary does not match committed evidence")
    return {
        **summary,
        "block": asdict(block),
        "charged_cpu_ns": attempt["charged_child_cpu_ns"],
        "attempt_wall_ns": attempt["finished_wall_ns"] - attempt["started_wall_ns"],
    }


def _freeze_calibration(root: Path, summaries: list[dict[str, Any]]) -> Path:
    from .performance import calibrate_lot, calibrate_time_control, calibration_key

    observations: dict[str, list[dict[str, Any]]] = {}
    sigma_times: dict[tuple[str, int], list[int]] = {}
    for row in summaries:
        block = _block_from_manifest(row["block"])
        if block.battery != "P" or block.parameters["section"] == "instrumentation":
            continue
        metrics = row["metrics"]
        if (
            row["status"] != "completed"
            or not isinstance(metrics, dict)
            or metrics.get("wall_time_ns", 0) <= 0
        ):
            raise ValueError("pilot performance cell is incomplete; no inferred replacement")
        key = calibration_key(performance_job(block))
        observations.setdefault(key, []).append(row)
        if block.parameters["section"] == "P1" and block.parameters["suite"].startswith("Sigma-"):
            sigma_times.setdefault(
                (block.parameters["suite"], block.parameters["size"]), []
            ).append(round(metrics["wall_time_ns"]))
    cells = {}
    for key, rows in observations.items():
        block = _block_from_manifest(rows[0]["block"])
        job = performance_job(block)
        # The rule is fixed from the pilot, never adjusted to confirmatory observations.
        control = None
        if job.get("control") == "IteratedHash-Time":
            sigma = max(sigma_times[job["suite"], job["bytes"]])
            one = max(round(row["metrics"]["wall_time_ns"]) for row in rows)
            control = calibrate_time_control(sigma, one)
        # The fastest pilot operation determines the lot; projection uses the slowest observed cost.
        cells[key] = calibrate_lot(
            job,
            min(round(row["metrics"]["wall_time_ns"]) for row in rows) * (control or 1),
            control_iterations=control,
        )
    for block in expand_plan(load_plan()):
        if block.parameters["section"] == "P5":
            cells.setdefault(
                calibration_key(performance_job(block)),
                {
                    "lot_iterations": 1,
                    "target_lot_ns": 100000000,
                    "warmups": 2,
                    "single_file_operation": True,
                },
            )
    calibration = {
        "schema": "sigma-paper-calibration-v1",
        "frozen": True,
        "rule": "100ms lot 1..8192, two warmups; time-control ceil(max paired pilot Sigma ns / max measured one-iteration ns)",
        "pilot_observation_ids": {
            key: [row["block_id"] for row in rows] for key, rows in observations.items()
        },
        "cells": cells,
    }
    path = root / "calibration.json"
    data = canonical_json(calibration)
    if path.exists() and path.read_bytes() != data:
        raise ValueError("pilot calibration already frozen; do not overwrite")
    if not path.exists():
        atomic_write(path, data)
    return path


def _gate_sources(report_path: Path, review_path: Path) -> dict[str, Any]:
    from scripts.validate_project import engineering_sources

    report, review = json.loads(report_path.read_text()), json.loads(review_path.read_text())
    if report.get("passed") is not True or report.get("fuzz_iterations_per_codec", 0) < 10000:
        raise ValueError("the complete engineering gate must pass first")
    if report.get("source_files") != engineering_sources():
        raise ValueError("engineering gate source binding is incomplete or changed")
    sources = source_manifest()
    if (
        review.get("S1") != "passed"
        or review.get("S2") != "passed"
        or review.get("source_files") != sources
    ):
        raise ValueError("independent S1/S2 review of these exact sources is required")
    if (ROOT / ".github" / "workflows").exists() and any(
        (ROOT / ".github" / "workflows").iterdir()
    ):
        raise ValueError("Action workflows must be absent in the active research branch")
    return {
        "engineering_report_sha256": sha256_file(report_path),
        "independent_review_sha256": sha256_file(review_path),
        "source_hash": hashlib.sha256(canonical_json(sources)).hexdigest(),
    }


def prepare_automatic_campaign(
    root: Path, engineering: Path, review: Path, receipt: dict[str, Any]
) -> dict[str, Any]:
    """Prepare one explicitly authorized source/seed identity in the original ledger."""
    from .resources import BudgetLedger

    gate = _gate_sources(engineering, review)
    if receipt.get("source_hash") != gate["source_hash"]:
        raise ValueError("automatic authorization must name these reviewed sources")
    try:
        seeds = [
            bytes.fromhex(receipt[phase + "_master_seed_hex"])
            for phase in ("pilot", "confirmatory")
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("both automatic campaign seeds must be preselected") from exc
    if (
        any(len(seed) != 32 for seed in seeds)
        or seeds[0] == seeds[1]
        or any(
            seed.hex() != receipt[phase + "_master_seed_hex"]
            for phase, seed in zip(("pilot", "confirmatory"), seeds, strict=True)
        )
    ):
        raise ValueError("distinct 256-bit pilot and confirmatory seeds required")
    ledger = BudgetLedger(root, load_plan())
    ledger.phase = "report"
    state = ledger.snapshot()
    digest = hashlib.sha256(canonical_json(receipt)).hexdigest()
    history = root / "authorization-history" / digest
    prepared_path = history / "prepared.json"
    if state.get("automatic_campaign_authorization") is not None:
        envelope = state["automatic_campaign_authorization"]
        if envelope["receipt_sha256"] != digest or not prepared_path.is_file():
            raise ValueError(
                "incomplete/different authorized preparation requires review; never reseed"
            )
        prepared = json.loads(prepared_path.read_bytes())
        pilot = _active_manifest(root, "pilot")
        if (
            prepared["pilot_manifest_hash"] != pilot["manifest_hash"]
            or prepared["authorization_sha256"] != digest
            or prepared["readiness_sha256"] != sha256_file(root / "readiness.json")
        ):
            raise ValueError("prepared automatic pilot identity changed")
        return {
            "authorization": envelope,
            "pilot_manifest": pilot,
            "readiness": _load_readiness(root),
            "history_directory": str(history),
        }
    if (
        _scientific_attempts(state.get("attempts", []))
        or (root / "active-confirmatory.json").exists()
        or ((root / "confirmatory").exists() and any((root / "confirmatory").iterdir()))
    ):
        raise ValueError(
            "existing scientific/ambiguous report evidence forbids another seed identity"
        )
    pointer = root / "active-pilot.json"
    old_path = Path(json.loads(pointer.read_bytes())["manifest"])
    if not old_path.resolve().is_relative_to((root / "pilot").resolve()) or any(
        path.is_symlink() for path in (old_path, *old_path.parents)
    ):
        raise ValueError("previous pilot pointer escapes its original workspace")
    old_bytes = old_path.read_bytes()
    old = json.loads(old_bytes)
    if (
        old_bytes != canonical_json(old)
        or hashlib.sha256(old_bytes).hexdigest() != receipt.get("previous_pilot_manifest_hash")
        or old.get("phase") != "pilot"
        or any(seed.hex() == old.get("master_seed_hex") for seed in seeds)
    ):
        raise ValueError("previous pilot identity/seed differs from authorization")
    names = (
        "readiness.json",
        "active-pilot.json",
        "calibration.json",
        "provisional-pilot-calibration.json",
        "pilot-outcome.json",
        "pilot-projection.json",
    )
    for name in (*names, "previous-pilot-manifest.json"):
        path = root / name
        data = (
            old_bytes
            if name == "previous-pilot-manifest.json"
            else (path.read_bytes() if path.exists() else None)
        )
        if data is not None:
            target = history / name
            if target.exists() and target.read_bytes() != data:
                raise ValueError("authorization history already contains different evidence")
            if not target.exists():
                atomic_write(target, data)
    envelope = ledger.authorize_automatic_campaign(receipt)
    for name in names:
        (root / name).unlink(missing_ok=True)
    readiness = prepare_check(root, engineering, review)
    pilot = _active_manifest(root, "pilot")
    atomic_write(
        prepared_path,
        canonical_json(
            {
                "authorization_sha256": digest,
                "pilot_manifest_hash": pilot["manifest_hash"],
                "readiness_sha256": sha256_file(root / "readiness.json"),
            }
        ),
    )
    return {
        "authorization": envelope,
        "pilot_manifest": pilot,
        "readiness": readiness,
        "history_directory": str(history),
    }


def prepare_check(root: Path, engineering: Path, review: Path) -> dict[str, Any]:
    gate = _gate_sources(engineering, review)
    plan, sources = load_plan(), source_manifest()
    if len(expand_plan(plan)) != 4153:
        raise ValueError("matrix coverage changed")
    # The observed environment and exact source mapping are bound before any pilot.
    checked = {
        "schema": "sigma-paper-readiness-v1",
        **gate,
        "source_files": sources,
        "environment": observed_environment(),
        "plan_hash": FROZEN_PLAN_HASH,
        "independent_review": str(review.absolute()),
        "engineering_report": str(engineering.absolute()),
        "scientific_acquisition_authorized": False,
    }
    authorization = _automatic_authorization(root)
    if authorization is not None:
        checked["execution_authorization_sha256"] = authorization["receipt_sha256"]
    target = root / "readiness.json"
    root.mkdir(parents=True, exist_ok=True)
    disk = os.statvfs(root)
    if disk.f_bavail * disk.f_frsize < 4 << 30:
        raise ValueError("preflight requires room for separate 2GiB retention and scratch caps")
    data = canonical_json(checked)
    if target.exists() and target.read_bytes() != data:
        raise ValueError(
            "readiness already exists for a different source/review; preserve and inspect it"
        )
    if not target.exists():
        atomic_write(target, data)
    return checked


def _load_readiness(root: Path) -> dict[str, Any]:
    checked = json.loads((root / "readiness.json").read_text())
    expected = _gate_sources(
        Path(checked["engineering_report"]), Path(checked["independent_review"])
    )
    authorization = _automatic_authorization(root)
    if (
        any(checked.get(key) != value for key, value in expected.items())
        or checked.get("environment") != observed_environment()
        or checked.get("plan_hash") != FROZEN_PLAN_HASH
        or checked.get("execution_authorization_sha256")
        != (authorization["receipt_sha256"] if authorization else None)
    ):
        raise ValueError("readiness differs from current sources/review/environment")
    return checked


def _active_manifest(root: Path, phase: str) -> dict[str, Any]:
    pointer = root / ("active-" + phase + ".json")
    if pointer.exists():
        path = Path(json.loads(pointer.read_text())["manifest"])
        resolved_root, resolved = root.resolve(), path.resolve()
        if not resolved.is_relative_to(resolved_root) or any(
            p.is_symlink() for p in (path, *path.parents)
        ):
            raise ValueError("active manifest escapes resource workspace or uses symlinks")
        return load_manifest(path, expected_phase=phase)
    ledger_path = root / "resource-ledger.json"
    authorization = _automatic_authorization(root)
    if (
        ledger_path.exists()
        and json.loads(ledger_path.read_text())["started_wall_ns"] is not None
        and phase != "confirmatory"
        and authorization is None
    ):
        raise ValueError("a started S3 ledger requires its original pilot manifest; never reset it")
    if phase == "confirmatory":
        previous = root / "confirmatory"
        prior_attempts = (
            json.loads(ledger_path.read_text()).get("attempts", []) if ledger_path.exists() else []
        )
        if (previous.exists() and any(previous.iterdir())) or any(
            _scientific_attempts([a]) for a in prior_attempts
        ):
            raise ValueError(
                "original confirmatory identity must be recovered; never choose new seeds after losing its pointer"
            )
    if authorization is not None:
        history = root / "authorization-history" / authorization["receipt_sha256"]
        previous = history / "previous-pilot-manifest.json"
        if (
            not previous.is_file()
            or sha256_file(previous) != authorization["receipt"]["previous_pilot_manifest_hash"]
        ):
            raise ValueError("authorized replacement requires the original pilot history")
    manifest = freeze_manifest(
        root,
        phase,
        master=bytes.fromhex(authorization["receipt"][phase + "_master_seed_hex"])
        if authorization
        else secrets.token_bytes(32),
    )
    atomic_write(
        pointer, canonical_json({"manifest": str(Path(manifest["directory"]) / "manifest.json")})
    )
    return manifest


def _pilot(root: Path) -> dict[str, Any]:
    from .resources import BudgetLedger

    _load_readiness(root)
    manifest = _active_manifest(root, "pilot")
    blocks = pilot_blocks(expand_plan(load_plan()))
    order = ordered_blocks(blocks, bytes.fromhex(manifest["master_seed_hex"]), "pilot")
    provisional_path = root / "provisional-pilot-calibration.json"
    provisional = canonical_json(_calibration_provisional(blocks))
    if provisional_path.exists() and provisional_path.read_bytes() != provisional:
        raise ValueError("provisional pilot rule changed")
    if not provisional_path.exists():
        atomic_write(provisional_path, provisional)
    ledger = BudgetLedger(root, load_plan())
    summaries = [_dispatch(ledger, manifest, block, provisional_path) for block in order]
    calibration = _freeze_calibration(root, summaries)
    authorization = _automatic_authorization(root)
    fixture_root = Path(manifest["directory"]) if authorization else root
    fixture_path, fixture_log = (
        fixture_root / "pilot-report-fixture-artifacts",
        fixture_root / "pilot-report.log",
    )
    from .resources import Job

    attempt = ledger.run(
        Job(
            (
                sys.executable,
                "-m",
                "experiments.runner",
                "_report-fixture",
                "--manifest",
                str(Path(manifest["directory"]) / "manifest.json"),
                "--output",
                str(fixture_path),
            ),
            "pilot",
            fixture_path,
            fixture_log,
            cwd=ROOT,
        )
    )
    if attempt["status"] != "completed":
        raise RuntimeError("report fixture did not complete inside the pilot budget")
    projection = project_resources(
        summaries, attempt, ledger.snapshot(), json.loads(calibration.read_text())
    )
    projection["pilot_manifest_hash"] = manifest["manifest_hash"]
    projection["source_hash"] = manifest["source_hash"]
    ledger.checkpoint("pilot")
    projection = project_resources(
        summaries, attempt, ledger.snapshot(), json.loads(calibration.read_text())
    )
    projection.update(
        pilot_manifest_hash=manifest["manifest_hash"], source_hash=manifest["source_hash"]
    )
    if authorization is not None:
        projection.update(
            execution_authorization_sha256=authorization["receipt_sha256"],
            completed_pilot_block_ids=[row["block_id"] for row in summaries],
            report_fixture_attempt_id=attempt["id"],
            user_authorized_cost_override=True,
        )
    atomic_write(root / "pilot-projection.json", canonical_json(projection))
    ledger.checkpoint("pilot")
    return projection


def project_resources(
    summaries: list[dict[str, Any]],
    report_attempt: dict[str, Any],
    state: dict[str, Any],
    calibration: dict[str, Any],
) -> dict[str, Any]:
    """Measured block costs, worst observed components and 25% reserve; no worker speedup assumption."""
    from .performance import calibration_key
    from .resources import PHASE_MINUTES

    blocks = expand_plan(load_plan())

    def group(block: Block) -> tuple[Any, ...]:
        p = block.parameters
        if block.battery == "P":
            return ("P", p["section"], calibration_key(performance_job(block)))
        if p["section"] == "C1-C2":
            return ("C", "C1-C2", p["suite"])
        return (block.battery, p["section"], p.get("size"), p.get("suite"), p.get("corpus"))

    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for row in summaries:
        groups.setdefault(group(_block_from_manifest(row["block"])), []).append(row)
    cpu = {phase: 0.0 for phase in PHASE_MINUTES}
    wall = dict(cpu)
    retained, scratch = 0.0, float(2 * 268435456)
    missing = []
    cells = []
    for key, grouped in itertools.groupby(sorted(blocks, key=lambda b: repr(group(b))), key=group):
        full = tuple(grouped)
        first = full[0]
        section = first.parameters["section"]
        rows = groups.get(key, [])
        if not rows and section == "P5":
            rows = [
                r
                for r in summaries
                if r["block"]["parameters"]["section"] == "P5"
                and r["block"]["parameters"]["suite"] == first.parameters["suite"]
            ]
        if not rows:
            missing.append(repr(key))
            continue
        depth_factor = 1.0
        variable_rounds = (
            section
            in {
                "C1-C2",
                "C3-negative",
                "C3-mutation",
                "D1-D2",
                "A2",
                "P1",
                "P5",
                "P6",
                "P8",
                "instrumentation",
            }
            or (section == "P7" and first.parameters.get("operations") == "full")
            or (section == "P3" and first.parameters["controls"] == "IteratedHash-Calls")
        )
        if first.battery == "P" and not first.parameters["suite"].startswith("Sigma-"):
            variable_rounds = False
        depth_rows = rows
        if variable_rounds:
            if section == "A2":
                depth_rows = [
                    row
                    for row in rows
                    if isinstance(row.get("observed_depths"), (list, tuple))
                    and len(row["observed_depths"]) in {1, 2}
                    and all(type(d) is int and 3 <= d <= 35 for d in row["observed_depths"])
                ]
            depths = [
                d for row in depth_rows for d in row.get("observed_depths", []) if 3 <= d <= 35
            ]
            depth_factor = 35 / min(depths) if depths else 35.0
        elif section == "P2" or (
            section == "P7" and first.parameters.get("operations") == "structure"
        ):
            depth_factor = 2.0  # Public window bytes can double from k=2 to k=4.
        operation_factor = depth_factor
        maximum_operation_factor = operation_factor
        estimates_cpu, estimates_wall = [], []
        for row in rows:
            metrics = row.get("metrics") or {}
            total_cpu, total_wall = (
                row["charged_cpu_ns"],
                max(row["block_wall_ns"], row["attempt_wall_ns"]),
            )
            if first.battery == "P" and section != "instrumentation":
                job = performance_job(first)
                frozen = calibration["cells"][calibration_key(job)]
                observed_iterations = metrics.get("lot_iterations", 1)
                observed_warmups = metrics.get("warmups", 2)
                op_cpu = metrics["lot_cpu_ns"] / observed_iterations
                op_wall = metrics["wall_time_ns"]
                workload_factor = (
                    frozen.get("control_iterations", 1)
                    if job.get("control") == "IteratedHash-Time"
                    else 1
                )
                operation_factor = depth_factor * workload_factor
                # Input generation, process startup, recording and fsync occur once per independent block.
                overhead_cpu = max(
                    0.0, total_cpu - (observed_iterations + observed_warmups) * op_cpu
                )
                overhead_wall = max(
                    0.0, total_wall - (observed_iterations + observed_warmups) * op_wall
                )
                estimates_cpu.append(
                    overhead_cpu + (frozen["lot_iterations"] + 2) * op_cpu * operation_factor
                )
                estimates_wall.append(
                    overhead_wall + (frozen["lot_iterations"] + 2) * op_wall * operation_factor
                )
            else:
                if first.battery == "W":
                    # No cache savings assumed at N4096: charge every logical transition.
                    operation_factor = max(
                        16.0, 54 * 4096 / max(1, metrics.get("physical_transitions", 0))
                    )
                elif section == "D4":
                    operation_factor = 16.0
                elif section == "A2":
                    # A cheap baseline can reuse one continuation; future blocks can need two.
                    operation_factor = (
                        depth_factor * 2 / len(row["observed_depths"])
                        if row in depth_rows
                        else 70.0
                    )
                estimates_cpu.append(total_cpu * operation_factor)
                estimates_wall.append(total_wall * operation_factor)
            maximum_operation_factor = max(maximum_operation_factor, operation_factor)
            scratch = max(scratch, float(metrics.get("scratch_sample_peak_bytes", 0)))
        phase = first.battery
        cost_cpu, cost_wall = max(estimates_cpu) * len(full), max(estimates_wall) * len(full)
        cpu[phase] += cost_cpu
        wall[phase] += cost_wall
        size_factor = 16 if first.battery == "W" or section == "D4" else max(2.0, depth_factor)
        cost_bytes = (max(r["retained_bytes"] for r in rows) * size_factor + 10000) * len(full)
        retained += cost_bytes
        cells.append(
            {
                "group": list(key),
                "blocks": len(full),
                "cpu_ns": cost_cpu,
                "wall_ns": cost_wall,
                "retained_bytes": cost_bytes,
                "operation_factor": maximum_operation_factor,
            }
        )
    cpu["report"] = report_attempt["charged_child_cpu_ns"]
    wall["report"] = report_attempt["finished_wall_ns"] - report_attempt["started_wall_ns"]
    cpu["pilot"] = state["phase_cpu_ns"]["pilot"]
    wall["pilot"] = state["elapsed_wall_ns"]
    # Supervisor overhead was charged in the pilot; reserve its per-dispatch share in every phase.
    parent = max(0, cpu["pilot"] - sum(r["charged_cpu_ns"] for r in summaries) - cpu["report"])
    per_dispatch_parent = parent / max(1, len(summaries))
    for phase in "CTWDAP":
        count = sum(b.battery == phase for b in blocks)
        cpu[phase] += per_dispatch_parent * count
        wall[phase] += per_dispatch_parent * count
    violations = [
        f"{phase} CPU"
        for phase, minutes in PHASE_MINUTES.items()
        if cpu[phase] > minutes * 60_000_000_000 * 0.75
    ]
    if sum(cpu.values()) > 480 * 60_000_000_000 * 0.75:
        violations.append("total CPU")
    if sum(wall.values()) > 240 * 60_000_000_000 * 0.75:
        violations.append("total serial wall")
    if retained + state.get("retained_bytes", 0) > (2 << 30) * 0.75:
        violations.append("retained bytes")
    if scratch > (2 << 30) * 0.75:
        violations.append("scratch bytes")
    if missing:
        violations.append("unmeasured cells")
    return {
        "schema": "sigma-paper-pilot-projection-v1",
        "plan_hash": FROZEN_PLAN_HASH,
        "passed": not violations,
        "violations": violations,
        "unmeasured": missing,
        "projected_cpu_ns": cpu,
        "projected_serial_wall_ns": wall,
        "projected_retained_bytes": retained,
        "projected_scratch_bytes": scratch,
        "cells": cells,
        "reserve_fraction": 0.25,
        "rule": "max observed full-block overhead+worst observed operation; explicit dimensions/depth; full-size report fixture; serialized execution",
        "calibration_sha256": hashlib.sha256(canonical_json(calibration)).hexdigest(),
        "acquisition_authorized": not violations,
    }


def audit_records(manifest: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    records, missing = [], []
    root = Path(manifest["directory"])
    expected_paths = set()
    for row in manifest["blocks"]:
        block = _block_from_manifest(row)
        path = root / block.battery / block.identity(FROZEN_PLAN_HASH)
        expected_paths.add(path)
        if not path.exists():
            missing.append(row["block_id"])
            continue
        record = load_block(path, block, FROZEN_PLAN_HASH, manifest["manifest_hash"])
        records.append(
            {
                "block_id": row["block_id"],
                "battery": block.battery,
                "parameters": block.parameters,
                **record,
            }
        )
    extras = [
        str(path)
        for battery in "CTWDAP"
        for path in (root / battery).glob("*")
        if path not in expected_paths
    ]
    valid = {"completed", "no-match", "censored", "not-applicable"}
    invalid = [row["block_id"] for row in records if row["status"] not in valid]
    return records, {
        "schema": "sigma-paper-coverage-audit-v1",
        "plan_hash": FROZEN_PLAN_HASH,
        "manifest_hash": manifest["manifest_hash"],
        "expected": len(manifest["blocks"]),
        "observed": len(records),
        "missing": missing,
        "extra": extras,
        "invalid": invalid,
        "complete": not missing and not extras and not invalid,
        "historical_observations_included": False,
    }


def _report(manifest: dict[str, Any], output: Path, *, fixture: bool = False) -> dict[str, Any]:
    from .figures import make_fixture, report

    if fixture:
        records, fixture_manifest = make_fixture(
            contexts=40, candidates=4096, primary_pairs=400, blocks=manifest["blocks"]
        )
        result = report(
            records, {**manifest, **fixture_manifest, "phase": "fixture"}, output, plan=load_plan()
        )
    else:
        records, coverage = audit_records(manifest)
        result = report(records, manifest, output, plan=load_plan())
        result["runner_audit"] = coverage
    root = Path(manifest["directory"]).parent.parent
    authorization = _automatic_authorization(root)
    if authorization is not None:
        state = json.loads((root / "resource-ledger.json").read_bytes())
        projection_path = root / "pilot-projection.json"
        result["resource_provenance"] = {
            "execution_authorization_sha256": authorization["receipt_sha256"],
            "authorization_receipt": authorization["receipt"],
            "effective_limits": state["limits"],
            "original_plan_projection": json.loads(projection_path.read_bytes())
            if projection_path.exists()
            else None,
            "original_plan_resource_pass_claimed": False,
        }
    atomic_write(output / "runner-report.json", canonical_json(result))
    return result


def _validate_authorized_pilot(
    root: Path, manifest: dict[str, Any], projection: dict[str, Any], authorization: dict[str, Any]
) -> None:
    from .performance import calibration_key
    from .resources import _hash_artifact

    expected = {
        block.identity(FROZEN_PLAN_HASH): block for block in pilot_blocks(expand_plan(load_plan()))
    }
    completed = projection.get("completed_pilot_block_ids", [])
    if (
        len(completed) != len(expected)
        or set(completed) != set(expected)
        or projection.get("execution_authorization_sha256") != authorization["receipt_sha256"]
        or manifest.get("execution_authorization_sha256") != authorization["receipt_sha256"]
    ):
        raise ValueError("authorized acquisition requires the complete new-source pilot")
    directory = Path(manifest["directory"])
    manifest_path = str(directory / "manifest.json")
    state = json.loads((root / "resource-ledger.json").read_bytes())
    attempts = []
    for attempt in state["attempts"]:
        command = attempt.get("command", [])
        if (
            "_worker" in command
            and "--manifest" in command
            and command[command.index("--manifest") + 1] == manifest_path
        ):
            attempts.append(attempt)
    if len(attempts) != len(expected):
        raise ValueError("authorized pilot attempts are incomplete or duplicated")
    observed = set()
    for attempt in attempts:
        command = attempt["command"]
        block_id = command[command.index("--block-id") + 1]
        if (
            block_id not in expected
            or block_id in observed
            or attempt["status"] != "completed"
            or attempt["phase"] != "pilot"
        ):
            raise ValueError("authorized pilot has invalid worker identities/status")
        observed.add(block_id)
        output = directory / "jobs" / (block_id + ".json")
        log = directory / "logs" / (block_id + ".log")
        if (
            str(output) != attempt["output"]
            or str(log) != attempt["log"]
            or sha256_file(output) != attempt["output_sha256"]
            or sha256_file(log) != attempt["log_sha256"]
        ):
            raise ValueError("authorized pilot summary/log evidence changed")
        summary = json.loads(output.read_bytes())
        record_path = directory / expected[block_id].battery / block_id
        record = load_block(
            record_path, expected[block_id], FROZEN_PLAN_HASH, manifest["manifest_hash"]
        )
        if (
            summary["block_id"] != block_id
            or summary["status"] != record["status"]
            or record["status"] in {"error", "timeout"}
            or summary["receipt_sha256"] != sha256_file(record_path / "receipt.json")
        ):
            raise ValueError("authorized pilot scientific receipt is incomplete")
    fixture = next(
        (a for a in state["attempts"] if a["id"] == projection.get("report_fixture_attempt_id")),
        None,
    )
    if fixture is None or fixture["status"] != "completed" or fixture["phase"] != "pilot":
        raise ValueError("authorized acquisition requires its completed report fixture")
    command = fixture.get("command", [])
    if (
        "_report-fixture" not in command
        or "--manifest" not in command
        or command[command.index("--manifest") + 1] != manifest_path
        or fixture["output"] != str(directory / "pilot-report-fixture-artifacts")
        or fixture["log"] != str(directory / "pilot-report.log")
        or _hash_artifact(Path(fixture["output"])) != fixture["output_sha256"]
        or sha256_file(Path(fixture["log"])) != fixture["log_sha256"]
    ):
        raise ValueError("authorized report fixture identity/evidence changed")
    calibration = json.loads((root / "calibration.json").read_bytes())
    keys = {
        calibration_key(performance_job(block))
        for block in expand_plan(load_plan())
        if block.battery == "P" and block.parameters["section"] != "instrumentation"
    }
    if calibration.get("frozen") is not True or set(calibration.get("cells", {})) != keys:
        raise ValueError("authorized acquisition requires complete frozen calibration")


def _validated_projection(
    root: Path, manifest: dict[str, Any], *, require_pass: bool = True
) -> dict[str, Any]:
    projection = json.loads((root / "pilot-projection.json").read_text())
    if (
        projection.get("pilot_manifest_hash") != manifest["manifest_hash"]
        or projection.get("source_hash") != manifest["source_hash"]
        or projection.get("calibration_sha256") != sha256_file(root / "calibration.json")
    ):
        raise ValueError("pilot projection differs from its manifest, sources or calibration")
    authorization = _automatic_authorization(root)
    if authorization is not None:
        _validate_authorized_pilot(root, manifest, projection, authorization)
    if projection.get("passed") is not True and (require_pass or authorization is not None):
        cost_violations = {
            "total CPU",
            "total serial wall",
            "retained bytes",
            "scratch bytes",
            *(phase + " CPU" for phase in ("pilot", "C", "T", "W", "D", "A", "P", "report")),
        }
        if (
            authorization is None
            or projection.get("unmeasured")
            or not set(projection.get("violations", [])) <= cost_violations
        ):
            raise ValueError("the full pilot did not pass its resource projection")
    return projection


def _acquire(root: Path, dispatch_limit: int | None) -> dict[str, Any]:
    from .resources import BudgetLedger

    _load_readiness(root)
    pilot_manifest = _active_manifest(root, "pilot")
    _validated_projection(root, pilot_manifest)
    calibration = root / "calibration.json"
    if dispatch_limit is not None and dispatch_limit < 0:
        raise ValueError("dispatch limit must be nonnegative")
    manifest = _active_manifest(root, "confirmatory")
    order = ordered_blocks(
        expand_plan(load_plan()), bytes.fromhex(manifest["master_seed_hex"]), "confirmatory"
    )
    ledger = BudgetLedger(root, load_plan())
    dispatched = 0
    for block in order:
        path = Path(manifest["directory"]) / block.battery / block.identity(FROZEN_PLAN_HASH)
        existed = path.exists()
        if not existed and dispatch_limit is not None and dispatched >= dispatch_limit:
            break
        _dispatch(ledger, manifest, block, calibration)
        if not existed:
            dispatched += 1
    _records, coverage = audit_records(manifest)
    atomic_write(root / "coverage-audit.json", canonical_json(coverage))
    ledger.checkpoint("report")
    if not coverage["complete"]:
        return {"status": "incomplete", "dispatched": dispatched, "coverage": coverage}
    result = _budgeted_report(root)
    return {
        "status": "completed" if result["coverage"]["exact_complete"] else "incomplete",
        "dispatched": dispatched,
        "coverage": coverage,
        "report": result,
    }


def _budgeted_report(root: Path) -> dict[str, Any]:
    from .resources import BudgetLedger, Job

    manifest = load_manifest(
        Path(json.loads((root / "active-confirmatory.json").read_text())["manifest"]),
        expected_phase="confirmatory",
    )
    target = root / "report"
    ledger = BudgetLedger(root, load_plan())
    attempt = ledger.run(
        Job(
            (
                sys.executable,
                "-m",
                "experiments.runner",
                "_report",
                "--manifest",
                str(Path(manifest["directory"]) / "manifest.json"),
                "--output",
                str(target),
            ),
            "report",
            target,
            root / "report.log",
            cwd=ROOT,
        )
    )
    if attempt["status"] != "completed":
        raise RuntimeError("report failed or exceeded its approved budget; all evidence retained")
    result = json.loads((target / "runner-report.json").read_text())
    ledger.checkpoint("report")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "pilot", "acquire", "report"):
        command = sub.add_parser(name)
        command.add_argument("--workspace", type=Path, required=True)
        if name == "check":
            command.add_argument("--engineering-report", type=Path)
            command.add_argument("--review", type=Path)
        if name == "acquire":
            command.add_argument("--dispatch-limit", type=int)
    for name in ("_worker", "_report", "_report-fixture"):
        command = sub.add_parser(name)
        command.add_argument("--manifest", type=Path, required=True)
        command.add_argument("--output", type=Path, required=True)
        if name == "_worker":
            command.add_argument("--block-id", required=True)
            command.add_argument("--calibration", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            result = (
                prepare_check(args.workspace, args.engineering_report, args.review)
                if args.engineering_report is not None and args.review is not None
                else _load_readiness(args.workspace)
            )
            if (args.engineering_report is None) != (args.review is None):
                raise ValueError("engineering report and independent review are required together")
            if (args.workspace / "pilot-projection.json").exists():
                manifest = load_manifest(
                    Path(
                        json.loads((args.workspace / "active-pilot.json").read_text())["manifest"]
                    ),
                    expected_phase="pilot",
                )
                result["pilot"] = _validated_projection(
                    args.workspace, manifest, require_pass=False
                )
                from .resources import BudgetLedger

                if not (args.workspace / "resource-ledger.json").is_file():
                    raise ValueError(
                        "pilot resource accounting is absent; recover its original ledger"
                    )
                ledger = BudgetLedger(args.workspace, load_plan())
                if ledger.snapshot()["started_wall_ns"] is None:
                    raise ValueError("pilot resource accounting has not started")
                ledger.checkpoint("pilot")
                result["scientific_acquisition_authorized"] = (
                    result["pilot"]["passed"]
                    or _automatic_authorization(args.workspace) is not None
                )
        elif args.command == "pilot":
            result = _pilot(args.workspace)
        elif args.command == "acquire":
            result = _acquire(args.workspace, args.dispatch_limit)
        elif args.command == "report":
            result = _budgeted_report(args.workspace)
        else:
            manifest = load_manifest(args.manifest)
            if args.command == "_worker":
                _worker(args.manifest, args.block_id, args.output, args.calibration)
                return 0
            result = _report(manifest, args.output, fixture=args.command == "_report-fixture")
    except (OSError, ValueError, RuntimeError) as exc:
        outcome = {"status": "blocked", "reason": str(exc)}
        if (
            args.command in {"pilot", "acquire", "report"}
            and (args.workspace / "resource-ledger.json").exists()
            and json.loads((args.workspace / "resource-ledger.json").read_text()).get(
                "started_wall_ns"
            )
            is not None
        ):
            atomic_write(args.workspace / (args.command + "-outcome.json"), canonical_json(outcome))
        print(json.dumps(outcome, sort_keys=True), file=sys.stderr)
        return 2
    visible = {
        key: value
        for key, value in result.items()
        if key
        in {
            "status",
            "passed",
            "violations",
            "plan_hash",
            "source_hash",
            "manifest_hash",
            "scientific_acquisition_authorized",
            "acquisition_authorized",
            "dispatched",
            "coverage",
            "runner_audit",
        }
    }
    print(json.dumps(visible, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
