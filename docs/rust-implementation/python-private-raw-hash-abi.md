# Raw provider compatibility

This private ABI restores `sigma.crypto.primitives._new_hash(algorithm) -> Any`.
It is separate from the public 43-function C ABI. It uses the same fixed
RustCrypto provider states as `HashAccumulator`; the state is cloned for
`digest()` and `copy()`. It retains no message transcript. SHAKE snapshots start
at output offset zero on every call and do not consume the provider.

| Symbol | Arguments | Output |
| --- | --- | --- |
| `sigma_py_v1_raw_new` | `uint16_t algorithm, RawHashHandle **out` | New provider |
| `sigma_py_v1_raw_update` | `RawHashHandle *, const uint8_t *, size_t` | No retained input pointer |
| `sigma_py_v1_raw_digest` | `const RawHashHandle *, size_t length, Response **out` | One owned output blob |
| `sigma_py_v1_raw_copy` | `const RawHashHandle *, RawHashHandle **out` | Independent provider snapshot |
| `sigma_py_v1_raw_free` | `RawHashHandle *` | Null-safe ownership return |

`algorithm` is one of the four original AlgorithmId values. Fixed-width
providers require length 64. SHAKE accepts any output length whose allocation
fits, using checked `try_reserve_exact`; this raw factory does not inherit the
1 MiB consuming `ShakeReader` cache policy. Every fallible output is cleared
before validation. Mutable handles reject reentry and are leased exclusively by
Python `Owner('raw_hash', ...)`. No callbacks or pointers into the provider are
published; no observer owner is retained.

The Python adapter provides `update`, `digest`, `hexdigest`, `copy`, and read-only
`name`, `block_size`, and `digest_size` metadata. SHAKE takes its length argument;
the fixed providers take none. Contiguous buffer inputs are copied only for the
duration of `update`. BLAKE2 retains the original fixed 64-byte default and
provider size constants. No `hashlib` provider or Python fallback is used.

This factory has **no DomainId and adds no Sigma prefix**. As in the original
factory, its direct work is outside both ledgers of domain-labelled Sigma
operations and outside oracle-input capture. Inventing a domain would falsely
attribute raw provider work. `HashAccumulator` and `ShakeReader` continue to
record their normal domain-labelled physical and compatible operations. Raw
calls therefore must not be used to claim complete process-wide provider
accounting; the physical ledger covers instrumented Sigma operations.

The Rust and Python regressions use the 132 complete `hash` rows already frozen
in `crates/sigma-core/tests/fixtures/primitives-base.tsv`. Each expected output
comes from the original Python provider. The test supplies the existing domain
prefix as ordinary raw input, followed by the frozen message. It checks every
algorithm, fragmented updates, repeated snapshots, independent copies, SHAKE
prefix lengths, and absence of Sigma observations. No expected output is
regenerated from the candidate. Additional FFI tests cover output initialization,
bad algorithm/width/input descriptors, and provider ownership after a copy.
