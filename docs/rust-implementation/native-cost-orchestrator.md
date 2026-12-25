# Autonomous native software-cost acquisition

`tools/rust_native_cost.py` supervises the engineering matrix from
`docs/rust/PERFORMANCE.md`. It does not compile software, acquire scientific
study data, or infer cryptographic security. `init` freezes provenance and
`check` verifies custody; neither runs a measurement client. Only the explicit
`run` command acquires measurements. No acquisition was performed while
developing its fake-client tests.

## Frozen inputs and clients

The reviewed source checkout must have a clean, committed HEAD. Prepare and
functionally accept the installed original CPython 3.13 package, native CPython
3.13 package, direct Rust client B and C ABI client C first. A and D must use
the same CPython version. Their commands use absolute interpreter/script paths
and isolated mode. B and C are absolute executable paths; each must have its
matching `sigma-worker` beside it, and C must have its installed `libsigma.so`
beside it. There is no PATH search, compilation or engine fallback.

Example configuration (replace every `/absolute/...` placeholder):

```json
{
  "profile": "release",
  "original_python": "/absolute/py313-base/bin/python",
  "native_python": "/absolute/py313-native/bin/python",
  "commands": {
    "A": ["/absolute/py313-base/bin/python", "-I", "-B", "/absolute/checkout/benchmarks/native/python_client.py"],
    "B": ["/absolute/preserved-native/native-cost-rust"],
    "C": ["/absolute/preserved-native/native-cost-c"],
    "D": ["/absolute/py313-native/bin/python", "-I", "-B", "/absolute/checkout/benchmarks/native/python_client.py"]
  },
  "artifacts": [
    "/absolute/preserved-native/manifest.json",
    "/absolute/preserved-native/build-receipt.json",
    "/absolute/preserved-wheel/sigma_framework-3.0.0a1-cp310-abi3-linux_x86_64.whl"
  ],
  "sampler_interval_ms": 20
}
```

The Python client identifies A or D from its installed engine, so no client
label argument is added. Explicit `artifacts` supplement the automatically
frozen interpreter, script, package, library, worker and protocol files.
Include the accepted build/packaging receipts and wheel to retain their compiler,
provider, source and build provenance. The native package inventory includes
its `_lib/artifacts.json`. All 38 original module hashes are authenticated
against the frozen Python baseline; module bytes are checked again against the
artifact snapshot before initialization finishes. Installed inventories and
all recorded artifact hashes, resolved paths and modes are rechecked before
and after every acquisition. A source commit or working-tree change blocks
continuation.

Initialize a fresh run directory outside the source checkout:

```sh
/absolute/python3 tools/rust_native_cost.py init --config /absolute/config.json --run /absolute/new-run
```

Retain the printed `manifest_sha256` outside the run directory and pass that
exact hash to subsequent commands. The manifest contains the entire matrix,
client order, artifact identities, host/filesystem/cgroup/affinity information
and the fixed sampling interval. Initialization produces no pilot data.

## Acquisition and continuation

```sh
/absolute/python3 tools/rust_native_cost.py run --run /absolute/new-run --manifest-sha256 APPROVED_SHA256 --phase all
```

The process can be started by a service or detached shell after review; it has
no dependency on an active coding agent. No CPU/wall-clock cap or subprocess
timeout is installed by the supervisor. Existing host resource limits remain
recorded in the manifest. Compilation belongs to the separate shared 2 GB
compiler launcher and never occurs here.

The phases are fixed:

1. **Pilot:** one measured response for each of 74 cells and four clients,
   296 responses. Clients perform two complete warmups outside their timer.
   The pilot uses its own input domain and `lot=1`.
2. **Freeze:** all 296 calibrations must exist before any confirmation client
   starts. Each lot is `ceil(100 ms / pilot elapsed)`, clamped to 1–8192;
   reader, incremental and snapshot-file cells remain at one. Both the pilot
   hash and all fixed lots are retained in `calibration.json`. Its prediction
   describes measured-loop time only and excludes preparation, startup,
   warmups and custody overhead.
