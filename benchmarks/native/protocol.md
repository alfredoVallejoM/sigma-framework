# Native cost client protocol

This protocol prepares the engineering comparison in `docs/rust/PERFORMANCE.md`.
It does not itself execute a pilot, confirmation matrix or statistical analysis.
The paired input generator and prefixed lot plan belong to the outer harness.
Python clients A/D, Rust client B and C ABI client C receive these seven
positional arguments:

```
operation context.bin message.bin evidence.bin|- backend lot chunk_size
```

| Argument | Contract |
|---|---|
| operation | `hash_bytes`, `hash_reader`, `incremental`, `structure_from_wire`, `verify_from_wire`, `hash_file_snapshot`; separate diagnostic `observe_hash_bytes` |
| context.bin | Canonical context supplied by the harness; read and decoded before timing |
| message.bin | The same paired message path for all clients; bytes loaded before timing except reader/file operations |
| evidence.bin | Required for both wire operations; wire loaded before timing, parsed inside every operation; `-` for other operations |
| backend | `serial`, `threads2`, `threads4`, `processes2`, `processes4`; P7 uses serial |
| lot | Prefixed integer 1–8192; reader, incremental, snapshot-file and observed operations require 1 |
| chunk_size | 4096 or 1048576 for incremental; zero for other operations |

Clients perform exactly two complete warmups outside the timer, then exactly
`lot` operations. They do not calibrate themselves, select a faster repeat,
force parameters, compare with expected output, or activate trace/capture.
Ordinary operations also leave primitive counting disabled.
The harness checks the result and file identities outside the timed region.
Rust client B must be installed beside its matching `sigma-worker`. The C
client uses the worker belonging to its linked installed library. Neither
client searches PATH for a worker or falls back to another engine.

The region includes the public API operation, canonical wire serialization or
ABI copying, and disposal of its operation-owned result/source/Hasher. Worker
pools are created lazily and closed in each hash; only backend configuration is
reused. The previous iteration's wire is released when replaced. One final
wire remains live for out-of-region transport/checking, identically to the
Python client. JSON encoding and wire-to-hex conversion are outside timing.
Rust uses `std::hint::black_box` on each complete operation outcome to prevent
dead-code elimination, including during warmup.

Reader operations open the input, capture it once with a 1 MiB source memory
budget, permit at most 1 GiB spool, evaluate and close it within the operation.
They never load the whole message in common preparation. Incremental operations
use the same source budgets and their requested chunk size. Snapshot-file
operations use `snapshot=true,use_mmap=false`. The 1 MiB limit is the source
policy, not a process-wide RSS promise.

For `structure_from_wire`, each operation parses the original wire, checks
syntax and releases the inspection object. It returns a verdict, without wire.
For `verify_from_wire`, each operation parses the supplied wire and performs
full message/context verification, then releases its objects. It also returns
a verdict without wire. The Rust and C APIs require a byte source for full
verification, so their public byte-source construction/copy belongs to the
operation. The diagnostic historical Python path with a prebuilt Digest is a
separate comparison, not this protocol.

Success emits exactly one JSON object. Its common fields are `client`,
`operation`, `backend_requested`, `backend_used`, `lot`, `elapsed_ns`,
`own_cpu_ns`, `child_cpu_ns`, `rss_bytes`, `child_rss_bytes`, `rss_method`,
`wire_hex`, boolean `verdict`, `counts` and `physical_counts`. Wire is lower-case full canonical hexadecimal
for hash operations and null for P7. Missing measurements are null:
`aggregate_rss_bytes`, `allocations`, `copies`, `source_bytes`, `internal_bytes`,
`source_replays`, `spool_bytes`, `aggregate_temporary_bytes`. Client-specific
artifact metadata may accompany these fields. A failure exits nonzero with a
diagnostic and must never become a valid cheap sample.

The separate `observe_hash_bytes` diagnostic performs the same byte hash with
lot 1. Its two warmups run before primitive counting is enabled. It never
captures primitive messages. The 240 P1 passes per client form a separate
observation phase (960 client responses), outside calibration and the 4120
ordinary measurements and their primary ratios. `counts` and `physical_counts`
are null for ordinary operations. In the diagnostic they contain rows ordered
by `(algorithm,domain)`, with numeric `algorithm`, `domain`, `calls`,
`input_bytes` and `output_bytes`. These are actual compatible and provider
counters, respectively. B exposes both through the core observer. The public
C ABI exposes compatible counters only, so C reports `physical_counts:null`.
Missing physical counters must not be inferred or replaced by zeros. Counter
rows are transported after timing; C copies the compatible rows before freeing
its observed result, within this separate diagnostic operation.

Linux elapsed time uses a monotonic clock (`Instant` in Rust,
`CLOCK_MONOTONIC` in C). Own and waited-child CPU are actual deltas of
`getrusage` user+system time, converted from timeval microseconds to nanoseconds.
Self CPU includes threads. Child CPU includes only reaped children and waited
descendants. RSS uses Linux `ru_maxrss` KiB converted to bytes, collected after
the measured loop, with lifetime high-water marks that include setup and
warmups. The child value is the maximum of one waited child; it is not a sum or
the peak of the process tree. `aggregate_rss_bytes` stays null until an external
sampler supplies an identified measurement. See the
[Linux getrusage manual](https://man7.org/linux/man-pages/man2/getrusage.2.html)
and the [Rust libc binding](https://docs.rs/libc/latest/libc/fn.getrusage.html).

All compilers must run through the shared 2 GB/swap-zero resource guard.
Functional preflight may run the normal path with two warmups and lot 1 on the
three frozen KATs and rejected cases. Such output is labeled preliminary
functional validation, without pilot/final status or conclusions about speed.
The full pilot and paired matrix require their own authorized acquisition and
frozen artifact/input/lot identities.
