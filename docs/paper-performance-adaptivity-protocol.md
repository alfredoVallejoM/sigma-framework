# Paper P/A implementation contract

This document fixes implementation details before pilot or confirmatory data.
It supplements `SIGMA-PAPER-PLAN.md` and `experiments/plan.json`; neither counts,
thresholds nor time budgets are relaxed here. Development fixtures are not
scientific observations. The runner owns receipts, seeds, randomized job order,
exclusive timing windows, persistent calibration and all accumulated budgets.

## Shared inputs and continuations

Every Sigma context uses `paper_context(suite, SeedStream(block_seed,
"context").read(32))`: a full-width 32-byte salt, empty challenge and the common
`Sigma paper study` application context. Performance algorithms share
`message_bytes(block_seed, size)` or its chunk-invariant file equivalent.
A1 candidate `i` uses `message_bytes(SeedStream(block_seed,
"adaptivity-message", index_bytes(i)).read(32), 128)`.

`experiments.construction.prepare` invokes canonical preparation and parameter
derivation once. `continue_prepared` reuses that binding and the existing init
and transition implementation. The canonical mode agrees byte for byte with
public hashing. It retains only the output window unless a development or
research observer explicitly requests a trace. Source identity and cooperative
cancellation checks remain enabled.

The P4 controls share C, P, S0, round indices and suite primitives. Forced t/k
are research parameters within the official bounds. Even forcing the naturally
derived values never creates an official Digest:

| Treatment | Round fields and layout | History update |
| --- | --- | --- |
| HistoryAdaptive | canonical five-field binding and history layout | canonical history_step |
| HistoryFixed | canonical five-field binding; H0 digest held fixed, with typed current round index; layout derived from that fixed value | none |
| BindingFixed | original four-field A/cardinality/length/joint binding and its layout, without H | none |

BindingFixed extracts the valid four-field scalar/vector/branch/fold framing
from the preserved R12 source, reusing current typed codecs, layout and branch
execution. Its fields and domains differ from the history treatments; this
contrast is not an isolated measurement of the history hash. The common init
and initial history seed are retained. Forced controls return raw windows and
metadata, with `wire=None` and `canonical=False`.

## A records

`a1_block(seed, suite, messages=40)` records each preparation's binding, input
identity, t, k, r, wall and process CPU ns. All 93 joint cells are retained,
including zeroes, with low-r and high-r counts. Message generation is outside
its timing interval. No trajectory is evaluated.

The runner must persist and validate the A1 receipt before `a2_block(record)`.
A2 parses retained bindings and rechecks context, message identity and derived
parameters. This validation is outside the continuation observations; its CPU
is still part of the global budget. It does not recompute the persistent
binding. Selection is the first r<=6 candidate, independent of timings. The
screening cost includes every preparation in the examined prefix. No cheap
candidate produces a censored record with its cost and unscreened baseline.
When candidate zero is selected, one continuation serves both roles. Otherwise
the two continuations run in seeded random order. Costs and successful ratios
are returned separately, retaining the coverage denominator. CPU and wall are
separate quantities. Production must persist A1 and A2 separately; the combined
helper is only a development convenience.

A3 has no suite factor: placement uses a Wide context at round index 2, with
base lengths 1/3/64/256 bytes. This is a placement intervention, not a claim that
the base is a canonical reachable state. The persistent binding is derived
from the shared base. The fixed history value is H0's digest at typed index 2;
variable values use `SeedStream(seed, "layout-history", index_bytes(i)).read(64)`.
Fixed holds values and positions constant; ValuesOnly shares variable history
values with Adaptive while holding the fixed plan; Adaptive derives its plan
from those same values. Every plan is ordered by the five typed field IDs.

A3 retains context/base/P and typed arrays:

| Array | dtype | shape |
| --- | --- | --- |
| histories | uint8 | N x 64 |
| fixed_slots | little-endian uint16 | 5 |
| adaptive_slots | little-endian uint16 | N x 5 |
| Fixed/ValuesOnly/Adaptive_frame_sha256 | uint8 | N x 32 |

Each array is a `{dtype, shape, data: bytes}` object, with explicit byte order.
Hashes index frames; apparent frame coincidences must be checked against
reconstructed exact bytes before reporting frame identity. Base, P, histories,
field order and slots permit reconstruction. Layout coincidence is not frame
coincidence and neither establishes a security collision.

## P records and measurement

The flat job contains `battery` (P1..P8), construction `suite`, `bytes` and the
applicable backend, operation, control, t/k/mode or chunk_bytes. The runner
validates the preregistered matrix. Calibration keys contain only these cell
factors, excluding block IDs and seeds. `run_block` deep-copies a calibration
with `frozen=True` and a matching `cells[key]`; it never mutates calibration.
Pilot single-operation observations must be retained by the runner. The fixed
lot rule is ceil(100ms / observed single-operation ns), clipped to 1..8192;
file/streaming cells use one operation. Two warmups precede observations.
IteratedHash-Time freezes ceil(pilot Sigma ns / pilot one-iteration control ns)
iterations before confirmation. Actual resulting ratios are retained rather
than adjusted. All job time/CPU caps are supplied explicitly by the runner;
there are no extra fixed scientific deadlines in this module.

