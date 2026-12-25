# Linux native10 / wheel11 final engineering evidence

The frozen candidate is functionally validated within the declared Linux x86_64
GNU scope. Its measured cost does **not** support a general speedup claim:
four of the six primary cells show material regressions and two are uncertain.
The cost decision is `REVIEW_MATERIAL_REGRESSION`. Default-engine replacement
is not authorized by these results. Integral delivery acceptance is recorded
separately by the identified reviewer, not inferred from a completion marker.

## Candidate and scope

- Plan: `a9ea0bf16e8a772f2d5bd6277cb69ba8f082e5a9`.
- Original Python: `db8d3848a1e0c43d69837d2d9385464c481193df`.
- Native build source: `ee60220b400e177aed5380f9ed68a40d7ac712a5`.
- Acquisition checkout: clean `b326a052fe4cbb2ee1869eb0931b8a579db6676d`.
  Its 111 native build inputs and 43 packaged Python modules are byte-identical
  to the compiled candidate. Later delivery notes do not change this identity.
- Wheel11 SHA256: `39a664723ff1e660391e9480a1c855d71326e4e754f73a00444fb2aadc1eb854`.
- `libsigma.so` SHA256: `9f4eead3d9a0a25e061f9cee616c818cc2a6caaa38475c8b68f9bbca76f3ba8b`.

Only Linux x86_64 GNU is accredited. Linux aarch64, macOS arm64 and Windows
x86_64 remain PENDING and unadvertised. Ticket5.2 retains its explicit limit:
55 observed Sigma imports in ten historical files and two functional integration
tests were checked; import/integration of complete historical consumers was not
executed. Historical scientific entrypoints were not run. These are engineering
conformance and implementation-cost results, not cryptographic hardness evidence.
The sealed planning documents, `main`, releases, Actions and global installations
are outside this delivery change.

## Functional evidence retained

The existing identified reviews cover phases0–3 and phase4 plus the declared
functional scope of phase5. They authenticate native10 and installed wheel11,
not the earlier failed native8/9 candidates. The public external-backend trust
bug was fixed and independently verified; external results retain full validation.

Native10 passed all six prescribed Rust commands with Rust1.99.0, including
184 debug and184 optimized tests. Core conformance contains12,684 cases
(384 core,12 large and12,288 codec cases) and814 streaming/backend routes.
CLI conformance contains105 cases and335 commands. Public C/C++/Go clients,
48 C negative cases and the client-side ASAN/UBSAN configurations are recorded
separately; they do not establish Rust sanitizer coverage. Miri was unavailable
for this toolchain and Valgrind was absent.

Installed wheel11 passed394 original functional tests per interpreter on
CPython3.10.22 and3.13.18, plus50 adapter test methods per interpreter
(JUnit aggregate107:50 XML testcase nodes plus57 subtests). Installed B–F,
ABI state/ownership tests, package/licence audits and actual wheel11 rollback
are preserved in the existing evidence. The rollback restored all38 original
modules per interpreter and preserved18 files across three suites and two
interpreters:6 native-issued digest wires,6 contexts and6 messages. The six
digest wires were checked after restoration, including wrong-message/context
controls. Retained obsolete physical-count expectation failures are not
silently relabelled as successful executions.

## Go lifetime correction found by integral review

The integral reviewer reopened ticket5.3 because the Go wrapper delegated
concurrent Close coordination to its caller and lacked a consumer-context
cancellation example. Commit `57e6a339880e39532ef80da104f32566ac1cbcbe`
corrects the shared owner state and its31 C-call consumers: each call retains a
lease through native access and both copy steps; Close rejects new normal
leases, waits for current users and frees once. Aliased Close waits for the
same destruction completion. Token Request remains available during a pending
close while existing token users still need cancellation. No public API,
algorithm, native binary or Python package changed.

The context.Context example translates cancellation to Request and stops/joins
its watcher before freeing the token. A gated real native-reader test verifies
cancellation while Context, Source, Options and Cancellation all await Close;
two further regressions cover aliases/destruction and acquisition error paths.
The author's full Go test suite and the independent reviewer's three targeted
regressions pass with the race detector.126 contracts (40/43/43 by suite) also
pass with a raced conformance client and the runner's exact emptyPATH environment.
The normal refreshed client and unchanged C++ client each pass384 original
cases,48 original negatives and their shared236-command supplement. Native10
and all136 expanded frozen cost-artifact identities remain unchanged. The cost
study measured A/B/C/D, not this Go binding, and is not relabelled as a Go result.

Compiler invocations use the same aggregate2GB/swap0/jobs1 guard. Go race checks
cover the Go adapter, not Rust internals. Source/Hasher exclusivity and Options
configuration permissions remain those of the C ABI. A callback must return
rather than waiting for its own active owner's Close. The ledger retains the
original OPEN and exact-commit FIXED records; independent final verification is
recorded separately before ticket acceptance.

