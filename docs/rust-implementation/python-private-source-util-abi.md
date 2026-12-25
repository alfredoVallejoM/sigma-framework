# Private Python file helper ABI

These helpers restore the original private Python functions without Python
hashing, copying or spooling. Runtime acceptance awaits the coordinated build.
They supplement, and do not modify, the public C ABI.

```c
Status sigma_py_v1_source_fingerprint(const NativeSourceHandle *, Response **out);
Status sigma_py_v1_path_content_digest(uint32_t encoding, const uint8_t *path,
                                    size_t length, uint64_t expected,
                                    int32_t outside, Response **out);
Status sigma_py_v1_file_snapshot_new(uint32_t encoding, const uint8_t *path,
                                  size_t length, const CancelHandle *,
                                  FileSnapshotHandle **out);
Status sigma_py_v1_file_snapshot_path(const FileSnapshotHandle *, Response **out);
void sigma_py_v1_file_snapshot_free(FileSnapshotHandle *);
```

All outputs initialize before work. Response ownership follows the existing
immutable info/copy/free protocol. Source handles and descriptor bytes remain
leased through calls; snapshots own their temporary directory and file.

`source_fingerprint` projects only the metadata captured during construction,
with no filesystem operation. Its blobs are decimal signed integer values in
the original platform order: POSIX device, inode, size, mtime_ns, ctime_ns;
Windows size, mtime_ns. Python retains these values so `_require_initial_stat`
continues to compare an existing stat_result even after close. Mmap construction
retains the original StableFileSource fingerprint instead of discarding it.

`path_content_digest` streams operational SHA-256 with the exact-size guard.
It does not produce Sigma primitive observations. The integer helper accepts
the full Python int range: outside=-1 denotes any negative expectation,
outside=1 denotes any expectation above u64::MAX, outside=0 uses expected.
These groups have identical comparisons for every possible u64 source length.
Length changes are CHANGED. Open/read errors remain IO so Python preserves the
OSError as the cause of the original SourceChangedError.

`file_snapshot_new` creates a real private `sigma-file-snapshot-*/input.bin`
after two stable replays. Both named and anonymous snapshots reuse the same
native copy-and-consistency routine; there is no intermediate spool/copy.
The path response has scalar encoding (1=native POSIX bytes, 2=UTF-16LE) and
one path blob. Free removes the file and directory on success, error or unwind.
The Python context manager yields a real Path and retains this owner through
the entire user context. The caller must not race external path mutation with
this owner, exactly as with the original private helper.

Deferred ctypes entries for the next matching library:

```python
'source_fingerprint': (I32, [H, P(H)]),
'path_content_digest': (I32, [U32, P(U8), Z, U64, I32, P(H)]),
'file_snapshot_new': (I32, [U32, P(U8), Z, H, P(H)]),
'file_snapshot_path': (I32, [H, P(H)]),
'file_snapshot_free': (None, [H]),
```


## Paused Python source replays

The private Python source adapter preserves the frozen implementation's replay
behavior. Bytes, stable files and mappings retain an independent cursor per
iterator while preparation and evaluation share immutable source-owner leases.
Python spool iterators share the original seek cursor: a nested replay or snapshot
can move it, and each iterator checks its consumed total at EOF. Extra chunks are
returned before the EOF error, using the original incremental-specific message.
An incremental snapshot uses the default temporary directory, as the original
constructor does, and restores the source cursor to EOF even on copy failure.

This path borrows spool storage only during a pull or snapshot copy. The native
source owner and active cursor guards keep the storage allocation alive. Updates,
finalization and close retain their existing owner checks. Rust CanonicalSource
and public C source operations continue using their exclusive replay lease.
The shared cursor helper does not change canonical bytes or provider algorithms.
