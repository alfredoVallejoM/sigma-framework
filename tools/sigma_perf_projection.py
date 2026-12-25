"""Count Python boundary calls for P7, including access to the full result.

Run under an isolated installed interpreter. No timings and no monkeypatching.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import tarfile


def require(ok, label):
    if not ok:
        raise ValueError(label)


def trace(func):
    counts = Counter()

    def hook(frame, event, arg):
        if event != "call":
            return
        module = frame.f_globals.get("__name__")
        name = frame.f_code.co_name
        if module == "sigma._native" and name == "call":
            counts["call/"+str(frame.f_locals.get("name"))] += 1
        if module == "sigma._native" and name == "private_call":
            counts["opcode/"+str(frame.f_locals.get("op"))] += 1
        if module == "sigma._values" and name in ("project", "decode", "construct"):
            counts[name] += 1

    old = sys.getprofile()
    require(old is None, "profile already active")
    try:
        sys.setprofile(hook)
        result = func()
    finally:
        sys.setprofile(old)
    return result, dict(sorted(counts.items()))


def probe(archive, expected_library):
    import sigma
    from sigma import _native
    lib = Path(_native.LIBRARY_PATH).resolve()
    identity = hashlib.sha256(lib.read_bytes()).hexdigest()
    require(identity == expected_library, "wrong native library")
    require(hashlib.sha256(archive.read_bytes()).hexdigest() ==
            "79ba245808d9ba5740b7525ec90d991609ce97f6b2ef851ab7f5d96570594d67", "archive")
    runs = []
    with tarfile.open(archive, "r:gz") as f:
        for line in f.extractfile("cost-run/ordinary/confirmation.jsonl"):
            row = json.loads(line)
            if not (row["client"]=="A" and row["cell_id"].startswith("P1/") and
                    row["size"] in (8192, 1 << 20)):
                continue
            wire = bytes.fromhex(row["measurement"]["wire_hex"])
            require(hashlib.sha256(wire).hexdigest()==row["reference_wire_sha256"], "reference")
            def inspect():
                return sigma.verify_structure(wire)
            def consume():
                result = inspect()
                require(result.structure_valid is True and result.message_binding_verified is False,
                        "verdict")
                obj = result.evidence
                return obj.to_bytes(), obj.context.to_bytes(), obj.header.to_bytes(), obj.window.to_bytes()
            result, light = trace(inspect)
            require(result.structure_valid is True and result.message_binding_verified is False, "result")
            full, eager = trace(consume)
            require(full[0]==wire and full[1].hex()==row["context_hex"] and all(full), "projection")
            runs.append(dict(case=row["case_id"], structure=light, with_fields=eager))
    require(len({x["case"] for x in runs})==len(runs)==120, "cases")
    return dict(library=identity, python=sys.version, package=str(sigma.__file__), cases=runs,
                scope="Python helpers on calling thread, excludes direct native calls and frees")


if __name__ == "__main__":
    print(json.dumps(probe(Path(sys.argv[1]), sys.argv[2]), sort_keys=True))
