Sigma Python binding
====================

This distribution contains the Python API and its native Sigma engine. It has
no fallback to the historical Python implementation. Import fails clearly if
the packaged library is missing or incompatible. `sigmahash` remains a Python
console entry point; the packaged worker is a native payload, not a replacement
for that entry point.

The current wheel target is `py3-none-linux_x86_64`. This is not a manylinux
compatibility claim. Other systems require their own builds and validation.
See `BUILDING.md` for explicit native preparation and source distribution builds.
Development artifact metadata preserves a dirty source state and does not
represent formal release acceptance.
