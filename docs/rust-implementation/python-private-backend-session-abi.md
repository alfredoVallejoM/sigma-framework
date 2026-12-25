# Private Python backend session ABI

This family supplements the direct typed-array backend call. It does not change
the 43 public C exports. Implementation and runtime validation are pending the
coordinated build; no dynamic fallback is permitted.

```c
Status sigma_py_v1_backend_session_new(uint32_t kind, uint16_t workers,
                                     BackendSessionHandle **out);
Status sigma_py_v1_backend_session_execute(const BackendSessionHandle *session,
                                         const TaskArg *tasks, size_t count,
                                         Response **out);
Status sigma_py_v1_backend_session_close(const BackendSessionHandle *session);
void sigma_py_v1_backend_session_free(BackendSessionHandle *session);
```

Kinds 2 and 3 select native threads and native processes. Worker validation and
the installed worker identity use the existing core paths. Construction owns the
configuration; workers start lazily on the first nonempty batch. Subsequent raw
batches reuse the same pool. Raw empty/arbitrary/repeated positions retain the
direct backend contract. Response operation 500 and its metadata layout are
identical to `backend_execute`. These calls share its task decoder and result
projector. The session owns its cancellation token and pool without borrowed or
self-referential pointers.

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

Deferred ctypes entries, to be activated only once the matching library exists:

```python
'backend_session_new': (I32, [U32, U16, P(H)]),
'backend_session_execute': (I32, [H, P(TaskArg), Z, P(H)]),
'backend_session_close': (I32, [H]),
'backend_session_free': (None, [H]),
```
