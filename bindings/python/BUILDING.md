The PEP 517 backend uses setuptools and wheel. It never runs Cargo, a C compiler,
or a package installation. A wheel requires native artifacts prepared and tested
separately. There is no source fallback and no implicit toolchain download.

From the migration checkout, create an isolated, positive-inventory stage:

    python tools/rust_python_package.py stage --artifacts /absolute/native-build --output /outside/checkout/stage

Then use a PEP 517 frontend such as uv or pip against that stage. The wheel is
tagged `py3-none-linux_x86_64` and contains only the new sigma modules, the
validated shared library/worker payload, and package metadata/license.
`sigmahash` is generated from `sigma.cli:main`. No original Python engine,
research corpus, conformance package, or experiments package is distributed.

A source distribution contains the new Python modules and the native workspace
under `native_sources`, including Cargo.lock and the exact Rust toolchain file.
The core conformance example is a build-identity input and is included as Rust
source; research fixtures and their expectations are not included. To construct
native artifacts explicitly from an extracted source distribution, run the
approved resource guard yourself, for example:

    /path/to/cargo-limited build --locked --release --manifest-path native_sources/Cargo.toml -p sigma-ffi -p sigma-cli

After functional validation, record hashes and check the actual library's ABI
and package version explicitly, then prepare the payload:

    python _sigma_build.py record-native --artifacts native_sources/target/release
    python _sigma_build.py prepare-native --artifacts native_sources/target/release

`record-native` labels this source-distribution build as development and does
not invent a Git commit or formal acceptance. A build supplied by the release
engineering runner can instead provide its already authenticated manifest.

Now the PEP 517 frontend can build the wheel. The backend verifies recorded
hashes again and fails if a library/worker is missing or changed. Source-only
sdists intentionally omit native binaries; `pip install` without that explicit
preparation fails instead of starting an unguarded compiler. Build dependencies
are setuptools>=68 and wheel; there are no runtime Python dependencies.

The native manifest records source_commit, source_clean and formal_acceptance.
Development artifacts remain labeled as development in the installed payload.
Only tested host platforms may be advertised. Installation/rollback checks use
private environments and do not replace an existing user installation.
