# Invocation and observation ABI (private v1)

This supplements `python-private-abi.md`. It does not change the 43 public
`sigma_v1_*` exports. All functions use the existing signed 32-bit Status and
the existing immutable Response/free protocol. Handles are typed pointers,
never scalar values or process-wide registrations.

```c
typedef struct Observer Observer;
typedef int32_t (*InvokeFn)(void *user);
int32_t sigma_py_v1_observer_new(uint32_t flags, uint64_t limit, Observer **out);
int32_t sigma_py_v1_observer_query(const Observer *, Response **out);
void sigma_py_v1_observer_free(Observer *);
int32_t sigma_py_v1_invoke(const Observer *counter, const Observer *capture,
                         InvokeFn callback, void *user, Response **out);
```

Observer flags are `2` for counters and `4` for input capture; flags `2`, `4`,
and `6` are legal. A capture requires an explicit aggregate byte limit which
must fit `size_t`; a counter-only observer requires limit zero. Owners are
detached at construction: creating or querying one never activates TLS.
The optional counter pointer must own counters and the optional capture pointer
must own capture. The same observer may occupy both slots. Each null pointer
disables that kind of observation, including any active outer native observer.
The prior native observer selection is restored on return and on unwind.

The callback must remain alive through invoke, execute synchronously on the
calling thread, catch every Python exception, and return a Status. It may make
multiple native calls. Its Python exception is retained by the binding rather
than encoded in this ABI. There is no mutable handle or RefCell borrow spanning
the callback. A callback may query an observer or invoke nested calls on the
same calling thread. Other threads must not use that observer concurrently.
Python leases enforce this exclusion and retain owners used by accumulators.
Scope exit deactivates the contextvar; ownership lasts until all leases end.

An invoke which ran its callback returns transport OK even when the callback
returned an error. Its Response contains:

- scalars `[status, has_errno, errno_bits]`, where status is the callback's
  nonnegative Status, has_errno is 0 or 1, and errno_bits is a signed i32 raw OS
  errno represented by its u32 bit pattern (zero when absent);
- blob 0: the UTF-8 native diagnostic, empty on success or if that status had no
  matching native core error.

Malformed invoke arguments or output allocation failure use transport status
and leave the mandatory output null. A negative callback status is invalid and
is represented as CALLBACK with an explanatory diagnostic. Native boundary
panics are caught and returned as INTERNAL. The binding selects its typed
exception from status, supplies the owned diagnostic, and reconstructs OSError
with the raw errno when present. No path, input, or diagnostic is logged.

Each invocation has a temporary error collector installed and removed by RAII.
`status::core` records the native error's Display string and any raw errno in
the nearest collector; it does no diagnostic allocation outside a collector.
Only a diagnostic whose status matches the callback's return is published.
Nested collectors remain independent, and success never republishes an earlier
error. This is not a last-error global.

Observer query returns a frozen snapshot with operation 0:

1. scalars `[compat_count, physical_count, capture_count, retained_bytes]`;
2. compatibility rows, then physical rows, each with five scalars
   `[algorithm, domain, calls, input_bytes, output_bytes]` in core sorted order;
3. one algorithm scalar per capture record in record order;
4. one blob per capture record, in the same order.

Query does not reset counters or capture and performs no primitive work. Its
copies are explicit snapshots owned by Response. `retained_bytes` includes
live capture buffers retained by unfinished accumulators as well as records.
The aggregate quota belongs to the detached capture owner and survives calls.

Core helpers `CounterScope::detached`, `CaptureScope::detached`, and
`with_observers` implement this lifetime without changing existing attached
scope APIs. `without_compatibility` suppresses compatibility primitive counts
and input capture for boundary deserialization while retaining actual provider
counts. The setting is nested and restored on unwind. Existing accumulator
buffers keep their original ownership and contents; suppression is intended
for fresh boundary validation, not arbitrary accumulator updates.
