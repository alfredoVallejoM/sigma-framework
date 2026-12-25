# Separate Python consumer and lifecycle diagnostics

`tools/rust_native_cost_diagnostics.py` and
`benchmarks/native/python_diagnostics.py` implement the supplemental obligations
in PERFORMANCE. They never add rows to the 4,120 ordinary measurements or the
960 counter observations, and do not enter their bootstrap or ratios. The
ordinary supervisor and production sources are unchanged. A separate
historical P7 comparison retains a prebuilt Digest outside its timer.

## Preparation

After functional acceptance and a clean source/artifact freeze, pass the
ordinary run's externally retained manifest hash:

```sh
/absolute/python3 tools/rust_native_cost_diagnostics.py prepare \
  --parent-run /absolute/cost-run --parent-manifest-sha256 PARENT_SHA256 \
  --output /absolute/fresh-diagnostics --perf /absolute/perf
```

`--perf` is optional and identifies a specific existing executable. It never
installs a profiler or changes permissions, sysctls, CPU affinity or global
settings. Its bytes and the observed `perf_event_paranoid` value are frozen.
Omitting it explicitly leaves native profiling unavailable.

Preparation authenticates the existing fixture manifest, source hashes and
every selected input/expectation with the conformance helpers. It takes the
102 `engineering-independent-reference` cases with `route=bytes` as vector
roots and associates their complete 814-route inventory. It reuses
`materialize_input` and `verified_file`, retains full expected wires, and
checks that every route has the same original context, message and wire as
its byte vector. It imports no study module and executes no study controller.

The public consumer path is implemented directly with the installed package:
inspection-capable `evaluate` plus `digest_from_evaluation` for bytes,
snapshot `hash_file`, reader sizes 4,096/65,536, incremental chunks
1/4,096/1,048,576, and the original 2/4-thread/process routes. The common
public operation adapter is reused from `benchmarks/native/python_client.py`.
The separate trusted harness checks complete wire bytes after each timed
client process. Existing intermediate-frame conformance remains covered by
the functional port evidence; this diagnostic does not rerun or time the
study's Python `_reference_checks` implementation.

Preparation also writes deterministic 64 MiB inputs for each of the three
suites, using original frozen contexts without forcing trajectory parameters.
The original isolated Python installation hashes prefixes independently via
the public reader API to retain expected wires at 16/32/48/64 MiB. No candidate
checkpoint output supplies its own reference. Prefix reference generation,
input materialization and expected-value custody occur before diagnostic
timing. The resulting diagnostic manifest records sizes, four checkpoint
offsets, expected wires, requests, source/fixture/input hashes and its parent
manifest anchor. Retain its printed SHA-256 separately.

## Acquisition

```sh
/absolute/python3 tools/rust_native_cost_diagnostics.py run \
  --directory /absolute/fresh-diagnostics --manifest-sha256 DIAGNOSTIC_SHA256
```

Do not invoke this command until its acquisition is authorized. It is an
independent standalone process; it does not require the coding agent.
Preparation and acquisition acquire the main run's exclusive nonblocking
`.lock` first, then the supplement's own exclusive nonblocking `.lock`, and
hold both for their entire operation. If the main pilot/matrix owns its lock,
the supplement rejects before preparing inputs or running a provider. The
same ordering prevents a lock inversion between the two runs. A directory
with previous results or a failure cannot be selectively rerun.

Each client A/D runs a complete consumer pass over the fixed 102 vectors and
814 routes. Per-route elapsed time includes the public API operation and wire
serialization. A separately labelled consumer total also includes per-vector
loading/context construction, application dispatch and JSON output. There is
one complete pass, without calibration, sampling claims or main-matrix
status. Both the consumer and continuing-checkpoint total must report an
actual positive integer `elapsed_ns`; omitted, boolean or nonpositive totals
fail validation. No counter, trace profiler or message capture is enabled by the
harness; the bytes route uses the public inspection-capable evaluation API
because that is the original consumer's route.

