"""Profile the original Python public path. No replacement timing or acquisition."""
import cProfile
import hashlib
import json
import platform
import pstats
import ssl
import sys
import tarfile
import tempfile
from pathlib import Path

EXPECTED = "79ba245808d9ba5740b7525ec90d991609ce97f6b2ef851ab7f5d96570594d67"


def read_case(size, seed):
    data = bytearray()
    while len(data) < size:
        counter = len(data) // (1 << 20)
        block = hashlib.shake_256(seed + counter.to_bytes(8, "big"))
        data.extend(block.digest(min(1 << 20, size - len(data))))
    return bytes(data)


def require(ok, label):
    if not ok:
        raise ValueError(label)


def run(archive, root, files=False):
    require(hashlib.sha256(archive.read_bytes()).hexdigest() == EXPECTED, "archive identity")
    with tarfile.open(archive, "r:gz") as bundle:
        prefix = "cost-run/ordinary/"
        manifest = json.load(bundle.extractfile(prefix + "manifest.json"))
        rows = [json.loads(line) for line in bundle.extractfile(prefix + "confirmation.jsonl")]
    modules = manifest["original"]["modules"]
    require(len(modules) == 38, "module inventory")
    for item in modules.values():
        path = root / "sigma" / item["file"]
        require(hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], str(path))
    sys.path.insert(0, str(root))
    import sigma
    require(Path(sigma.__file__).resolve().parent == root / "sigma", "imported package")
    result = []
    prefix = "file/" if files else "P1/"
    sizes = [256 << 20] if files else [128, 8192, 1 << 20, 64 << 20]
    for r in rows:
        if not (r["client"] == "A" and r["cell_id"].startswith(prefix) and
                r["case_id"].endswith("/00") and r["size"] in sizes):
            continue
        seed = (manifest["matrix"]["input_domain"] + "/" + r["case_id"]).encode()
        message = read_case(r["size"], seed)
        require(hashlib.sha256(message).hexdigest() == r["input_sha256"], "message mismatch")
        context = sigma.Context.from_bytes(bytes.fromhex(r["context_hex"]))
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / "message.bin"
            if files:
                path.write_bytes(message)
            def invoke():
                if files:
                    return sigma.hash_file(path, context, snapshot=True, use_mmap=False).to_bytes()
                return sigma.hash_bytes(message, context).to_bytes()
            expected = bytes.fromhex(r["measurement"]["wire_hex"])
            require(invoke() == expected, "warmup wire")
            profile = cProfile.Profile()
            require(profile.runcall(invoke) == expected, "profile wire")
        del message
        stats = pstats.Stats(profile)
        updates = {name: {"self_s": entry[2], "calls": entry[1]}
                   for (file, _, name), entry in stats.stats.items()
                   if file == "~" and "'update'" in name}
        source_calls = {f"{Path(file).name}@{line}": {"calls": z[1], "self_s": z[2]}
                        for (_,_,name), entry in stats.stats.items() if "'update'" in name
                        for (file,line,func), z in entry[4].items()
                        if func == "iter_chunks" and file.endswith("canonical.py")}
        result.append(dict(case=r["case_id"], source_update_callers=source_calls, input_sha256=r["input_sha256"],
                           wire_sha256=hashlib.sha256(expected).hexdigest(), wire_equal=True,
                           builtin_update_share=sum(x["self_s"] for x in updates.values()) / stats.total_tt,
                           updates=updates, profile_total_s=stats.total_tt))
    require(len({x["case"] for x in result}) == len(sizes)*3, "incomplete profile")
    return dict(purpose="exploratory Python A only, one warmup, one cProfile pass per input",
                archive=EXPECTED, python=sys.version, openssl=ssl.OPENSSL_VERSION, arch=platform.machine(),
                cpu=next((x.split(":",1)[1].strip() for x in Path("/proc/cpuinfo").read_text().splitlines()
                          if x.startswith("model name")), None), results=result)


if __name__ == "__main__":
    print(json.dumps(run(Path(sys.argv[1]), Path(sys.argv[2]).resolve(), "--files" in sys.argv[3:]), indent=2))
