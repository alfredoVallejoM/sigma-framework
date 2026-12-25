# Private owned frame ABI 1.0

The public 43-symbol ABI is unchanged. Every descriptor uses the existing
`BytesArg { const uint8_t *data; size_t length; }` with normal C alignment.
`Frame*`, `Source*` and `NativeSource*` are distinct opaque handle types.

```c
sigma_status sigma_py_v1_frame_init_new(const sigma_context*,
    const BytesArg *binding, const BytesArg *source_sha256, const BytesArg *layout,
    const Source*, const NativeSource*, Frame**);
sigma_status sigma_py_v1_frame_state_new(uint32_t kind, const sigma_context*,
    const BytesArg *round_binding, const BytesArg *history_layout,
    uint64_t round_index, const BytesArg *state, Frame**);
sigma_status sigma_py_v1_frame_branch_new(const sigma_context*,
    uint64_t round_index, size_t branch_index, uint16_t algorithm,
    const Frame *typed_state_frame, Frame**);
sigma_status sigma_py_v1_frame_fold_new(const sigma_context*, uint64_t round_index,
    const BytesArg *branches, size_t count, Frame**);
sigma_status sigma_py_v1_frame_info(const Frame*, uint32_t *kind, uint64_t *length);
sigma_status sigma_py_v1_frame_copy(const Frame*, const Source*,
    const NativeSource*, Response**);
sigma_status sigma_py_v1_frame_write(const Frame*, const Source*,
    const NativeSource*, sigma_write_fn, void *user);
void sigma_py_v1_frame_free(Frame*);
```

Kinds are INIT=1, scalar round=2, vector round=3, Deep branch=4, Deep fold=5.
Only the state constructor accepts a kind argument and permits 2/3. An INIT
operation requires exactly one public/private source. Other copy/write calls
require both source pointers null. No pointer is encoded as an integer.

`OwnedFrameSpec` lives in a child module of core `rounds::framing`. Its private
constructors call the original frame factories once. Scalar/vector specifications
retain validated metadata and frozen wire. Branch construction reconstructs a
borrowed typed state view from those private fields, then calls the original
branch factory without repeating state-constructor validation hashes. Fold
construction uses the original fold factory. No frame algorithm lives in Python.

INIT owns context/prepared/layout and a cached encoded length, never a borrowed
source or self-reference. Queries need no source and no primitive work. Writing
borrows a canonical source through the existing guarded `streaming::with_source`
and the core INIT writer checks the operational SHA-256 identity. Its wire is
materialized only by copy; that one immutable response owns the bytes, and later
response length/copy queries cannot advance or replay the source again. The
Python materialization constant is checked before constructing a source view,
so the original lower-limit monkeypatch test still leaves streaming available.

Input record limits are checked by the existing parsers. State width and fold
count/width are checked before copying payloads. All output slots are initialized
before work; both valid scalar outputs are cleared even if the other is null.
Sink callbacks only borrow chunks synchronously, and their original Python
exceptions are retained by the existing invocation-local callback adapter.

The Python ABI maps only the INIT identity mismatch and materialization limit
back to InvalidInput/ValueError, preserving the original Python frame exceptions.
Other SourceChanged/I/O/resource/callback errors preserve their own categories.
A failed streaming write can leave a partial borrowed sink; the caller aborts it.

The new core tests compare INIT/state/branch/fold bytes against the original core
frames and require no logical/physical primitive work for queries, copies and
branch metadata validation. The FFI tests cover source-independent ownership,
state-free before branch copy, all-output clearing, source mismatch and sink
callback failure. These tests await the next coordinated build; this document
is an implementation contract, not formal acceptance.

Deferred ctypes registration after that build:

```python
'frame_init_new': (I32, [H, P(BytesArg), P(BytesArg), P(BytesArg), H, H, P(H)]),
'frame_state_new': (I32, [U32, H, P(BytesArg), P(BytesArg), U64, P(BytesArg), P(H)]),
'frame_branch_new': (I32, [H, U64, Z, U16, H, P(H)]),
'frame_fold_new': (I32, [H, U64, P(BytesArg), Z, P(H)]),
'frame_info': (I32, [H, P(U32), P(U64)]),
'frame_copy': (I32, [H, H, H, P(H)]),
'frame_write': (I32, [H, H, H, WRITE, H]),
'frame_free': (None, [H]),
```
