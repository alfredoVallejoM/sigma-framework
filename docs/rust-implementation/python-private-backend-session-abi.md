# Private Python backend session ABI

This family supplements the direct typed-array backend call. It does not change
the 43 public C exports. Implementation and runtime validation are pending the
coordinated build; no dynamic fallback is permitted.

The first owned-session implementation passed the parent-controlled native3
workspace tests and strict Clippy. The explicit scheduler adapter and physical
metadata additions below await the next coordinated candidate.

```c
Status sigma_py_v1_backend_session_new(uint32_t kind, uint16_t workers,
                                     BackendSessionHandle **out);
Status sigma_py_v1_backend_session_execute(const BackendSessionHandle *session,
                                         uint8_t canonical,
                                         const TaskArg *tasks, size_t count,
                                         Response **out);
Status sigma_py_v1_backend_session_close(const BackendSessionHandle *session);
void sigma_py_v1_backend_session_free(BackendSessionHandle *session);
Status sigma_py_v1_options_builtin_scheduler(const OptionsHandle *options,
                                           RunFn run, void *user);
```

Kinds 2 and 3 select native threads and native processes. Worker validation and
the installed worker identity use the existing core paths. Construction owns the
configuration; workers start lazily on the first nonempty batch. Subsequent raw
batches reuse the same pool. Raw empty/arbitrary/repeated positions retain the
direct backend contract. Response operation 500 and its metadata layout are
identical to `backend_execute`. These calls share its task decoder and result
projector. The session owns its cancellation token and pool without borrowed or
self-referential pointers.

Canonical mode validates task positions and merges worker observations once in
the native coordinator; raw mode returns owned per-result observations.

The caller leases the session exclusively through each synchronous call. Close
is idempotent and reports shutdown failures; execute after close returns STATE.
Free accepts NULL and releases the pool even if explicit close was skipped.
Output slots are initialized before checking inputs. Panics poison mutable state
through the existing `Mutable` guard. Native failures propagate with their
category, detail and errno; they never select another scheduling engine.

Python `_PoolSession` preserves the original backend identity, PID, thread and
closed checks using ContextVar ownership and nested restoration. Normal exact
Thread/Process backends use this native session. An explicitly replaced Python
executor constructor or an injected executor remains a foreign scheduling
extension: its map/shutdown methods run as requested, and every component hash
still calls the packaged Rust primitive. Such an extension is selected by
explicit replacement only, never by catching native errors.

The private options setter wraps the original same-thread callback in the
concrete core `BuiltinSchedulerBackend` accounting adapter. Only Python exact
built-in Thread/Process objects with an explicitly replaced executor select it.
Every external result is recomputed, including this adapter and the direct
private mode 4. Neither the public constructor nor a backend name grants trust.
The adapter suppresses only the additional compatibility events and capture
while verifying, using `without_compatibility`; actual provider finalizations
remain in the physical ledger. Replaced executor lifetime and valid results
retain the original Python view, while forged values are rejected. The former
public shape-only trusted-results helper has been removed. Earlier native4–8
receipts below describe the historical behavior before this correction.

`_native.options` opens a lazy Python session only for this explicit extension
and closes it in a contextmanager finally block. The ordinary path continues
to use the native evaluation-owned pool. A Hasher retains its callback storage
but opens a fresh session around each checkpoint or finalize, with finalization
still consuming the Hasher on cancellation. Nested ContextVars restore their
outer session; PID/thread/closed checks prevent borrowing foreign sessions.

Worker counter scopes return their actual native physical records in the
private `_physical_counts` result attribute. This leaves the original frozen
dataclass fields and equality unchanged, including across pickle transport.
The coordinator aggregates these records in `PrimitiveCounters._physical`
separately from compatible counts and the native counter owner. It never uses
compatible counts as a substitute for physical data. Physical records already
returned by an executor are merged before validating its component widths;
compatible counts and capture retain the original successful-result merge.
The extension cannot reconstruct work whose telemetry an external executor
does not return.

Deferred ctypes entries, to be activated only once the matching library exists:

```python
'backend_session_new': (I32, [U32, U16, P(H)]),
'backend_session_execute': (I32, [H, U8, P(TaskArg), Z, P(H)]),
'backend_session_close': (I32, [H]),
'backend_session_free': (None, [H]),
'options_builtin_scheduler': (I32, [H, RUN, H]),
```

## Installed validation

The parent native4 workspace release tests, strict Clippy and build passed.
The installed wheel then passed all eight new source/session regressions in
both Python 3.10 and 3.13, from an empty directory with `-I -B`. Both runs
verified the packaged library SHA-256
`620c2d62063fff458cef227705239a93254cfc7a07ae71aab011f10fe52f548e`
and the package location beneath their independent environment prefix.

`evidence/python-helper-tests-py310.json` and
`evidence/python-helper-tests-py313.json` retain interpreter/package provenance,
installed source and test hashes, library identity and complete test logs.
The tests compare every physical counter field and captured input against the
serial evaluation, exercise real injected ThreadPoolExecutor scheduling,
three incremental evaluations with separate pools, error identity and scope
restoration, and native session ownership across nested/copied contexts.
This verifies this adapter; full library acceptance remains with the parent
integrated suite.
