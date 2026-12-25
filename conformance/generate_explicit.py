"""Freeze explicit-envelope rejection cases using only the installed reference."""

import hashlib
import io
import json
from pathlib import Path
import sys

import sigma
from sigma.outputs.digest import ExplicitAuditEvidence, verify_explicit_full
from sigma.sources import BytesSource
from sigma.spec.context import Context


def field(source):
    length = int.from_bytes(source.read(4), "big")
    value = source.read(length)
    if len(value) != length:
        raise ValueError("Truncated source fixture")
    return value


def frame(data):
    return len(data).to_bytes(4, "big") + data


def main():
    root = Path(__file__).resolve().parents[1]
    if not Path(sigma.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
        raise RuntimeError("Use the installed isolated Python reference with -I")
    origin = root / "conformance/negative-fixtures"
    raw = (origin / "cases.bin").read_bytes()
    manifest = json.loads((origin / "manifest.json").read_text())
    if hashlib.sha256(raw).hexdigest() != manifest["sha256"]:
        raise ValueError("Original negative fixtures changed")
    sys.path.insert(0, str(root))
    from experiments.conformity import _fields, _record, _replace
    source = io.BytesIO(raw)
    if source.read(10) != b"SIGOUT2\0\0\x03":
        raise ValueError("Wrong original fixture format")
    fixtures = []
    for _ in range(3):
        suite = source.read(2)
        context, message, digest, binding, audit = (field(source) for _ in range(5))
        fixtures.append((suite, context, message, digest, binding, audit))
        for width in (2, 4):
            count = int.from_bytes(source.read(2), "big")
            for _ in range(count * width):
                field(source)
    if source.read():
        raise ValueError("Trailing original fixture bytes")
    output = bytearray(b"SIGEXP2\0\0\x03")
    ids = []
    for index, (suite, context, message, digest, binding, audit) in enumerate(fixtures):
        fields = _fields(audit)
        cases = [
            ("magic", bytes([audit[0] ^ 1]) + audit[1:]),
            ("version", audit[:8] + b"\0\2" + audit[10:]),
            ("evidence-id", _replace(audit, 1, b"\x03\x21")),
            ("profile", _replace(audit, 2, b"\x03\x01")),
            ("domain", _replace(audit, 3, b"SIGMA3DS\x03\x0c")),
            ("missing", _record(audit, fields[1:])),
            ("duplicate", _record(audit, [fields[0], *fields])),
            ("order", _record(audit, [fields[1], fields[0], *fields[2:]])),
            ("truncated", audit[:-1]), ("trailing", audit + b"x"),
            ("excessive-length", audit[:10] + b"\xff" * 4 + audit[14:]),
            ("nested-digest", _replace(audit, 4, bytes([digest[0] ^ 1]) + digest[1:])),
            ("binding-suite", _replace(audit, 5, fixtures[(index + 1) % 3][4])),
        ]
        # A valid binding with another anchor must not fit this public header.
        anchor = _fields(binding)[0][6:]
        components = _fields(anchor)[3][6:]
        changed = components[:6] + bytes([components[6] ^ 1]) + components[7:]
        changed_binding = _replace(binding, 1, _replace(anchor, 4, changed))
        cases.append(("binding-header", _replace(audit, 5, changed_binding)))
        output.extend(suite)
        for value in (context, message, audit):
            output.extend(frame(value))
        output.extend(len(cases).to_bytes(2, "big"))
        for name, value in cases:
            try:
                ExplicitAuditEvidence.from_bytes(value)
            except (ValueError, TypeError):
                pass
            else:
                raise ValueError(f"Reference accepted explicit negative: {name}")
            case_id = f"explicit/{int.from_bytes(suite, 'big'):04x}/{name}"
            ids.append(case_id)
            output.extend(frame(case_id.encode()) + frame(value))
        evidence = ExplicitAuditEvidence.from_bytes(audit)
        if verify_explicit_full(BytesSource(message + b"x"), evidence, expected_context=Context.from_bytes(context)):
            raise ValueError("Reference accepted wrong message")
    folder = root / "conformance/explicit-fixtures"
    folder.mkdir()
    (folder / "cases.bin").write_bytes(output)
    receipt = dict(schema="sigma-explicit-negative-inputs-v1", cases=ids,
                   bytes=len(output), sha256=hashlib.sha256(output).hexdigest(),
                   parent_sha256=manifest["sha256"], installed_reference=True,
                   candidate_executed=False, generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    (folder / "manifest.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print(json.dumps({key: value for key, value in receipt.items() if key != "cases"}, sort_keys=True))


if __name__ == "__main__":
    main()
