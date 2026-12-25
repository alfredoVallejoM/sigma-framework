# Native evaluation-owned workers (RUST-3.3/3.4)

Status: implementation in progress; no acceptance or build result claimed here.

`ThreadDeepBranchBackend::new(workers)` and
`ProcessDeepBranchBackend::new(workers, absolute_worker_path)` select 1–64 workers;
zero selects the available parallelism capped at 64. Registered Deep evaluations
have four tasks per round, so a lazy pool starts at most four workers. Wide rejects
every explicit backend. Serial remains the default and allocates no pool.

An internal `BackendEvaluation` owns its session. Its pool starts at the first
task batch, remains private to that evaluation and is explicitly closed before a
successful result is published. Direct native backend execution creates and closes
one session for that call. Early returns drop the session; process cleanup kills
and waits for children before joining blocked pipe readers. Cancellation is
monotonic, polled while waiting and checked between native hashing chunks.

Each worker has a bounded one-task channel. A controller drains its response
independently while other controllers send, avoiding a shared full-duplex pipe
deadlock. Responses are collected by task position rather than arrival order.
Results must cover exactly the canonical task set and have 64-byte values.
External backend callbacks still undergo value recomputation and constant-time
comparison. Names cannot grant native trust. Direct parallel `execute` preserves
the input order, accepts arbitrary/duplicate task positions and an empty batch,
and returns observations on each result without merging them into the caller's
scopes, as Python does. `execute_deep_tasks` and trajectory evaluations require
canonical positions and perform the ordered observation merge. The explicit
capture quota is checked over the entire direct batch; returned records belong
to the result, outside the capture scope's retained-record collection.

The private binary IPC identifies the protocol, package, frozen Python reference
and common source/lock build identity. Every request/response binds request ID,
round, position, algorithm and domain. Logical lengths use u64; data packets are
limited to 1 MiB plus framing. Large generic frames stream through the worker's
`HashAccumulator`; the worker retains the input only when capture was explicitly
requested. Capture responses also use bounded packets, and advertised captured
lengths must fit the coordinator's reservation before allocation. Truncation,
trailing bytes, unexpected offsets, identity mismatches and EOF report errors.

The executable path is explicit, absolute and canonicalized. No PATH search,
Python worker or serial fallback exists. A worker starts with a cleared environment
and does not inherit observation scopes. Packaging must supply the trusted native
worker built with the consumer. A handshake detects mismatched builds; it is not
authentication of an arbitrary executable supplied by an untrusted caller.

Counters and captured inputs remain independent, nested opt-in scopes. The
coordinator reserves the sum of all requested captured input bytes before any
parallel dispatch. Workers receive only flags and their task's exact budget, run
local scopes, and return owned observations. Validation precedes deterministic
merging in position order. Failed batches release the reservation. Compatibility
counters retain the Python observation model; physical counters describe actual
provider calls. Neither changes returned trajectory bytes.

An optional typed phase callback reports Enter/Exit events for the phases required
by the existing software performance consumer. It contains no timer or retained
event history. With no observer, guards contain no callback and produce no events.
Observed phase events are software diagnostics, not CPU attribution or a security
cost model. Direct-module guards are coordinated separately with their owners.

Tests are being prepared in `sigma-core/tests/parallel_threads.rs`,
`sigma-core/tests/observations_parallel.rs` and
`sigma-cli/tests/parallel_process.rs`. The CLI integration tests obtain the actual
worker through Cargo's binary fixture variable, with no environment-dependent
skips. All builds and test executions must use the shared 2 GB launcher.
