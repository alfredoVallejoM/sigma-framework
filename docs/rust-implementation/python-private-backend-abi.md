# Private direct backend ABI 1.0

Status: implementation contract and tests prepared; no runtime acceptance yet.
This operation is conceptually response kind 500, separate from the pure
`sigma_py_v1_call` dispatcher. Its typed descriptor arrays have no u16 count cap.
Their byte size and address range are checked before borrowing or allocating.

```c
typedef struct {
    uint16_t position, algorithm, domain;
    sigma_py_bytes frame;
} sigma_py_task;
typedef struct { uint16_t position; sigma_py_bytes value; } sigma_py_result;
sigma_status sigma_py_v1_backend_execute(uint32_t kind, uint16_t workers,
    uint8_t canonical, const sigma_py_task *tasks, size_t ntasks,
    const sigma_py_result *results, size_t nresults, sigma_py_response **out);
```

The Rust descriptors use `repr(C)` and ctypes uses normal `Structure` alignment,
without `_pack_`. On the initial x86_64 target `frame`/`value` begin at offset 8
and both structures occupy 24 bytes. C padding is part of the descriptor layout,
never part of an algorithm transcript. Frames and values are borrowed only for
the call. Response ownership and copy/free use the existing private functions.

Kinds are 0 external returned values, 1 exact built-in serial, 2 exact native
threads, and 3 exact native processes. Serial/external require workers=0; native
parallel workers accept automatic 0 or 1..64. Only external accepts supplied
results, and it requires canonical=1. The caller runs its foreign backend first;
Rust treats those values as untrusted and recomputes/checks them through the
same `execute_deep_tasks` core entry point. User callback exceptions remain the
binding's original exceptions and causes.

`canonical=0` preserves direct execute semantics: an empty batch, arbitrary
u16 positions and repeated positions are permitted, output remains in input
order and observations are returned per result without merging. `canonical=1`
uses core validation of nonempty consecutive positions, complete unique results,
64-byte values and external value equality, with canonical observation merging.
No backend name can grant the built-in trust used by the native concrete types.

The immutable response operation is 500. Scalars begin with the result count.
Each row then contributes `(position, count_count, input_count)`, followed by
five scalars `(algorithm, domain, calls, input_bytes, output_bytes)` per count
and one algorithm scalar per oracle input. Blobs contribute each row's value
followed by its oracle input bytes, in the same row order. Canonical responses
have empty per-row metadata because core has already performed its merge.
The wrapper projects dataclasses; it does not calculate hashes, serialize frames,
or compare cryptographic values in Python.
