# Private Python trajectory and streaming helpers

These functional adapters reuse the core evaluator's preparation, INIT, frame,
transition and sampling implementations. They do not create evaluated-result
provenance. The original Python modules remain available through the installed
native package; their orchestration calls Rust primitives and codecs.

`sigma_py_v1_trajectory_source(kind, context, public_source, private_source,
cancel, blobs, count, out)` accepts exactly one typed source. Kind1 returns the
prepared binding, operational SHA-256 identity, parameters, initial layout,
state and initial history. Kind2 consumes binding/identity/layout blobs and
returns INIT. Cancellation precedes source metadata and replay. Native value
decoding suppresses compatibility-only observations, while retaining actual
provider work in the physical ledger.

`sigma_py_v1_trajectory_step(kind, context, index, blobs, count, options, out)`
uses four immutable blobs. Kind1 projects typed Deep tasks; kind2 advances Wide;
kind3 advances Deep or DeepVector through the selected native/external backend.
Shared constructors validate frames and result vectors. Responses own their
bytes and use the existing info/scalar/copy/free protocol.

```c
Status sigma_py_v1_write_message(TranscriptHandle *writer, uint16_t tag,
    uint64_t expected, NextFn next, void *next_user,
    WriteFn observer, void *observer_user, Response **out);
```

The writer is exclusively leased through every synchronous callback. The NEXT
callback lends one block until its next invocation; Rust copies that block before
advancing. The Python adapter acquires the original source iterator only after
the field header is written, forwarding the caller's original chunk_size.
Thus a custom source can accept a size that a built-in source rejects, matching
the original private helper. No extra source.byte_length query occurs.

Python validates borrowed chunk type, emptiness and the requested size before
copying. The shared core helper checks total cardinality, streams operational
SHA-256, calls the optional observer, then writes each payload block. It never
materializes the complete message. Source and sink exceptions retain their
original Python identity; partial failures invalidate the transcript writer.

The placement cursor uses the same native field-record encoder as materialized
placement. The arbitrary-width sampler represents Python integer bounds as
big-endian bytes and preserves the original rejection threshold and cursor.
The Python parameter helper composes native transcript, ShakeReader and sampler
calls, preserving the original replaceable reader without a Python hash engine.

Development proof is tracked in the bridge build logs and installed-package
receipts. These notes do not declare phase acceptance or portability to hosts
that have not executed the native clients.
