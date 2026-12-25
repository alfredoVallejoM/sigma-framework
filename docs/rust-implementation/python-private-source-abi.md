# Private source ABI 1.0

Status: the initial family passed the coordinated release batch (53 FFI tests); the eager file-snapshot addition and its regressions await the next coordinated batch. The normal
`sigma_v1_*` header is unchanged. All new names begin `sigma_py_v1_` and use
the common statuses, pointer contracts and `sigma_py_v1_abi() == 0x10000`.

Opaque `NativeSourceHandle` and `SourceCursor` values own their native resources.
No pointer is encoded as an integer, no global registry exists, and a cursor
keeps its source allocation alive. Calls on sources/cursors require exclusive
use, as for the normal source ABI. Every free accepts NULL and invokes no user
callback. Bytes and paths are copied during construction.

| Suffix | C arguments after the shared prefix | Meaning |
|---|---|---|
| `source_bytes` | `const uint8_t*, size_t, Source**` | Immutable owned bytes. |
| `source_file` | `uint32_t kind, uint32_t encoding, const uint8_t*, size_t, Source**` | Eager stable file (kind 2) or private mmap snapshot (kind 3). |
| `source_file_snapshot` | `uint32_t encoding, const uint8_t* path, size_t n, uint8_t use_mmap, const sigma_cancel*, Source**` | Eager two-pass private file snapshot; optionally retain its second private mmap copy. |
| `source_spool` | `sigma_read_fn, void* user, uint64_t ram, uint64_t spool, size_t read_size, uint32_t temp_encoding, const uint8_t* temp, size_t temp_n, Source**` | Eager reader capture using the exact native reader policy, including RAM clamping. |
| `source_incremental` | `uint64_t ram, uint64_t spool, uint32_t temp_encoding, const uint8_t* temp, size_t temp_n, Source**` | Mutable native incremental spool, with the original policy rejection. |
| `source_info` | `const Source*, uint64_t* length, uint32_t* flags` | Current length; flags CLOSED=1, ROLLED=2, FINALIZED=4. Only incremental begins unfinalized. |
| `source_update` | `Source*, const uint8_t*, size_t` | Append to an active incremental spool. |
| `source_snapshot` | `Source*, Source**` | Independent eager replayable copy of an incremental prefix. |
| `source_finalize` | `Source*` | Mark the incremental source replayable exactly once. |
| `source_evaluate` | `const sigma_context*, Source*, const sigma_options*, const sigma_cancel*, sigma_result**` | Evaluate the actual native source; suppress compatibility observation only for anticipatory Digest construction while retaining physical observations. |
| `source_free` | `Source*` | Invalidate/drop every live cursor before closing resources. |
| `cursor_new` | `Source*, size_t chunk_size, Cursor**` | Start one bounded replay; keep a shared source lease for its duration. |
| `cursor_next` | `Cursor*, uint8_t* has, Response**` | One chunk as frozen response operation 400, no scalars and one blob. EOF is OK/has=0/out=NULL. |
| `cursor_free` | `Cursor*` | Drop iterator before its source lease/allocation. |
| `cancel_query` | `const sigma_cancel*, uint8_t* cancelled` | Atomic query only; NULL means disabled/not cancelled. |

Path encoding matches the normal ABI: 1 is native Unix bytes; 2 is Windows
UTF-16LE bytes. A temporary-directory encoding of zero requires an empty path
and means the native default. A positive encoding requires a nonempty native
path. No process-wide environment or temporary-directory setting is changed.

Cursor pulls compute at most one requested chunk, bounded by the core's 2^24
maximum. Copying that response never advances the iterator. Both `has` and
`out` are cleared before any work, including when another mandatory output is
NULL. Errors publish no response. EOF/error releases its iterator and lease.

The source handle owns an `Rc` allocation with a `RefCell` state. A cursor holds
an immutable guard and the native borrowing iterator. Lifetime extension is
isolated to the FFI adapter: the guard prevents state mutation, the `Rc` keeps
the address stable, and explicit drop order releases iterator, then guard, then
source. The source stores only weak cursor references; freeing it first drops
all iterators and guards before closing the resource. No extended reference is
returned through C or stored in an immutable response. Unsafe code in the core
remains forbidden.

The Python binding passes owners, rather than raw pointers, into its call helper.
It leases the owners and their source dependencies while ctypes releases GIL;
explicit close during that call is rejected. Python callback exceptions remain
in a calling-context-local owner and are re-raised after C returns CALLBACK.
This document does not claim runtime validation, cross-platform acceptance or
phase completion.

The eager file snapshot directly reuses the core `private_file_snapshot` helper.
Only its Rust visibility becomes public with `doc(hidden)`; its implementation
and source limits do not change. The optional mmap retains both independently
owned copies until source free, preserving the existing 2N disk lifetime.
Filesystem work completes before the Python facade validates evaluation-only
arguments. The facade checks cancellation before entering and the native helper
checks it around the existing stable replays.

`NativeSourceHandle::with_canonical` requires an open finalized source and an
exclusive interior lease. The parent adapter may prepare or frame the borrowed
canonical source without evaluating it or transferring ownership. Public
`Source::with_canonical` supports only bytes/replay; file/reader descriptions
return ARGUMENT without I/O. It reuses replay callbacks and retains the existing
poison and callback-error rules. No reference can escape either closure.

The stable-file Python facade defers native free while an already-started Python
cursor remains borrowed. Closing the facade rejects new cursors and length
queries while permitting that existing replay to finish, matching the original
Python generator. The underlying source-free ABI still invalidates all cursors.
