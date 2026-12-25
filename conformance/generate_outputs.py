"""Capture the original 48 negative inputs without rewriting their recipes."""

import hashlib
import json
from pathlib import Path
import sys
from unittest.mock import patch

import sigma
from sigma import Suite
from sigma.outputs.digest import Digest, ExplicitAuditEvidence
from sigma.rounds.evaluate import evaluate
from sigma.sources import BytesSource


def frame(data):
    return len(data).to_bytes(4, "big") + data


def require(condition, label):
    if not condition:
        raise ValueError(label)


def main():
    root = Path(__file__).resolve().parents[1]
    require(Path(sigma.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()),
            "Use the isolated installed Python reference with -I")
    manifest_path = root / "conformance/fixtures/manifest.json"
    sources = json.loads(manifest_path.read_text())["source_sha256"]
    for path, digest in sources.items():
        require(hashlib.sha256((root / path).read_bytes()).hexdigest() == digest, f"Frozen source: {path}")
    sys.path.insert(0, str(root))
    from experiments import conformity

    folder = root / "conformance/negative-fixtures"
    folder.mkdir()
    output = bytearray(b"SIGOUT2\0" + len(Suite).to_bytes(2, "big"))
    case_ids = []
    parser = Digest.from_bytes.__func__
    verifier = conformity.verify
    for suite in Suite:
        parsed, full = [], []

        def capture_parse(cls, data):
            try:
                result = parser(cls, data)
            except (ValueError, TypeError):
                parsed.append((data, True))
                raise
            parsed.append((data, False))
            return result

        def capture_verify(message, evidence, *, expected_context):
            result = verifier(message, evidence, expected_context=expected_context)
            full.append((message, evidence, expected_context, result))
            return result

        seed = hashlib.sha256(("sigma-port/check-1/" + suite.name).encode()).digest()
        with patch.object(Digest, "from_bytes", classmethod(capture_parse)), patch.object(conformity, "verify", capture_verify):
            report = conformity.negative_cases(seed, suite)
        require(report["status"] == "completed" and len(parsed) == 12 and len(full) == 4,
                "Exact original negative case set")
        message, digest, _, _ = full[0]
        context = digest.context
        evaluated = evaluate(context, BytesSource(message), retain_trace=False)
        binding = evaluated.prepared.binding
        explicit = ExplicitAuditEvidence(digest, binding)
        output.extend(int(suite).to_bytes(2, "big"))
        for data in (context.to_bytes(), message, digest.to_bytes(), binding.to_bytes(), explicit.to_bytes()):
            output.extend(frame(data))
        output.extend(len(parsed).to_bytes(2, "big"))
        for (data, rejected), row in zip(parsed, report["cases"][:12], strict=True):
            require(rejected and row["input_sha256"] == hashlib.sha256(data).hexdigest(), "Original parser verdict")
            case_id = f"negative/{int(suite):04x}/{row['case']}"
            case_ids.append(case_id)
            output.extend(frame(case_id.encode()))
            output.extend(frame(data))
        output.extend(len(full).to_bytes(2, "big"))
        for (data, evidence, expected_context, result), row in zip(full, report["cases"][12:], strict=True):
            require(not result and row["satisfied"], "Original full verification verdict")
            case_id = f"negative/{int(suite):04x}/{row['case']}"
            case_ids.append(case_id)
            for value in (case_id.encode(), data, evidence.to_bytes(), expected_context.to_bytes()):
                output.extend(frame(value))
    require(len(case_ids) == len(set(case_ids)) == 48, "Negative IDs")
    with (folder / "cases.bin").open("xb") as target:
        target.write(output)
    receipt = dict(schema="sigma-original-negative-inputs-v1", base_commit="db8d3848a1e0c43d69837d2d9385464c481193df",
                   generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   original_source_sha256=sources["experiments/conformity.py"],
                   parent_manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
                   cases=case_ids, structural_rejections=36, full_verification_rejections=12,
                   positive_explicit_envelopes=3, bytes=len(output),
                   sha256=hashlib.sha256(output).hexdigest(), candidate_executed=False,
                   installed_reference=True)
    (folder / "manifest.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps({key: value for key, value in receipt.items() if key != "cases"}, sort_keys=True))


if __name__ == "__main__":
    main()