P1 timing and P1 instrumentation are separate worker runs. An ordinary timing
never activates primitive counters or a Python profile observer. The 240
instrumentation passes record actual calls/input/output bytes by algorithm and
domain, plus a phase classification. The instrumented exclusive phase wall
intervals include observer overhead and do not replace ordinary timings. The
exclusive intervals partition the observed scope, avoiding nested double
counting. The counter scope is the instrumented Sigma primitives; SHA256 source
identity and bookkeeping are outside those counters but inside measured
execution cost. No large input transcript is retained.

A normal P1 record contains `input_sha256`, `context_hex`, `wire_hex`, t, k,
`raw_window_bytes`, output identity/length and timing/resource fields. The
matching instrumentation record has the same input/context/wire identity and
`primitive_counts` rows `{algorithm, domain, phase, calls, input_bytes,
output_bytes}`. The runner validates and merges these receipts for controls;
no consumer reacquires the P1 trajectory.

| Section | Implementation-specific contract |
| --- | --- |
| P2 | SHAKE256 receives explicitly framed context and the same message; output length equals P1's raw state window, not envelope length. |
| P3 | AnchorOnly uses canonical prepare_anchor; PersistentOnly uses prepare_input. IteratedHash-Calls matches the sum of actual P1 instrumented calls; IteratedHash-Time uses the frozen pilot rule. Both retain actual control call/input/output bytes. Their iterated SHA512 frame explicitly contains C, index, input and previous state. Matching calls does not match bytes. |
| P4 | The forced continuation and controls above return no official digest. Preparation/parameter extraction and init remain common. |
| P5 | File input is read once into SpoolingStreamSource with RAM ceiling 1MiB and a bounded spool, then uses the canonical window evaluator. It shares the source/evaluator path used by hash_reader. The SHA512 control reads the file directly. Files are hot after the two warmups; no cold-cache claim. |
| P6 | Hasher receives 4KiB or 1MiB chunks with RAM ceiling 1MiB and a bounded spool. Actual input reader bytes, spool highwater and rollover are retained. |
| P7 | Requires the P1 wire for the same input/context. Structure means canonical syntax only; full verification passes the explicit expected context. |
| P8 | Requires matching P1 wire and checks identical output. Each canonical hash owns one lazy thread/process executor reused across its transitions and closed before return; serial uses no executor. Compute speedup/efficiency against the P8 serial observation in the same block, not the optional descriptive ratio to P1. Only declared unsupported CPU capacity yields N/A. |

Every ordinary result retains lot wall ns, ns/op, self/child CPU ns, MiB/s and
output bytes. P1/5/6/8 Sigma results also retain their wire, t/k and raw window
size. Verification returns a boolean guarantee rather than a fabricated hash.

Each block runs in a fresh spawn worker. The canonical runner explicitly sets
`managed_process_group=True`: the worker and its backends stay in the outer
BudgetLedger process group so live CPU observations and global termination
include them. Local cleanup signals the individual worker in this mode, never
the shared group. Standalone use creates a private group and can terminate that
group. `worker_pid`, `worker_pgid` and the selected mode are retained for audit.
The supervisor samples recursive
worker/descendant RSS and scratch usage; these are sampled maxima, explicitly
not exact peaks. Worker ru_maxrss is separately retained, with platform units
converted to bytes and input preparation included. File/streaming records
retain actual input-reader bytes and actual logical spool highwater/rollover.
Linux process I/O counter deltas are separately labelled as process-wide,
including counter-read overhead; they are not source-only bytes. Unsupported
OS counters remain unavailable rather than becoming zero observations.

CPU accounting includes the supervisor, worker and reaped descendants, plus
warmups/setup/serialization. Wall and CPU caps trigger cooperative local cleanup;
standalone mode or the outer supervisor can terminate the owning process group and
retain a terminal timeout/error record without implicit retry. Scratch is
private and removed after process termination; scientific receipts are owned
and persisted by the parent runner. A result finishing beyond a resource cap
is labelled timeout while retaining its observed metrics.

The process backend uses spawn. Programs selecting it must protect their entry
point, for example:

```python
from sigma import Context, Suite, hash_bytes
from sigma.backends.branches import ProcessDeepBranchBackend

if __name__ == "__main__":
    context = Context.for_suite(Suite.DEEP)
    digest = hash_bytes(b"example", context, backend=ProcessDeepBranchBackend(2))
```

Worker functions must be importable; interactive environments must provide a
suitable importable entry point. Each hash operation owns its executor lifetime.
Timed lot iterations include startup and shutdown; warmup CPU is budgeted
separately from lot timing. Pools are not shared between hashes. The retained blocked pilot used the earlier
source with an executor per transition; its records remain unchanged and do not
measure this optimization.

## Source provenance and checks

The four-field research framing and resource/isolation design were read from
commit `ca21474ec911922d5297ab68aade67c67fde85cd`, specifically
`sigma/rounds/framing_v3.py`, `sigma/rounds/deep_v3.py`,
`sigma/rounds/wide_once_v3.py`, `experiments/final_suite.py` and
`experiments/exp10_memory.py`. No active runtime import uses these retired
modules. Current mathematics, codecs, layout and primitive operations come
from the canonical core, rather than a second historical implementation.

Directed tests in `test_paper_construction.py`, `test_paper_adaptivity.py` and
`test_paper_performance.py` cover public parity, research-only output,
no-update controls, source/cancellation checks, censored/first selection,
preparation reuse, typed-array reconstruction, calibration, paired controls,
actual file/spool counters, backend output parity and bounded process terminal
records. Their small synthetic inputs are engineering fixtures, not a pilot,
projection or confirmatory acquisition.
