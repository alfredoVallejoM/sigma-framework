# C++ and Go functional matrix

The immutable development run is
`.sigma-runtime/rust/artifacts/wrapper-conformance-20261225-2/`. Its binaries,
compiled source snapshots, build settings and complete streams are preserved.
`wrappers-conformance-validation.json` records the aggregate result and links
the individual run receipts. This is author validation; independent acceptance
remains separate.

| Check | C++ RAII | Go cgo |
|---|---:|---:|
| Original KATs | 3 | 3 |
| Baseline inputs | 102 | 102 |
| Legal parameter windows | 279 | 279 |
| Public field values compared byte for byte | 45,184 | 45,184 |
| Original structural/full negatives | 36 / 12 | 36 / 12 |
| Wrapper contract assertions | 126 | 126 |
| Source/backend combinations | 34 | 34 |
| Valid context constructors from original components | 3 | 3 |
| Additional native missing-file IO errors | 3 | 3 |

`conformance/cpp/producer.cpp` calls the actual C++ wrapper, rather than compiling
the C producer as C++. `bindings/go/cmd/conformance` imports the actual Go module;
its small C helper owns callback buffers and state, without retaining Go
pointers or implementing algorithms. The task callback pins its OS thread for
the duration of its borrowed task view. Both clients use only the public ABI.

The common C comparator runs all 384 cases per wrapper. The optional `client`
and `custody` arguments preserve its default C behavior while labeling these
clients and authenticating their additional materials. Supplemental transport
uses the same byte comparator and preserves stdout/stderr before parsing or
checking them. Six transport unit tests pass, including first-counterexample
injection and duplicate-response rejection.

The 48 negatives come from the original authenticated installed-reference
capture, without new recipes or candidate-generated expectations. Accepted
digest and explicit evidence are decoded, serialized and verified against
original bytes. Each wrapper also produces explicit evidence from message and
context alone. That output is first compared to the original, then parsed and
verified by both wrappers. Expected evidence never enters a hash operation.
Mismatched expected contexts are checked against an absent lazy file to prove
that verification does not perform source I/O first.

The operational cases use an original 4097-byte baseline input per suite, so
incremental 4096-byte updates cross a chunk boundary. They cover snapshot file,
mmap, reader 4096/65536, incremental 1/4096/1048576 and replay. Deep suites add
serial, threads 2/4 and processes 2/4 with the matching preserved worker.
Contracts cover ownership and aliases, ranges, quotas, native observations,
source consumption/change, callback failure and capacity violations,
cancellation before/read/checkpoint/finalize, and concurrently shared immutable
contexts, options and results. Custom task views exercise getters, incomplete
submission, duplicate submission and callback failure; the wrappers contain no
custom cryptographic provider.

All native compilation used the shared guard with memory.max 1,999,998,976
bytes, swap.max zero and one build job. C++17 compiled with strict warnings;
Go 1.27.5 used the isolated toolchain and cgo, with no external Go dependencies.
`go test -p 1 -v -timeout 0 ./...` passed its two tests and three KAT subtests
against lib2. Runtime producer checks used an empty PATH. These results concern
Linux x86_64 dynamic linking; historical C/C++ sanitizer clients retain their
own receipts and are not relabeled as these producer builds.

The first run's diagnostic remains preserved: after both 384-case matrices and
all negatives passed, a runner selector requested nonexistent baseline size 64
and raised StopIteration. The frozen original sizes were not changed. The
final runner selects 4097. An earlier C++ build also retained its warning about
misleading indentation before that formatting correction.

No performance measurements or formal release acceptance are claimed here.
