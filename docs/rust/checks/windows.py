"""Finite engineering fixtures for the 93 legal window shapes per suite."""
from pathlib import Path
import hashlib
import sys
import csv

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))


def main():
    from sigma import Suite, Context, evaluate, hash_bytes, verify
    from sigma.binding import prepare_input, derive_trajectory_parameters
    from sigma.sources import BytesSource
    from sigma.outputs.digest import digest_from_evaluation
    from reference.sigma_reference import evaluate_suite

    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(["suite_id", "t", "k", "input_index", "wire_sha256"])
    for suite in Suite:
        salt, challenge, app = b"\0port", b"\xff", b"engineering/window"
        ctx = Context.for_suite(suite, salt=salt, challenge=challenge, application_context=app)
        cases = {}
        for index in range(4096):
            message = b"window-test/" + index.to_bytes(4, "big")
            p = derive_trajectory_parameters(ctx, prepare_input(ctx, BytesSource(message)).binding)
            cases.setdefault((p.target_round, p.state_count), (index, message))
            if len(cases) == 93:
                break
        for t in range(2, 33):
            for k in range(2, 5):
                index, message = cases[t, k]
                ref = evaluate_suite(message, suite_id=int(suite), salt=salt,
                                     challenge=challenge, application_context=app)
                digest = hash_bytes(message, ctx)
                trace = evaluate(message, ctx)
                if not (digest.to_bytes() == ref["digest"] == digest_from_evaluation(trace).to_bytes()
                        and digest.window.states == trace.states[t:t+k]
                        and (ref["target_round"], ref["state_count"]) == (t, k)
                        and len(trace.states) == len(trace.histories) == t+k
                        and len(trace.round_layouts) == t+k-1
                        and verify(message, digest, expected_context=ctx)):
                    raise RuntimeError((suite.name, t, k, index))
                writer.writerow([f"0x{int(suite):04x}", t, k, index,
                                 hashlib.sha256(ref["digest"]).hexdigest()])


if __name__ == "__main__":
    main()
