"""Focused, repeatable checks for observable Python behaviour. Run on the pinned base."""
import io
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from sigma import Context, Hasher, Suite, evaluate, hash_bytes, hash_file, hash_reader, verify, verify_structure
from sigma.backends import SerialDeepBranchBackend
from sigma.binding import TrajectoryParameters
from sigma.outputs.digest import ExplicitAuditEvidence, verify_explicit_full
from sigma.rounds.control import CancellationToken, EvaluationCancelled
from sigma.sources import BytesSource, CanonicalSource, SourceLimitError


class Sentinel(CanonicalSource):
    @property
    def byte_length(self):
        raise AssertionError("unexpected source length request")

    def iter_chunks(self, chunk_size):
        raise AssertionError("unexpected read")


def expect(error, call):
    try:
        call()
    except error:
        return
    raise AssertionError(error.__name__)


def check(ok, label):
    if not ok:
        raise AssertionError(label)


def run(suite):
    ctx = Context.for_suite(suite, salt=bytes(4096), challenge=b"\0", application_context=b"a")
    expect(ValueError, lambda: Context.for_suite(suite, salt=bytes(4097)))
    wrong = Context.for_suite(suite)
    data = b"ab\0c"
    digest = hash_bytes(data, ctx)
    view = verify_structure(digest.to_bytes())
    check(view.structure_valid and not view.message_binding_verified, "inspect")
    check(not verify(Sentinel(), digest, expected_context=wrong), "context first")
    audit = ExplicitAuditEvidence(digest, evaluate(data, ctx).prepared.binding)
    check(ExplicitAuditEvidence.from_bytes(audit.to_bytes()) == audit, "audit wire")
    check(not verify_explicit_full(Sentinel(), audit, expected_context=wrong), "audit context")
    check(verify_explicit_full(BytesSource(data), audit, expected_context=ctx), "audit match")
    expect(ValueError, lambda: verify_structure(audit.to_bytes()))
    with tempfile.TemporaryDirectory() as tmp:
        for msg in (b"", data):
            path = Path(tmp) / "msg"
            path.write_bytes(msg)
            expected = hash_bytes(msg, ctx)
            for snap in (False, True):
                for mapped in (False, True):
                    check(hash_file(path, ctx, snapshot=snap, use_mmap=mapped) == expected, "file")
    check(hash_reader(io.BytesIO(data), ctx, max_memory_bytes=5, max_spool_bytes=4) == digest, "clamp")
    expect(ValueError, lambda: Hasher(ctx, max_memory_bytes=5, max_spool_bytes=4))
    check(hash_reader(io.BytesIO(), ctx, max_spool_bytes=0) == hash_bytes(b"", ctx), "empty")
    expect(SourceLimitError, lambda: hash_reader(io.BytesIO(b"x"), ctx, max_spool_bytes=0))
    token = CancellationToken()
    token.cancel()
    with Hasher(ctx, max_memory_bytes=2, max_spool_bytes=4) as h:
        h.update(data[:2])
        check(not h.rolled_to_disk, "threshold")
        expect(EvaluationCancelled, lambda: h.checkpoint(cancellation=token))
        cp = h.checkpoint()
        check(cp.provisional and cp.offset == 2 and cp.digest == hash_bytes(data[:2], ctx), "checkpoint")
        h.update(data[2:])
        expect(SourceLimitError, lambda: h.update(b"x"))
        check(h.rolled_to_disk and h.offset == 4 and h.finalize() == digest, "quota")
        expect(RuntimeError, h.finalize)
    h.close()
    with Hasher(ctx) as h:
        expect(EvaluationCancelled, lambda: h.finalize(cancellation=token))
        expect(RuntimeError, h.finalize)
    if suite == Suite.WIDE:
        expect(ValueError, lambda: hash_bytes(data, ctx, backend=SerialDeepBranchBackend()))
    else:
        check(hash_bytes(data, ctx, backend=SerialDeepBranchBackend()) == digest, "serial")
    return "matched"


if __name__ == "__main__":
    for t, k in ((0, 1), (1000000, 64)):
        params = TrajectoryParameters(t, k)
        check(TrajectoryParameters.from_bytes(params.to_bytes()) == params, "generic parameters")
    print(json.dumps({s.name: run(s) for s in Suite}, indent=2))