3. **Confirmation:** the 1,030 fixed paired blocks run their four clients in
   matrix order, giving 4,120 ordinary responses. No observation scope is active.
4. **Observations:** the 240 P1 blocks run once per client with
   `observe_hash_bytes`, giving 960 separate responses. Lot is one; two warmups
   precede the observed scope, and primitive inputs are never captured.
   Compatible counts are compared with original A after each complete pair.
   Physical counters are actual B/D counters; unavailable A/C counters stay null.

`--phase pilot`, `confirmation` and `observe` also work explicitly; later phases
require their predecessors. Reusing the same command resumes only a verified
successful prefix. SIGINT/SIGTERM request a stop after the current four-client
pair, then leave a resumable state. A hard interruption between client launch
and durable response commit has an unknown outcome and permanently fails that
run rather than selectively repeating the measurement. If the journal commit
completed before a stale state file was cleared, recovery verifies the exact
record and continues without executing it again. A process lock prevents two
supervisors from operating on the same run.

Each client runs serially with an empty working directory and PATH, isolated
private TMPDIR and explicit argv. Input preparation, canonical reference
generation, hash checks, JSON transport validation and wire comparison occur
outside the client's timed region. The original isolated Python installation
generates the complete context, expected wire and derived sizes; no candidate
output becomes its own expected result. The deterministic one-MiB counter-block
recipe regenerates identical bytes for shared P1/P7/P8 cases and reader/file
cases. Only one working message, at most 256 MiB, is retained at a time; large
files are written incrementally instead of retaining the entire matrix.

## Evidence and limits

Raw `pilot.jsonl`, `confirmation.jsonl` and `observe.jsonl` contain complete
responses, identities, lots, context, input hashes, commands and status. Original
case metadata retains complete expected wires and contexts. Original/client
stdout and stderr are preserved separately and hashed. Every journal append
is flushed and fsynced and chains the previous record's SHA-256. Completed
phase receipts anchor journal and calibration hashes. Counter comparisons have
a separate journal. A nonzero exit, malformed response, wrong engine/backend,
missing capability, artifact/input mutation or wire divergence fails the run;
the first diagnostic preserves the response streams and first differing byte
offset where applicable. Failures are retained and cannot become cheap samples
or trigger automatic retries.

```sh
/absolute/python3 tools/rust_native_cost.py check --run /absolute/new-run --manifest-sha256 APPROVED_SHA256
```

Client self/child RSS fields are process-lifetime getrusage peaks, including
setup/warmups; child RSS is the maximum of one waited child, not an aggregate.
The external supervisor also samples Linux descendant `/proc/*/status` VmRSS
and private temporary-file logical sizes. These are labelled sampled lower
bounds on peaks, include setup/warmups, and count shared pages per process.
They are stored separately from timed client metrics and do not claim exact
aggregate peaks or allocated filesystem blocks. Unavailable samples and
unimplemented allocations/copies/source/spool counters stay null. The sampler
keeps maxima in constant memory, not an unbounded time series.

The orchestrator does not compute speed conclusions or statistical intervals.
It also does not close the separate vector/canonical-checkpoint diagnostics
listed elsewhere in PERFORMANCE. Functional acceptance, final artifact freeze,
independent review and the explicit acquisition launch remain root tasks.

## Tests

`python3 -B -m unittest tools.test_rust_native_cost -v` uses tiny fixed oracle
fixtures and standalone fake subprocess clients only. It exercises initialization
without acquisition, full phase sequencing, calibration, deterministic inputs,
pair-boundary stopping, recovery, immutable artifacts/evidence, malformed JSON
and metrics, first byte/stream diagnostics, counter disagreement and refusal to
repeat failed/unknown measurements. It neither imports a Sigma engine for
measurement nor compiles or acquires real performance data.
