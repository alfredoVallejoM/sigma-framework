# Native Python package, development validation

The immutable development package is in
`.sigma-runtime/rust/artifacts/python-packaging-20261225-4/`. Its receipt is
`python-package-validation.json` beside this note and is also copied to that
artifact directory. The wheel SHA256 is
`0f584d7b34966ef25e8ec1ec997bc532e66fe5a28e9fe4a8cb29e3d4139471ae`;
the sdist SHA256 is
`4e9da693beffc943ef744a5c8c97d7e0139fd978b91a07d04bbb2180ba0efd0a`.
The native build manifest and its dirty/development state are retained through
the payload manifest. The receipt's Git commit records the checkout at receipt
collection; the frozen source inventories and native build manifest identify
the actual staged and compiled inputs.

The wheel contains 43 new Python modules, `py.typed`, `libsigma.so`,
`sigma-worker`, metadata and the license. Its Python console entry point remains
`sigmahash = sigma.cli:main`. It contains no original Python engine, research
corpus, static archive or extra native CLI executable. The wheel is explicitly
`py3-none-linux_x86_64`; no manylinux or untested platform compatibility is
claimed. The source distribution contains those new Python sources and 93
frozen native build inputs. Native binaries are omitted from the sdist.

The PEP 517 backend uses installed setuptools/wheel and performs no native
compilation. It checks hashes before and after the build. A source-only wheel
build fails with an explicit missing-library message. Native compilation and
validation must happen separately under the approved resource guard; explicit
`record-native` and `prepare-native` commands then allow wheel construction.
The extracted sdist was checked against both inventories, prepared using the
preserved lib2 artifact and successfully rebuilt into another audited wheel.

Six stdlib tests passed for positive staging, rollback after a failed stage,
missing native artifacts, hash changes, platform headers, symlinks, exact wheel
inventory/RECORD, executable modes and sdist inventory. Installation validation
passed 18 commands across fresh uv environments on CPython 3.10.22 and 3.13.18.
Each interpreter ran the three frozen original KATs, a process-worker Deep KAT,
native counters/captures, a primitive crossing observation scopes, fragmented
SHAKE reads, ENOENT preservation and the Python CLI help with an empty PATH.
Fresh subprocesses rejected absent and corrupt packaged libraries. The library
was restored byte for byte before uninstall; both private environments ended
with Sigma absent. No existing user or system installation was replaced.

Earlier diagnostics remain preserved. Run1 exposed a wheel placement error
(`.data/purelib`) before the distribution class selected platform installation.
Run3 paired new trajectory signatures with lib1 and failed its first runtime
import. Run4 uses the matching lib2 snapshot; neither earlier package was
rewritten to conceal those failures.

This is functional development validation, not formal release acceptance.
Newer RawHash/Session work is outside this frozen snapshot. The complete
stdout/stderr, harness sources and checksums are retained with the artifact.

Packaging follows the [wheel specification](https://packaging.python.org/en/latest/specifications/binary-distribution-format/),
the [setuptools PEP 517 backend interface](https://setuptools.pypa.io/en/stable/build_meta.html)
and [uv's explicit environment selection](https://docs.astral.sh/uv/pip/environments/).
