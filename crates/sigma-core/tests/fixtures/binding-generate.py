"""Functional binding fixtures: both frozen Python implementations must agree."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
BASE = "db8d3848a1e0c43d69837d2d9385464c481193df"
sys.path.insert(0, str(ROOT))

from reference import sigma_reference as independent
from sigma.binding import prepare_input, derive_trajectory_parameters, PublicTrajectoryHeader, TrajectoryWindow
from sigma.sources import BytesSource
from sigma.spec.context import Context
from sigma.spec.ids import Suite


def main():
    paths = ["sigma/binding/types.py", "sigma/binding/prepare.py", "sigma/binding/parameters.py", "reference/sigma_reference.py"]
    sources = {}
    for path in paths:
        value = (ROOT / path).read_bytes()
        if value != subprocess.check_output(["git", "show", f"{BASE}:{path}"], cwd=ROOT):
            raise RuntimeError(f"reference changed: {path}")
        sources[path] = hashlib.sha256(value).hexdigest()
    rows = []
    output = bytearray()
    for suite, profile, width in [(Suite.WIDE,0x0301,64),(Suite.DEEP,0x0302,64),(Suite.DEEP_VECTOR,0x0303,256)]:
        context = Context.for_suite(suite, salt=b"\x00\xff", challenge=b"\x80\x01", application_context=b"rust-binding/contracts")
        context_bytes = independent.Context(b"\x00\xff",b"\x80\x01",b"rust-binding/contracts",suite_id=int(suite),round_profile=profile,state_size=width).encode()
        assert context_bytes == context.to_bytes()
        for size in (0,1,63,64,257,4097,(1<<20)-1,1<<20,(1<<20)+1):
            message = bytes((index*37+11)&255 for index in range(size))
            prepared = prepare_input(context, BytesSource(message))
            binding = prepared.binding
            cardinality = independent._cardinality(size)
            anchor,_ = independent._anchor(context_bytes,cardinality,message,suite_id=int(suite))
            length = independent._length_signature(context_bytes,cardinality)
            joint,_ = independent._joint(context_bytes,cardinality,message,anchor,length)
            persistent = independent._binding(anchor,cardinality,length,joint)
            target,count,parameters = independent._parameters(context_bytes,persistent)
            actual_parameters = derive_trajectory_parameters(context,binding)
            assert parameters == actual_parameters.to_bytes()
            states = tuple(bytes((position*13+index)&255 for index in range(width)) for position in range(count))
            header = PublicTrajectoryHeader(binding.cardinality,binding.anchor,binding.length_signature,actual_parameters)
            window = TrajectoryWindow(actual_parameters,states)
            expected = [anchor,cardinality,length,joint,persistent,parameters,
                        independent._record(b"SIGMA3PH",((1,cardinality),(2,anchor),(3,length),(4,parameters))),
                        independent._record(b"SIGMA3TW",((1,parameters),(2,independent._bytes_sequence(states))))]
            actual = [binding.anchor.to_bytes(),binding.cardinality.to_bytes(),binding.length_signature.to_bytes(),
                      binding.joint_signature.to_bytes(),binding.to_bytes(),actual_parameters.to_bytes(),header.to_bytes(),window.to_bytes()]
            assert actual == expected
            identity = hashlib.sha256(message).digest()
            assert prepared.source_sha256 == identity
            output.extend(int(suite).to_bytes(2,"big")); output.extend(size.to_bytes(4,"big"))
            for value in [context_bytes,*expected]:
                output.extend(len(value).to_bytes(4,"big")); output.extend(value)
            output.extend(identity)
            rows.append({"suite":int(suite),"message_size":size,"target_round":target,"state_count":count})
    payload = len(rows).to_bytes(4,"big") + output
    (OUT/"binding-base.bin").write_bytes(payload)
    metadata = {"schema":"sigma-rust-binding-fixtures-v1","class":"engineering","reference_commit":BASE,
                "sources_sha256":sources,"input_recipe":"message[i]=(i*37+11)&255; context fixed in generator",
                "cases":rows,"payload_sha256":hashlib.sha256(payload).hexdigest(),
                "comparison":"full bytes from independent reference and original Python before Rust exists"}
    (OUT/"binding-provenance.json").write_text(json.dumps(metadata,indent=2,sort_keys=True)+"\n")
    print(json.dumps({"cases":len(rows),"bytes":len(payload),"sha256":metadata["payload_sha256"]}))


if __name__ == "__main__": main()
