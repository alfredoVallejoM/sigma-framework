"""Large deterministic functional fixtures. No timing and no paper results."""
from pathlib import Path
import tempfile
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
MIB = 1 << 20


def main():
    from sigma import Context, Suite, hash_file, hash_reader, hash_bytes, Hasher
    results = []
    with tempfile.TemporaryDirectory(prefix="sigma-port-io-") as folder:
        path = Path(folder) / "fixture"
        fingerprint = hashlib.sha256()
        for size in (64, 256):
            with path.open("ab") as out:
                for i in range(out.tell() // MIB, size):
                    data = hashlib.shake_256(b"sigma-port-io/" + bytes([i])).digest(MIB)
                    out.write(data)
                    fingerprint.update(data)
            if path.stat().st_size != size * MIB:
                raise RuntimeError("wrong fixture length")
            for suite in Suite:
                ctx = Context.for_suite(suite, salt=b"io", challenge=b"\0", application_context=b"port")
                if size == 64:
                    direct = hash_bytes(path.read_bytes(), ctx)
                    with Hasher(ctx) as h, path.open("rb") as reader:
                        while chunk := reader.read(4096):
                            h.update(chunk)
                        if h.offset != size * MIB or not h.rolled_to_disk:
                            raise RuntimeError("incremental coverage")
                        replay = h.finalize()
                    routes = ["bytes", "incremental-4096"]
                else:
                    direct = hash_file(path, ctx)
                    with path.open("rb") as reader:
                        replay = hash_reader(reader, ctx, max_spool_bytes=size * MIB)
                        if reader.closed or reader.tell() != size * MIB:
                            raise RuntimeError("reader contract")
                    routes = ["file-snapshot", "reader-spool"]
                if direct.to_bytes() != replay.to_bytes():
                    raise RuntimeError((size, suite.name))
                results.append(dict(suite=suite.name, routes=routes, size_mib=size,
                                    t=direct.header.parameters.target_round,
                                    k=direct.header.parameters.state_count,
                                    input_sha256=fingerprint.hexdigest(),
                                    wire_sha256=hashlib.sha256(direct.to_bytes()).hexdigest()))
    print(json.dumps(results, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
