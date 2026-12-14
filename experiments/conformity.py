"""Conformity blocks for the three official suites; no historical runner imports."""

from __future__ import annotations

import dataclasses
import hashlib
import io
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from experiments.seeds import SeedStream, message_bytes, paper_context
from reference.sigma_reference import evaluate_suite
from sigma import Context, Digest, Hasher, Suite, hash_bytes, hash_file, hash_reader, verify
from sigma.backends import ProcessDeepBranchBackend, ThreadDeepBranchBackend
from sigma.binding import HistoryCommitment, PersistentBinding, RoundBinding, TrajectoryWindow
from sigma.layout import HistoryLayoutPlan
from sigma.outputs.digest import digest_from_evaluation
from sigma.rounds.framing import (
    DeepBranchFrame,
    DeepFoldFrame,
    InitFrame,
    RoundFrame,
    VectorRoundFrame,
)
from sigma.rounds.trajectory import DeepEvaluation, DeepVectorEvaluation
from sigma.sources import BytesSource

SIZES = (
    0,
    1,
    71,
    72,
    73,
    127,
    128,
    129,
    135,
    136,
    137,
    4095,
    4096,
    4097,
    1048575,
    1048576,
    1048577,
)


class WireValue(Protocol):
    def to_bytes(self) -> bytes: ...


PARSERS: dict[str, Callable[[bytes], WireValue]] = {
    "context": Context.from_bytes,
    "binding": PersistentBinding.from_bytes,
    "history": HistoryCommitment.from_bytes,
    "layout-plan": HistoryLayoutPlan.from_bytes,
    "window": TrajectoryWindow.from_bytes,
    "digest": Digest.from_bytes,
}
MUTATION_CLASSES = (
    "truncate",
    "extend",
    "identifier",
    "field-count",
    "length",
    "duplicate-or-order",
    "value",
    "boundary",
)


def context_from_seed(seed: bytes, suite: Suite) -> Context:
    stream = SeedStream(seed, "context")
    return paper_context(suite, stream.read(32))


def _message(seed: bytes, size: int, input_index: int) -> bytes:
    if type(input_index) is not int or input_index not in (0, 1):
        raise ValueError("conformity input index must be 0 or 1")
    return message_bytes(
        seed, size, corpus="uniform" if input_index == 0 else "structured", counter=input_index
    )