## Acquisition and independent replay

`final-linux-x86_64-20261225-1` completed296 pilot responses,4,120 ordinary
confirmation responses (74 cells,1,030 paired four-client blocks) and960
separate observations. Calibration was sealed at09:42:13 UTC, before the first
confirmation at09:45:39 UTC, with fixed lots. The service exited0/success,
10:16:06–15:10:02 CET on2026-12-25, without CPU or elapsed-time limits,
without restart and without compiling during acquisition.

The independent raw review authenticated12,378 identities,306 original
reference cases,240 compatible observation comparisons and465 supplement
artifacts, including all77 previously deferred hashes. It found no recorded
failed samples, selective retries, orphan response streams or unknown in-flight
outcomes. This is a finite recorded-history finding, not a claim about deleted
history or continuous absence of unrelated host load.

The complete analyzer replay is byte-identical to the original analysis:
`4c322c4cf1316ba0a6c12adf93788c40a13378daf9279ab9bf0a8f4f4d92793c`.
A separate verifier without importing the analyzer independently checked all74
cells, paired order, lots, resources, ratios and quantiles, plus the six primary
bootstraps (50,000 replicates each; relative tolerance1e-12).

A is the original installed CPython3.13 implementation; B is the direct Rust
client; C uses the public C ABI; D is installed wheel11 through CPython3.13.
This Intel Core i5-6600 Linux x86_64 host used affinity0–3 and two client warmups.
Caches were not flushed. Shared preparation and custody checks are outside the
client timer. Each primary row has20 paired blocks. Times below are medians in
ms/op; ratios are paired geometric means, not ratios of those medians.

| Suite / MiB | A / B / C / D, ms/op | A/D [adjusted interval] | A/B / C/B / D/C / D/B | Classification |
|---|---|---|---|---|
| 0321 / 1 | 41.621 / 46.440 / 46.012 / 52.570 | 0.783 [0.727, 0.845] | 0.887 / 0.988 / 1.146 / 1.132 | material_regression |
| 0321 / 64 | 1936.402 / 2922.674 / 2882.797 / 2978.096 | 0.652 [0.649, 0.654] | 0.663 / 0.984 / 1.033 / 1.017 | material_regression |
| 0323 / 1 | 52.867 / 46.688 / 46.746 / 53.892 | 0.993 [0.872, 1.131] | 1.142 / 0.998 / 1.152 / 1.150 | uncertain |
| 0323 / 64 | 1945.957 / 2916.271 / 2870.428 / 2971.720 | 0.653 [0.650, 0.656] | 0.666 / 0.985 / 1.035 / 1.019 | material_regression |
| 0324 / 1 | 68.256 / 58.697 / 58.725 / 65.586 | 0.976 [0.874, 1.080] | 1.088 / 0.998 / 1.117 / 1.115 | uncertain |
| 0324 / 64 | 2539.190 / 3669.077 / 3624.488 / 3714.926 | 0.683 [0.680, 0.687] | 0.693 / 0.989 / 1.025 / 1.014 | material_regression |

Primary intervals are approximate two-sided percentile bootstrap intervals
with family95% Bonferroni correction across six cells, seed1299013619287137280,
cell seed `random.Random(f"{seed}:{cell_id}")` and linear quantiles at `(n-1)*p`.
All74 cells, individual ratios, absolute values, ranges/quartiles, resources,
coverage and the30 five-repeat descriptive cells remain in the raw analysis.
No extreme-tail or matrix-wide improvement is inferred from short samples.
The measured direct-Rust client is also slower than A in the64 MiB primary
cells; these comparisons do not establish the underlying cause or isolate
causal interpreter overhead. No product optimization followed this dataset.

RSS is a process-lifetime getrusage peak including setup/warmups; child RSS is
the maximum for one waited child, not an aggregate. Sampled descendant RSS is
not an exact peak and may double-count shared pages. Unmeasured allocations,
copies, source and spool quantities remain null. Fresh import/CLI processes do
not mean cold filesystem caches.

## Separate native phase diagnostic

The three predeclared128-byte serial cases were executed after the original
campaign completed. This is a separately identified supplement, not a claim
that native phase profiling preceded confirmation. The candidate, packages,
original datasets and binaries were unchanged; there was no optimized candidate
to retest or new primary acquisition. The earlier conformance/cProfile/checkpoint
supplement did precede confirmation as the driver records.

A standalone wrapper links the unchanged precompiled core and calls the existing
B main with its original arguments. It records existing coordinator TLS phase
events across preparation, two warmups, lot1, resource collection and output.
All three complete wires match the frozen original references. Across the three
cases all ten named phases were observed, with432/588/618 balanced events.
Unobserved phases per case remain null. Inclusive times overlap; exclusive times
subtract only marked children. Observer overhead is uncorrected. These wall
measurements are neither CPU/instruction profiles nor profiles of the installed
shared library, and do not explain the1/64 MiB regressions by extrapolation.

