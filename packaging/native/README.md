# Native third-party notices

Distribute `licenses/` with the Linux x86_64 `libsigma.so`, `libsigma.a`, `sigma`
and `sigma-worker` payloads. Keep the project's root `LICENSE` as well. The
notices conserve the original texts and do not change any component's license.

`licenses/NOTICE` describes scope and remaining platform-specific gaps.
`licenses/THIRD_PARTY_LICENSES.md` indexes exact versions, origins and text hashes;
`licenses/manifest.json` authenticates every copied text and the Cargo.lock.
The installed Rust standard-library copyright notice is retained in full.

The Python staging tool copies this bundle to `sigma/_licenses/`. Both the
wheel and source distribution retain it. Packaging checks require the complete
inventory, unchanged hashes, coverage of every Linux-selected dependency and,
when native sources are available, the matching Cargo.lock. The native payload
manifest anchors the license manifest hash. Audits additionally compare against
the independent stage when supplied.

Regenerate only after reviewing a dependency/toolchain change. Obtain the
Linux dependency tree using the shared `cargo-limited` launcher:

```sh
cargo-limited tree --locked --offline --workspace \
  --target x86_64-unknown-linux-gnu -e normal,build \
  --prefix none --format '{p} {l}' > /tmp/sigma-licenses-linux-tree.txt
python3 -I -B tools/rust_third_party_licenses.py \
  --registry "$CARGO_HOME/registry" \
  --toolchain "$RUSTUP_HOME/toolchains/1.99.0-x86_64-unknown-linux-gnu" \
  --tree /tmp/sigma-licenses-linux-tree.txt --output /tmp/sigma-new-licenses
```

The collector uses installed registry archives only. Each archive must match
Cargo.lock's checksum; installed license copies must match that archive. It
does not download, compile or extract source trees. Missing Linux notices stop
collection. Missing notices for excluded packages remain explicitly
`PENDIENTE`; this bundle does not establish coverage for other targets.

The collector refuses to overwrite an existing bundle. Review a new directory
before replacing the maintained bundle; preserve previously packaged receipts.