def _retained(value: Any) -> Any:
    """Keep small exact objects; bulky transcripts have recipes plus streaming hashes."""
    if isinstance(value, bytes):
        if len(value) <= 65536:
            return {"hex": value.hex()}
        return {"bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
    if isinstance(value, (tuple, list)):
        return [_retained(item) for item in value]
    if isinstance(value, dict):
        return {key: _retained(item) for key, item in value.items()}
    return value


def reference_vector(seed: bytes, suite: Suite, size: int, input_index: int) -> dict[str, Any]:
    """One of 102 independently computed reference vectors; reused by every route."""
    message = _message(seed, size, input_index)
    context = context_from_seed(seed, suite)
    expected = evaluate_suite(
        message,
        suite_id=int(suite),
        salt=context.salt,
        challenge=context.challenge,
        application_context=context.application_context,
    )
    reference_digest = expected["digest"]
    if not isinstance(reference_digest, bytes):
        raise TypeError("independent reference returned non-byte digest")
    return {
        "status": "completed",
        "seed": seed.hex(),
        "suite_id": int(suite),
        "size": size,
        "input_index": input_index,
        "message_sha256": hashlib.sha256(message).hexdigest(),
        "context_hex": context.to_bytes().hex(),
        "digest_hex": reference_digest.hex(),
        "reference": _retained(expected),
    }


def _reference_checks(
    evaluation: Any, message: bytes, reference: dict[str, Any]
) -> dict[str, bool]:
    binding, context = evaluation.prepared.binding, evaluation.context
    initial = InitFrame(context, evaluation.prepared, evaluation.init_layout, BytesSource(message))
    if initial.encoded_length <= 65536:
        initial_retained = _retained(initial.to_bytes())
    else:
        sink = hashlib.sha256()
        initial.write_to(sink)
        initial_retained = {"bytes": initial.encoded_length, "sha256": sink.hexdigest()}
    frames, branch_frames, fold_frames = [], [], []
    for i, (layout, history, state) in enumerate(
        zip(
            evaluation.round_layouts, evaluation.histories[:-1], evaluation.states[:-1], strict=True
        )
    ):
        effective = RoundBinding(binding, history)
        state_frame = (
            VectorRoundFrame(context, effective, layout, i, state)
            if isinstance(evaluation, DeepVectorEvaluation)
            else RoundFrame(context, effective, layout, i, state)
        )
        frames.append(state_frame.to_bytes())
        branch_frames.append(
            tuple(
                DeepBranchFrame(context, i, j, alg, state_frame).to_bytes()
                for j, alg in enumerate(context.joint_algorithms)
            )
            if isinstance(evaluation, (DeepEvaluation, DeepVectorEvaluation))
            else ()
        )
        if isinstance(evaluation, DeepEvaluation):
            fold_frames.append(DeepFoldFrame(context, i, evaluation.branch_outputs[i]).to_bytes())
    actual = {
        "context": context.to_bytes(),
        "cardinality": binding.cardinality.to_bytes(),
        "anchor": binding.anchor.to_bytes(),
        "anchor_components": binding.anchor.components,
        "length_signature": binding.length_signature.to_bytes(),
        "joint": binding.joint_signature.to_bytes(),
        "joint_components": binding.joint_signature.components,
        "binding": binding.to_bytes(),
        "target_round": evaluation.parameters.target_round,
        "state_count": evaluation.parameters.state_count,
        "parameters": evaluation.parameters.to_bytes(),
        "init_layout": evaluation.init_layout.to_bytes(),
        "init_placements": tuple((int(p.field), p.slot) for p in evaluation.init_layout.placements),
        "round_layouts": tuple(row.to_bytes() for row in evaluation.round_layouts),
        "round_placements": tuple(
            tuple((int(p.field), p.slot) for p in row.placements)
            for row in evaluation.round_layouts
        ),
        "histories": tuple(row.to_bytes() for row in evaluation.histories),
        "round_bindings": tuple(
            RoundBinding(binding, h).to_bytes() for h in evaluation.histories[:-1]
        ),
        "round_frames": frames,
        "branch_frames": branch_frames,
        "branch_outputs": getattr(
            evaluation, "branch_outputs", ((),) * len(evaluation.round_layouts)
        ),
        "fold_frames": fold_frames,
        "states": evaluation.states,
        "header": evaluation.header.to_bytes(),
        "window": evaluation.window.to_bytes(),
    }
    checks = {key: _retained(value) == reference[key] for key, value in actual.items()}
    checks["init_frame"] = initial_retained == reference["init_frame"]
    return checks


def check_route(vector: dict[str, Any], route: str) -> dict[str, Any]:
    """One implementation evaluation, compared with an already retained C1 vector."""
    seed = bytes.fromhex(vector["seed"])
    context = context_from_seed(seed, Suite(vector["suite_id"]))
    message = _message(seed, vector["size"], vector["input_index"])
    if (
        hashlib.sha256(message).hexdigest() != vector["message_sha256"]
        or context.to_bytes().hex() != vector["context_hex"]
    ):
        raise ValueError("reference vector recipe does not match its bytes")
    intermediate_checks = {}
    if route == "bytes":
        from sigma import evaluate

        evaluation = evaluate(message, context)
        digest = digest_from_evaluation(evaluation)
        intermediate_checks = _reference_checks(evaluation, message, vector["reference"])
    elif route == "file":
        with tempfile.TemporaryDirectory(prefix="sigma-paper-C-") as temporary:
            path = Path(temporary) / "input.bin"
            path.write_bytes(message)
            digest = hash_file(path, context, snapshot=True)
    elif route.startswith("reader-"):
        size = int(route.split("-", 1)[1])
        if size not in (1, 4096, 65536):
            raise ValueError("unknown reader route")
        digest = hash_reader(io.BytesIO(message), context, read_size=size)
    elif route.startswith("incremental-"):
        size = int(route.split("-", 1)[1])
        if size not in (1, 4096, 1048576):
            raise ValueError("unknown incremental route")
        with Hasher(context) as hasher:
            for offset in range(0, len(message), size):
                hasher.update(message[offset : offset + size])
            digest = hasher.finalize()
    elif route in {"thread-2", "thread-4", "process-2", "process-4"}:
        workers = int(route.rsplit("-", 1)[1])
        backend = (
            ThreadDeepBranchBackend(workers)
            if route.startswith("thread")
            else ProcessDeepBranchBackend(workers)
        )
        digest = hash_bytes(message, context, backend=backend)
    else:
        raise ValueError("unknown conformity route")
    matched = digest.to_bytes().hex() == vector["digest_hex"] and all(intermediate_checks.values())
    return {
        "status": "completed" if matched else "error",
        "route": route,
        "intermediate_checks": intermediate_checks,
        "equal": matched,
        "digest_sha256": hashlib.sha256(digest.to_bytes()).hexdigest(),
    }


def _fields(encoded: bytes) -> list[bytes]:
    values, offset = [], 14
    while offset < len(encoded):
        length = int.from_bytes(encoded[offset + 2 : offset + 6], "big")
        end = offset + 6 + length
        if end > len(encoded):
            raise ValueError("invalid fixture record")
        values.append(encoded[offset:end])
        offset = end
    if offset != len(encoded):
        raise ValueError("invalid fixture record")
    return values


def _record(encoded: bytes, fields: list[bytes]) -> bytes:
    body = b"".join(fields)
    return encoded[:10] + len(body).to_bytes(4, "big") + body


def _replace(encoded: bytes, tag: int, value: bytes) -> bytes:
    fields = _fields(encoded)
    changed = False
    for index, field in enumerate(fields):
        if int.from_bytes(field[:2], "big") == tag:
            fields[index] = field[:2] + len(value).to_bytes(4, "big") + value
            changed = True
    if not changed:
        raise ValueError("missing fixture field")
    return _record(encoded, fields)


def negative_cases(seed: bytes, suite: Suite) -> dict[str, Any]:
    """Exactly 16 negative contracts; syntactic and full-verification negatives differ."""
    context = context_from_seed(seed, suite)
    message = message_bytes(seed, 32)
    digest = hash_bytes(message, context)
    raw, fields = digest.to_bytes(), _fields(digest.to_bytes())
    corrupted_magic = bytes((raw[0] ^ 1,)) + raw[1:]
    corrupted_version = raw[:8] + b"\x00\x02" + raw[10:]
    context_wrong_suite = _replace(context.to_bytes(), 1, b"\x03\x01")
    context_fields = _fields(context.to_bytes())
    context_unknown = _record(context.to_bytes(), [*context_fields, b"\x00\x18\x00\x00\x00\x00"])
    state_bad = _replace(digest.window.to_bytes(), 2, b"\x00\x01\x00\x00\x00\x01x")
    parameters = _replace(
        digest.window.parameters.to_bytes(),
        2,
        (digest.window.parameters.state_count + 1).to_bytes(8, "big"),
    )
    count_bad = _replace(digest.window.to_bytes(), 1, parameters)
    syntactic = [
        ("magic", corrupted_magic),
        ("version", corrupted_version),
        ("suite", _replace(raw, 3, context_wrong_suite)),
        ("unknown-field", _replace(raw, 3, context_unknown)),
        ("missing-field", _record(raw, fields[1:])),
        ("duplicate", _record(raw, [fields[0], *fields])),
        ("order", _record(raw, [fields[1], fields[0], *fields[2:]])),
        ("truncated", raw[:-1]),
        ("trailing", raw + b"x"),
        ("excessive-length", raw[:10] + b"\xff" * 4 + raw[14:]),
        ("state-width", _replace(raw, 5, state_bad)),
        ("window-count", _replace(raw, 5, count_bad)),
    ]
    results = []
    for name, encoded in syntactic:
        try:
            Digest.from_bytes(encoded)
            rejected = False
        except (ValueError, TypeError):
            rejected = True
        results.append(
            {
                "case": name,
                "contract": "structural-rejection",
                "satisfied": rejected,
                "input_sha256": hashlib.sha256(encoded).hexdigest(),
            }
        )
    states = digest.window.states
    changed_state = bytes((states[0][0] ^ 1,)) + states[0][1:]
    altered_state_digest = dataclasses.replace(
        digest, window=TrajectoryWindow(digest.window.parameters, (changed_state, *states[1:]))
    )
    anchor = digest.header.anchor
    components = anchor.components
    altered_anchor = dataclasses.replace(
        anchor, components=(bytes((components[0][0] ^ 1,)) + components[0][1:], *components[1:])
    )
    altered_header_digest = dataclasses.replace(
        digest, header=dataclasses.replace(digest.header, anchor=altered_anchor)
    )
    full = [
        (
            "expected-context",
            message,
            digest,
            dataclasses.replace(context, salt=context.salt + b"x"),
        ),
        ("message", message + b"x", digest, context),
        ("state-value", message, altered_state_digest, context),
        ("anchor-header", message, altered_header_digest, context),
    ]
    for name, data, evidence, expected_context in full:
        results.append(
            {
                "case": name,
                "contract": "full-verification-rejection",
                "satisfied": not verify(data, evidence, expected_context=expected_context),
            }
        )
    return {
        "status": "completed" if all(row["satisfied"] for row in results) else "error",
        "cases": results,
    }


def parser_fixture(seed: bytes, parser: str) -> bytes:
    from sigma import evaluate

    evaluation = evaluate(message_bytes(seed, 16), context_from_seed(seed, Suite.WIDE))
    values: dict[str, WireValue] = {
        "context": evaluation.context,
        "binding": evaluation.prepared.binding,
        "history": evaluation.histories[0],
        "layout-plan": evaluation.round_layouts[0],
        "window": evaluation.window,
        "digest": Digest(evaluation.context, evaluation.header, evaluation.window),
    }
    if parser not in values:
        raise ValueError("unknown parser")
    return values[parser].to_bytes()


def mutation_block(
    seed: bytes, parser: str, mutation_class: str, *, mutations: int = 256
) -> dict[str, Any]:
    """One of 48 cells, 256 trials; accepted value changes are canonicality checks."""
    if (
        parser not in PARSERS
        or mutation_class not in MUTATION_CLASSES
        or type(mutations) is not int
        or not 1 <= mutations <= 256
    ):
        raise ValueError("invalid parser mutation cell")
    raw = parser_fixture(seed, parser)
    stream = SeedStream(seed, "parser-mutation", parser.encode(), mutation_class.encode())
    fields = _fields(raw)
    trials = []
    for index in range(mutations):
        if mutation_class == "truncate":
            changed = raw[: stream.randbelow(len(raw))]
        elif mutation_class == "extend":
            changed = raw + stream.read(1 + stream.randbelow(8))
        elif mutation_class == "identifier":
            changed = bytes((raw[0] ^ (1 + stream.randbelow(255)),)) + raw[1:]
        elif mutation_class == "field-count":
            unknown = (0x8000 + index).to_bytes(2, "big") + (4).to_bytes(4, "big") + stream.read(4)
            changed = _record(raw, [*fields, unknown])
        elif mutation_class == "length":
            changed = raw[:10] + (len(raw) - 13 + index).to_bytes(4, "big") + raw[14:]
        elif mutation_class == "duplicate-or-order":
            changed = (
                _record(raw, [fields[0], *fields])
                if index % 2
                else _record(raw, [fields[1], fields[0], *fields[2:]])
            )
        elif mutation_class == "boundary":
            changed = raw[:16] + (0 if index % 2 else (1 << 32) - 1).to_bytes(4, "big") + raw[20:]
        else:
            offset = 20 + stream.randbelow(len(raw) - 20)
            changed = (
                raw[:offset]
                + bytes((raw[offset] ^ (1 + stream.randbelow(255)),))
                + raw[offset + 1 :]
            )
        try:
            value = PARSERS[parser](changed)
            accepted = True
            canonical = value.to_bytes() == changed
        except (ValueError, TypeError):
            accepted, canonical = False, True
        expected_rejection = mutation_class != "value"
        trials.append(
            {
                "index": index,
                "sha256": hashlib.sha256(changed).hexdigest(),
                "accepted": accepted,
                "satisfied": canonical and (not accepted if expected_rejection else True),
            }
        )
    return {
        "status": "completed" if all(row["satisfied"] for row in trials) else "error",
        "parser": parser,
        "mutation_class": mutation_class,
        "seed": seed.hex(),
        "trials": trials,
    }
