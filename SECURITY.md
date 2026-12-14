# Security policy

Sigma-Wide, Sigma-Deep and Sigma-DeepVector are research constructions. They
have not completed an independent cryptographic audit and are not supported
for production security use. Passing conformance tests, internal reviews or
statistical experiments does not establish a security guarantee.

The public API preserves the existing canonical function and wire identifiers
of these three constructions. Renaming an API does not create a new algorithm.
An incompatible correction requires a new identifier and explicit specification;
existing evidence is never silently reinterpreted.

`verify_structure` and the CLI `inspect` command check syntax and consistency.
They do not authenticate a message. Full `verify` recomputes the digest and
requires the caller's expected context, including its suite. A digest that
verifies is consistent with those inputs; it is not proof of an earlier
execution, identity or trustworthiness of a sender.

Incremental input is replayed from bounded spooling storage. Checkpoints are
provisional. No claim is made of constant-memory hashing, constant-time
execution, memory-hardness, sequentiality, or additive security across branches.
Callers must select appropriate resource limits and cancellation policies.

Please report suspected issues privately to the maintainer. Include the commit
or package version, suite, a minimal reproducer, expected impact and whether the
issue concerns the specification, cryptography, parsing, resources or release
integrity. Do not include real secrets or third-party data.

The authoritative construction and scope are documented in
[SIGMA.md](specification/SIGMA.md) and
[SECURITY-ANALYSIS.md](specification/SECURITY-ANALYSIS.md). External review and
production security remain outside the claims of this research.
