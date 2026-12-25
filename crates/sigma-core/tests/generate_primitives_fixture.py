"""Regenerate functional vectors only from the unchanged, anchored Python tree."""

from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
BASE = "db8d3848a1e0c43d69837d2d9385464c481193df"
subprocess.run(["git", "diff", "--quiet", BASE, "--", "sigma"], cwd=ROOT, check=True)
sys.path.insert(0, str(ROOT))

from sigma.crypto.primitives import ShakeReader, hash_bytes
from sigma.spec.ids import AlgorithmId, DomainId
from sigma.spec.transcript import encode_transcript

rows = [f"# base={BASE}; generated only by Python; no Rust outputs"]
for algorithm in AlgorithmId:
    for domain in DomainId:
        payload = bytes(range(17))
        rows.append("\t".join(("hash", str(int(algorithm)), str(int(domain)), payload.hex(), hash_bytes(algorithm, domain, payload).hex())))
    for payload in (b"", b"R2-KAT", b"\x00\xff"):
        domain = DomainId.JOINT_SIGNATURE
        rows.append("\t".join(("hash", str(int(algorithm)), str(int(domain)), payload.hex(), hash_bytes(algorithm, domain, payload).hex())))

for algorithm, boundary in zip(AlgorithmId, (128, 72, 128, 136), strict=True):
    for delta in (-1, 0, 1):
        domain = DomainId.JOINT_SIGNATURE
        payload = bytes(range(boundary + delta - 32))
        transcript = encode_transcript(domain, ((1, payload),))
        rows.append("\t".join(("boundary", str(int(algorithm)), str(int(domain)), payload.hex(), hash_bytes(algorithm, domain, transcript).hex())))

for length in (0, 64, 110, 10000, 1 << 20):
    domain = DomainId.PARAMETER_DERIVATION
    output = ShakeReader(domain, b"seed").read(length)
    rows.append("\t".join(("shake", str(length), str(int(domain)), b"seed".hex(), hashlib.sha256(output).hexdigest())))

domain = DomainId.LENGTH_SIGNATURE
rows.append("\t".join(("transcript", "0", str(int(domain)), "", encode_transcript(domain, ((1, b"A"), (2, b"BC"))).hex())))
target = Path(__file__).with_name("fixtures") / "primitives-base.tsv"
target.parent.mkdir(exist_ok=True)
target.write_text("\n".join(rows) + "\n", encoding="ascii")
print(f"{target}: {len(rows) - 1} cases; sha256={hashlib.sha256(target.read_bytes()).hexdigest()}")