The historical P7 diagnostic uses exactly six predeclared cases: three suites
times 8 KiB/1 MiB, repetition zero of the parent plan's `verify_from_wire`
cells. While holding the parent lock, preparation reuses `parent.prepare_case`
to obtain the same deterministic original contexts, messages and complete
expected wires as the main P7 comparison. Context/message/evidence are copied
and checked into the supplement before clearing parent scratch inputs. Their
hashes, case/block identities and expectations are frozen before acquisition.
The isolated client parses Context and Digest and serializes the parsed wire
outside the clock, then times only
`verify(message, digest, expected_context=context)`. Each A/D case executes
once descriptively, without calibration, warmups or interval claims. The
trusted harness requires a positive integer elapsed time, boolean true verdict
and complete canonical wire equality after timing. This is separate from the
main P7 route that parses wire within each measured operation; these twelve
supplemental responses never enter the 4,120 ordinary measurements or primary
ratios.

Each client then runs three continuing Hasher sessions, one per suite.
One MiB chunk reads feed the same Hasher; checkpoints at 16/32/48/64 MiB retain
their real offsets and provisional markers, later updates continue the session,
and finalization at 64 MiB must equal the independent complete-prefix result.
The client uses a 1 MiB source RAM budget and 1 GiB spool allowance. It records
checkpoint/update segments, finalization and total elapsed separately, and
closes the Hasher within the total region. Preparation is excluded. Four
checkpoint results and one final result are retained in full for every
session, with original/candidate wires compared outside the timer.

Five fresh processes per client measure import and CLI `--help` separately,
without warmups. End-to-end supervisor elapsed includes process startup;
import also reports its own region from immediately before `import sigma` to
its return. These are **process-cold** observations: no filesystem cache flush
occurs and no machine-cold claim is made. The CLI diagnostic uses the installed
`sigma.cli` entry through its exact isolated interpreter.

Functional profiles use a fixed 128-byte frozen vector chosen by its size,
before measurements, not by observed cost. A/D each retain a cProfile file and
verify the complete public hash result. The label explicitly describes Python
calls and the binding boundary; it is not a profile of Rust engine
instructions or functions. If an explicit perf executable was frozen, a
trivial child first tests `perf record` capability. Failure preserves its
streams as `UNAVAILABLE`. Success permits a separate native-client functional
hash under process-wide `cycles` sampling with a DWARF call graph; a subsequent
engine/profile failure is a real failure rather than a capability absence.
The recorded process includes Python setup and native execution; available
symbols and actual sample coverage must be inspected before attributing cost
to Rust. Profiled results never become ordinary timing samples.

All subprocesses use the exact installed interpreters, empty cwd/PATH and
private TMPDIR without timeouts. Parent artifacts and frozen diagnostic inputs
are checked around work. Commands, complete stdout/stderr, response hashes,
native-profile capability, profiles and results are preserved separately.
Wire divergence retains its first byte offset and response streams in
`first-diagnostic.json`; no failed response becomes a cheap sample. A PASS
receipt for this supplement can still explicitly declare native profiling
unavailable. The statistical analyzer may link its receipt as an optional
diagnostic without combining samples.

## Verification performed during development

Nine small fake-provider/transport tests passed; they exercise all route
adapters, prefix/reference versus continued-session equality, malformed offsets,
first wire mismatch and streams, honest profile labels, absent perf and refusal
to repeat a completed diagnostic. New focal tests hold the actual parent lock
while attempting both prepare/run, reject missing/zero/boolean/negative totals,
check all six parent-plan P7 copies before cleanup, and prove with a fake clock
that parsing and serialization precede the timed verify. No full diagnostic
acquisition or real P7 measurement ran.

An explicitly authorized functional smoke executed one untimed public hash
for each of the three existing original KATs through both installed CPython
3.13 packages, six cases total. Full wires matched the authenticated original
expectations; the client emitted no elapsed measurement. Receipt:
`.sigma-runtime/rust/artifacts/native-cost-diagnostics-functional-20261225-1/receipt.json`.
The full consumer passes, 64 MiB sessions, cold-process observations and
profiles remain unexecuted pending independent review and the final freeze.
