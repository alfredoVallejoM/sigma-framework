# Sigma

**Input-bound multi-state hashing with historical feedback**

Research library and article under development on `paper/sigma`. See [the active plan](docs/SIGMA-PAPER-PLAN.md), [specification](specification/SIGMA.md) and [security analysis](specification/SECURITY-ANALYSIS.md). The canonical wire construction is preserved.

| Suite | Organisation |
|---|---|
| Sigma-Wide | Scalar history-feedback transition |
| Sigma-Deep | Four branches and scalar fold |
| Sigma-DeepVector | Four branches, full vector retained |

## Library

The library supports Python 3.10 and later and has no analysis dependencies. The recorded study environment uses Python 3.13.18; its exact environment is bound in the manifest. Install the source with `python -m pip install .`; install `requirements-paper.lock` in a separate environment to reproduce the engineering checks and study.

```python
from sigma import Context, Hasher, Suite, hash_bytes, hash_file, hash_reader, verify

context = Context.for_suite(Suite.WIDE, salt=b"example")
evidence = hash_bytes(b"message", context)
assert verify(b"message", evidence, expected_context=context)
encoded = evidence.to_bytes()

with Hasher(context) as hasher:
    hasher.update(b"mes")
    checkpoint = hasher.checkpoint()  # Provisional replay state, not final evidence.
    hasher.update(b"sage")
    assert hasher.finalize() == evidence
```

`hash_file(path, context)` snapshots its input. `hash_reader(reader, context)` spools its input; neither promises constant memory for the entire computation. `verify_structure` checks encoding and consistency; full `verify` recomputes the message binding and requires the expected context and suite before recomputation. Public inputs and evidence are strictly validated.

Backends for the two Deep suites are available from `sigma.backends`: `SerialDeepBranchBackend`, `ThreadDeepBranchBackend` and `ProcessDeepBranchBackend`. When choosing `ProcessDeepBranchBackend`, protect the entry point with `if __name__ == '__main__':`; it uses `spawn`, including on systems previously using `fork`. Pool creation is included in P8 measurements. Parallel execution of small jobs can cost more than serial execution; the study measures it.

Each Deep/DeepVector evaluation using a thread/process backend owns one lazy pool reused across its rounds and closed before returning. Serial execution uses no pool. Pools are not shared between hashes, including incremental checkpoints and finalization. Direct backend execution keeps its single-call lifetime.

```bash
sigmahash hash input.bin --suite wide --salt 6578616d706c65 --output evidence.bin
sigmahash inspect evidence.bin
sigmahash verify input.bin evidence.bin --suite wide --salt 6578616d706c65 --challenge '' --application-context ''
```

The CLI refuses to overwrite an existing output. Context fields are hex encoded; an empty expected field must still be passed explicitly. `inspect` does not authenticate a message. The independent standard-library reference is in `reference/sigma_reference.py`; the normal wheel contains only `sigma`.

## Current state

S1 and S2 pass the source-bound engineering gate: 689 tests and 23 stages, including static checks, codec fuzzing, package build and isolated wheel/CLI installation. The gate binds all 123 selected executable, test and normative inputs. See the [optimization review](docs/paper-performance-review.md) and [source review receipt](docs/paper-performance-internal-review.json).

The retained pilot completed its 301 measurement blocks, then stopped at its 20 CPU minute limit before the report cost fixture completed. Those observations and the earlier 637-test gate belong to source checkpoint `7f4e99e`. This `paper/sigma-performance` branch improves pool lifetime and disk accounting, completes gate source binding, and fixes the A2 cost bound for one or two continuations. It has acquired no pilot or confirmatory observations and preserves the original counters and limits. S3 remains blocked; no approved full-campaign projection exists. See the [independent pilot review](docs/paper-pilot-independent-review.md), [recorded evidence](docs/paper-pilot-status.json) and [pending budget decision](docs/paper-budget-decision.md).

Historical research and product branches remain at their original commits. Their observations are excluded from this study. Obsolete executors were retired from this branch after a file-by-file inventory; their sources remain in Git and the existing custody locations. The old STAT dispatcher remains held. No GitHub Actions run this study.

## Reproduction

Use one resource workspace throughout S3. Budgets persist across restarts: pilot 20 CPU minutes, all phases 480 CPU minutes, absolute wall 240 minutes, at most four workers, retained evidence 2 GiB and scratch 2 GiB. P and A1/A2 run without competing batteries. The pilot must project the full design with a 25% reserve before confirmatory acquisition. A failed gate preserves evidence and stops dispatch; it does not reduce samples or extend limits.

The commands below describe the gated protocol. They do not authorize a retry or a new workspace for the stopped pilot. Follow the [reproduction and custody guide](docs/paper-reproduction.md) for its recorded state.

```bash
python -m scripts.validate_project --report /absolute/path/engineering.json
python -m experiments.runner check --workspace /absolute/path/data --engineering-report /absolute/path/engineering.json --review docs/paper-performance-internal-review.json
python -m experiments.runner pilot --workspace /absolute/path/data
python -m experiments.runner check --workspace /absolute/path/data
python -m experiments.runner acquire --workspace /absolute/path/data
python -m experiments.runner report --workspace /absolute/path/data
```

The internal review receipt is written after independent integration review; it is required by `check` and cannot authorize publication. The retained pilot has different sources and cannot be resumed with this branch. Any continuation requires the separate budget and identity amendment described in the pending decision. `report` consumes persisted records and never acquires observations. An explicit dispatch limit leaves honest incomplete coverage and can be resumed with the same workspace and sources. Pilot and confirmatory seeds, calibrated lots, timing order and source/environment manifests are frozen separately. Reports retain missing, censored and non-estimable results; seven figures have CSV/JSON/SVG/PDF/300 dpi PNG outputs and three tables have CSV/JSON outputs.

## Scope

Experimental cryptographic research software. No production-readiness, numeric security-strength, constant-time, memory-hardness, VDF or proof-of-sequential-work claim. Review the [security policy](SECURITY.md) before considering use outside research. Publication, PyPI release and merge to `main` require separate authorization.
