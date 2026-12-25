"""Engineering fixtures from the frozen Python, never from the Rust candidate."""

import hashlib
import json
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
OUTPUT = Path(__file__).resolve().parent
BASE = "db8d3848a1e0c43d69837d2d9385464c481193df"
sys.path.insert(0, str(ROOT))

from reference.sigma_reference import Context as IndependentContext
from sigma.spec.context import Context
from sigma.spec.encoding import decode_tlv, encode_tlv_field
from sigma.spec.ids import Suite


def main():
    paths = ["reference/sigma_reference.py", "sigma/spec/context.py", "sigma/spec/encoding.py",
             "sigma/spec/codec.py", "sigma/spec/ids.py", "sigma/suites/registry.py"]
    sources = {}
    for path in paths:
        expected = subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT)
        actual = (ROOT / path).read_bytes()
        if actual != expected:
            raise RuntimeError(f"reference source changed: {path}")
        sources[path] = hashlib.sha256(actual).hexdigest()

    fixtures = []
    cases = []
    for suite, profile, size in [(Suite.WIDE, 0x0301, 64), (Suite.DEEP, 0x0302, 64),
                                  (Suite.DEEP_VECTOR, 0x0303, 256)]:
        for length in (0, 1, 4095, 4096):
            components = [bytes((index * 37 + field * 11) & 255 for index in range(length))
                          for field in range(3)]
            independent = IndependentContext(*components, suite_id=int(suite),
                                               round_profile=profile, state_size=size).encode()
            actual = Context.for_suite(suite, salt=components[0], challenge=components[1],
                                       application_context=components[2]).to_bytes()
            if actual != independent:
                raise RuntimeError("independent and production Python disagree")
            name = f"context-{int(suite):04x}-{length}.bin"
            (OUTPUT / name).write_bytes(independent)
            fixtures.append({"path": name, "suite": int(suite), "component_length": length,
                             "sha256": hashlib.sha256(independent).hexdigest()})
            cases.append(independent)

        wire = Context.for_suite(suite, salt=b"\x00\xff", challenge=b"\x80", application_context=b"abc").to_bytes()
        cases.extend(wire[:end] for end in range(len(wire)))
        cases.extend([wire + b"\x00", wire + b"\x00\xff"])
        offset = 14
        while offset < len(wire):
            tag = int.from_bytes(wire[offset:offset + 2], "big")
            length = int.from_bytes(wire[offset + 2:offset + 6], "big")
            for value in (0, 0xffff):
                cases.append(wire[:offset] + value.to_bytes(2, "big") + wire[offset + 2:])
            for value in (0, length + 1, 0xffffffff):
                cases.append(wire[:offset + 2] + value.to_bytes(4, "big") + wire[offset + 6:])
            if length:
                cases.append(wire[:offset + 6] + bytes([wire[offset + 6] ^ 255]) + wire[offset + 7:])
            offset += 6 + length
        rng = random.Random(0x5349474d410000 + int(suite))
        for _ in range(256):
            value = bytearray(wire)
            position = rng.randrange(len(value))
            value[position] ^= rng.randrange(1, 256)
            cases.append(bytes(value))

    output = bytearray(len(cases).to_bytes(4, "big"))
    accepted = 0
    for value in cases:
        try:
            decoded = Context.from_bytes(value)
            if decoded.to_bytes() != value:
                raise RuntimeError("accepted Python encoding was not canonical")
        except ValueError:
            verdict = 0
        else:
            verdict = 1
            accepted += 1
        output.extend(len(value).to_bytes(4, "big"))
        output.extend(value)
        output.append(verdict)
    (OUTPUT / "context-parser-cases.bin").write_bytes(output)
    tag_zero = b"\x00\x00\x00\x00\x00\x00"
    assert decode_tlv(tag_zero, allowed_tags=frozenset({0})) == {0: b""}
    try:
        encode_tlv_field(0, b"")
    except ValueError:
        pass
    else:
        raise RuntimeError("expected historical tag-zero encoder rejection")
    metadata = {"schema": "sigma-rust-contract-fixtures-v1", "reference_commit": BASE,
                "class": "engineering", "sources_sha256": sources,
                "contexts": fixtures,
                "parser_cases": {"path": "context-parser-cases.bin", "count": len(cases),
                                 "accepted": accepted,
                                 "sha256": hashlib.sha256(output).hexdigest()},
                "known_generic_asymmetry": "decode_tlv accepts tag 0 only when explicitly allowed; encode_tlv_field rejects it"}
    (OUTPUT / "contracts-provenance.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"contexts": len(fixtures), "parser_cases": len(cases), "accepted": accepted}))


if __name__ == "__main__":
    main()
