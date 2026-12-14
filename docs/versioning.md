# Package and wire versions

The package version is `3.0.0a1`, recorded in `pyproject.toml` and
`sigma/version.py`. This is a research prerelease, not a production security
guarantee. The scientific names are Sigma-Wide, Sigma-Deep and Sigma-DeepVector.

Package version, wire record version and suite identifier are independent:

| Dimension | Value |
|---|---|
| Python package | `3.0.0a1` |
| Canonical context, digest and evidence record version | `3` |
| Sigma-Wide suite ID | `0x0321` |
| Sigma-Deep suite ID | `0x0323` |
| Sigma-DeepVector suite ID | `0x0324` |
| Explicit audit evidence ID (not a hash suite) | `0x0302` |

These IDs, magic values, domains and canonical bytes are preserved from the
existing implementation. The API renaming does not change the mathematical
function. A change to canonical bytes, domains or semantics requires an explicit
design decision and a new suite identifier; an old ID must not be reinterpreted.

The normal wheel contains only `sigma`, including the `sigmahash` CLI. It has no
third-party runtime dependencies. The source distribution builds the same
library. References, experiments, specifications, paper and reproduction tools
belong to the separate reproducible research source/evidence package.

Checksums and release metadata describe the actual artifacts and source state.
`scripts/release_artifacts.py --require-clean-tag` enforces a clean checkout at
an exact tag for a publishable release. A local validation build is not a release.
Publishing to PyPI, creating a release, or merging into `main` requires separate
authorization. No package or wire version implies external cryptographic review.