Both synthetic recorder selfchecks passed. An invalid-context control returned2
with original B's error and diagnosticFAIL. The first external comparator stopped
after the successful0321 capture because its Layout count expectation omitted
the InitFrame/state-frame constructor canonicality checks, which recompute
the initial/round layout under a second Layout guard. The original failure and raw
capture are retained; a new comparator derives the correct counts from source.
0321 was not repeated, and0323/0324 were each acquired once.

The original `/usr/bin/perf` wrapper failed with an emptyPATH before testing
kernel capability. A new, separate, authenticated real-ELF probe reached the
kernel and exited255 with an actual cycles-event permission denial
(`perf_event_paranoid=4`/capabilities). Both UNAVAILABLE records are retained;
no D native instruction profile was executed and no system policy was changed.

Every compilation used the shared aggregate2,000,000,000-byte ceiling
(kernel1999998976), swap0 and one compiler job, without CPU/wall time caps.
In that diagnostic step only the wrapper/tests were compiled; precompiled
core/dependencies were reused unchanged. Go was compiled separately for its
later lifetime correction as recorded above. Its actual service memory peak was
420585472 bytes, with zero OOM events. Before/after custody for454 diagnostic
paths was identical.

## Raw evidence and reproduction

`evidence/native10-final-cost-raw-20261225-1.tar.gz` preserves12,057 original payloads
(81,951,289 bytes) plus its2,287,070-byte generated manifest:12,058 members,
84,238,359 bytes total, in6,771,419 compressed bytes, SHA256
`79ba245808d9ba5740b7525ec90d991609ce97f6b2ef851ab7f5d96570594d67`.
It contains original journals, stdout/stderr, reference cases, manifests,
receipts, complete analysis, the independent verifier/identities and all native
phase diagnostic sources, commands and first-failure records. The included
`bundle-manifest.json` authenticates each member. Every member was reopened and
checked against its original size/SHA256 after packing.

The27 excluded external files are individually identified in that manifest:
large deterministic inputs retained locally, diagnostic executables retained
locally, and the byte-identical replay. Compiler caches and release binaries
are not shipped in this source-evidence archive. Exact original absolute paths
and bytes are preserved; extraction alone does not recreate installed host
artifacts. Full `CostRun` replay requires the original frozen checkout, installed
packages and authenticated local artifacts. Do not edit the recorded manifest to
make it point at a later candidate. The original data remain under
`.sigma-runtime/rust/cost-runs/final-linux-x86_64-20261225-1/` in the main checkout.

Original analysis: `tools/rust_native_cost_analysis.py` against ordinary/ with
external manifestSHA256 `08b014e70d764cd130558c7e17fbc88498946f206c767cde47a7455ba852e36c`,
writing to a new output file. Independent raw/statistical verification source is
`cost-independent/verify_raw.py` within the archive. Reproduction requires its
declared original paths/artifacts, not just the compact review receipt.

The separate `evidence/native10-go-close-raw-20261225-1.tar.gz` preserves the
Go correction sources/build logs, all refreshed C++/Go functional raw data and
the independent verification snapshot preceding final attestation. It contains
2,745 original payloads (94,856,142 bytes) plus a538,606-byte manifest:2,746
members/95,394,748 bytes total, compressed to33,257,525 bytes, SHA256
`05052bf0abf7fcb5e0b1f8f7870dd714f7b4136b66641bf92f0422a6642388f6`.
Every member was reopened and compared by size/SHA256. Four external executable
identities are listed; compiler caches and binaries are excluded. The final
identified delivery attestation is versioned separately, avoiding a circular
archive/receipt reference.

## Delivery decision

Identified independent reviewer `/root/rust_integral_closure_review` accepts
**reviewable delivery in the permitted Linux GNU engineering scope**. Its five
separate functional, ABI, bindings, platform and cost verdicts are in
[the integral review](review-native10-final-linux.md) and its
[immutable attestation](review-native10-final-linux.json). The Go finding is
VERIFIED against commit57e6a339; the append-only ledger retains OPEN/FIXED/VERIFIED
and the scoped6.1–6.4 review records, with zero mandatory defects outstanding.

`STATUS.json.complete` and literal whole-plan acceptance remain false because
complete historical-consumer integration under5.2 and other proposed hosts are
PENDING. `permitted_linux_delivery_complete` is true. This scoped acceptance
never converts an exclusion into a passed test. Four material cost regressions
and two uncertain primary cells remain the actual result. No global gain,
default-engine change, main merge, release, Actions or global installation
change is authorized by this delivery. Correctness, scoped delivery and any
future default-engine decision remain separate.
