# Independent review of the performance optimization

Status: no material finding remains in the reviewed optimization. The targeted
checks and final engineering gate v2 passed: 23 stages, including 689 tests and
123 source bindings. The original 674-test gate v1 is retained with its narrower
historical scope below. This is not a successful pilot or authorization to start
acquisition.

## Scope and separation of duties

Reviewer: `library_validation`, independent of the pool author
`library_surface` and resource-scan author `revision_cierre`. Review date:
2026-12-14. The review used the isolated `paper/sigma-performance` worktree,
based on `7f4e99ed06ad5a5f8c8fd3bc00ede8edb27e13f4`. The reviewer read the
change, surrounding callers, instrumentation and fixtures; test/profile execution
was coordinated by the root agent under the existing `report` ledger phase.
The reviewer did not execute a pilot, acquisition, test or profile.

The change gives each canonical Deep/DeepVector evaluation using a built-in
thread/process backend one lazy executor, reused across its transitions and
closed before return. Serial execution creates none. Direct backend execution
keeps its single-call lifetime. The disk scan still traverses the whole workspace
on each sample, but checks entries through open parent directory descriptors
instead of repeatedly checking every ancestor of every entry.

The mathematical transitions, suite wire formats, public API, experimental
matrix, statistical estimators, limits, polling interval, checkpoint/fsync policy
and retry rules are unchanged by this diff. Engineering source binding and the
A2 resource-projection bound were corrected before the final gate. Historical
pilot records remain observations of the original source. No new pilot or
confirmatory observations were acquired. This review document is excluded from
the engineering source freeze.

## Review findings and disposition

| Finding | Disposition |
| --- | --- |
| The first `fwalk` draft propagated a child-directory `FileNotFoundError` when legitimate scratch cleanup raced descent, turning cleanup into a false resource block. | Corrected: only this child disappearance is tolerated. Other scan errors propagate, and the workspace root is checked before/after traversal. A deterministic fixture removes a listed temporary directory before descent; another checks disappearance of the root. |
| The P8 lifecycle metric and protocol still described an executor per transition. | Corrected in the metric, protocol and README. They describe the new per-hash lifetime, serial execution without a pool, startup/shutdown inside timed lot iterations, and warmup CPU outside lot timing but inside budget accounting. The retained pilot is explicitly attributed to the previous source. |
| The engineering gate exercised research code but omitted `experiments` and part of the normative contract from its pre/post source hashes; readiness accepted a partial source mapping. | Corrected: `engineering_sources()` unions the canonical `source_manifest()` with all checked Python files and active scripts. `_gate_sources()` now requires equality with that complete current mapping. Omissions or changed research sources are rejected even with an updated independent review. Gate v2 binds all 123 selected inputs, including the 71 canonical contract inputs. |
| A2 continuation summaries omitted their already derived `t/k`; the resource projection scaled depth without covering a possible change from one to two continuations. | Corrected: `t/k` metadata is retained after the timing snapshot, without recomputation. For a valid row with `n` executed continuations, the existing conservative depth factor is multiplied by `2/n`; missing or malformed metadata uses factor 70. Whole invalid rows are excluded from the depth minimum. This changes a resource bound, not the experimental selection or a statistical estimator. |
| A cell's reported `operation_factor` was the last row's factor when rows used different factors, although cost calculations already used the largest estimated cost. | Corrected: the reported field is the maximum applied factor in the group. CPU/wall estimates remain unchanged; an order-reversal fixture checks identical cells and preserves the row-specific cost calculation. |

A structural example explains the A2 cardinality fix without introducing a
measurement: a pilot row selecting candidate zero at depth 6 has one
continuation; depth scaling by `35/6` alone covers 35 units of linear transition
work. A future valid row can require a baseline at depth 35 and the first cheap
candidate at depth 6, totaling 41 units. The `2/n` bound covers the additional
continuation. Metadata is accepted only as a list/tuple of length one or two
whose entries are integers (excluding booleans) in 3..35; an absent, mixed or
otherwise malformed row keeps the conservative fallback. No old observation is
rewritten to supply this metadata.

No additional material defect was found in the final reread. In particular:

- The round-loop body is unchanged apart from its enclosing executor scope.
  Full-trace and window-only paths use the same transitions. Pool shutdown
  precedes return, so child CPU remains available to the existing per-hash
  measurement. Incremental checkpoint/finalize replays own separate lifetimes.
- Task order, primitive counters and captured oracle inputs retain their existing
  merge path. Exact-type trust for built-in backends and canonical recomputation
  for custom/subclass results are unchanged.
- Session reuse requires the same backend object, process and thread, and an
  open session. Nested evaluations restore the outer context. Copied concurrent
  or expired contexts cannot borrow its pool. Failure and cancellation leave
  through `finally`; shutdown waits for active finite tasks. Process execution
  retains `spawn` and its documented importable-entry-point/`__main__` contract.
- The scan checks files and directories without following symlinks, rejects
  nonregular members, counts apparent file sizes including sparse files, and
  separates scratch by its first relative path component. It does not cache
  sizes. Permission errors remain blocking. No worker-cap, ownership, terminal
  ledger state or crash-recovery/reset rule was relaxed.

## Executed engineering evidence

The following artifacts were read directly after root-coordinated execution.
They are engineering fixtures, not scientific observations.

| Artifact under `/tmp/sigma-paper-data/engineering-checks/` | Evidence |
| --- | --- |
| `backend-scopes-v1.xml` and `.log` | 129 passed, no failures/errors/skips; pytest log reports 6.99 s. Includes the 28 new pool-lifecycle cases and existing backend/instrumentation/I/O/numerical/performance checks. |
| `resources-optimized-v1.xml` and `.log` | 24 passed, no failures/errors/skips; JUnit suite time 1.413 s, pytest log elapsed 1.58 s. Includes nine added scan cases. |
| `disk-traversal-comparison-v1.json` | Ten alternating scans per implementation on a tree with 1,576 entries before and after: original 0.933129506 CPU s total, optimized 0.208867773 CPU s total, approximately 4.47 times less traversal CPU in this check. |
| `performance-integrated-gate-v1.json` and `.log` | `passed=true`, all 23 stage return codes zero; pytest log reports 674 passed in 182.08 s. The report hashes 100 selected source files and explicitly sets scientific acquisition authorization to false. |
| `gate-and-a2-regressions-v3.xml` and `.log` | 58 passed, no failures/errors/skips; JUnit suite time 1.235 s, pytest log elapsed 1.46 s. Covers source binding, A2 metadata/cardinality and reporting-order regressions. |
| `performance-integrated-gate-v2.json` and `.log` | Final gate: `passed=true`, all 23 stage return codes zero; pytest log reports 689 passed in 195.84 s. Its 123 source hashes all match the reviewed files, including all 71 canonical source-manifest entries. Scientific acquisition authorization is false. The report is also preserved at `docs/paper-evidence/performance-engineering-gate.json`. |

The complete gate includes format/lint/type checks, compilation, plan arithmetic,
frozen-corpus comparison, coverage, 10,000 mutation-fuzz iterations per codec,
package builds, research/release metadata, isolated wheel/API installation and
hash/inspect/verify CLI checks for all three suites. Reported coverage is
98.4649% for core formats, 93.7831% for history feedback and 94.1176% for release
tooling (88.9171% overall observed in v2).

The disk comparison measures only the current metadata traversal. It does not
measure the original pilot geometry, executor speedup or full-campaign cost.
The final byte counts differ by two bytes while the supervised ledger can be
written; this profile is not an immutable-tree byte-equality test. Exact byte
counting is covered separately by deterministic fixtures. No campaign
feasibility or recoverable pilot budget follows from the traversal ratio.

Evidence SHA-256:

```text
fe5ed4b70c16622f5b84dd87c5cf32ab967d222b1bf089c635c016455e5856c7  backend-scopes-v1.xml
0f4cf2609f3aae44d49ffcc0cf17847c4d1198403eadabc663ecb36c56e815dc  resources-optimized-v1.xml
e7024306bea73de5282743ead15a5bdeef39460e5a572a35fe1d7336c15eda08  disk-traversal-comparison-v1.json
33c1154450f3ea3c5d9e8da89680e30f149d04ae20b6c75b59b34d85f8978af5  performance-integrated-gate-v1.json
0806a69e9c8f2218e3fd681d66a42030c6947f0b4375648572c0dc4332ae514d  gate-and-a2-regressions-v3.xml
6b6ba4fcc776a9f77f30c81240faf63edd0501cc2e755a3ad16e5d21b81756ab  gate-and-a2-regressions-v3.log
f9c8eb9269b4c7ffa07f284ed4f40e39a31d613360d3c21a5909abb024650791  performance-integrated-gate-v2.json
```

## Reviewed source identity and gate scope

SHA-256 of the final reviewed changes after formatting and description updates:

```text
4e6087856d580fc203335ebf77912e73f04bdfc3fba13a73e8b69427939b1f18  sigma/backends/branches.py
db7926568145a31af96c493e253aeb9c37372f5450f075dc1ca7cc07cac50367  sigma/rounds/trajectory.py
0e7229292f5d5eab9ee21176160a88aefd82a9c68df30900fcefa66c3bc4b174  experiments/resources.py
d4abe0260861e04d825af3fefc56db2c019d79023931394d03596e9ee9985704  experiments/performance.py
7190352a3190a8283db20c0700035c299bbbcb02316f5886fc0b74291d734bc8  docs/paper-performance-adaptivity-protocol.md
56cf1804f228499bc263d8866b7805e1f0e82e78c494f041d771fb0bb6468263  README.md
2f3137e36c87d48de5de62afd8c03436c44e77476cbf2c5263583462aa21af61  tests/unit/test_backends.py
6e008943b198532ae1f39230f76ccef18849ecb12cd45de223b9c0360eb56ea5  tests/unit/test_paper_resources.py
0ea2f967b2bf4021010a04939d46c41773d0530b27d6995f83d91e3991ce0197  experiments/adaptivity.py
64a12e2efc4cda4817f7a04fc7489bc62d12b452e11269a9c03ae27defed035c  experiments/runner.py
2c8371c9b38304f00edd6cc58bcfc90dd2072173373439d27992bd75403928f9  scripts/validate_project.py
293839ed0876a23d85ce2c879637636ad309dccf244966ec25cb121fc7356e9f  tests/unit/test_paper_adaptivity.py
726bb703f29e85b02c2fa2b6a4d4bdcee626eddc08046e80fc0b77f130ec9393  tests/unit/test_paper_campaign.py
4e48eb82fd3d2a1e75d774e457950af742852d40e0e072de586d9dbcae39a099  tests/unit/test_engineering_sources.py
```

The first gate remains an authentic historical result for its 100-file selection
and 674 tests; its pre/post selection omitted `experiments`. Separate hash reads
had confirmed the then-changed research modules before/after v1, but that did not
repair the general validator contract. The gap was corrected in source and
covered by new fixtures before v2. V1 does not certify those later corrections.

The final v2 mapping is the union of the canonical scientific/normative manifest
and every checked Python input under `sigma`, `reference`, `tests`, `experiments`
and the active scripts. All 123 report entries matched current files on reread;
all 71 canonical entries are included with equal hashes. The canonical manifest
hash is `cba364fe75e5d0b238a17d603a13160c804b4738ed9c169cea6c900b9a119a00`.
The separate receipt is `docs/paper-performance-internal-review.json`. Neither
the 123-entry mapping nor the 71-entry manifest is a hash of every repository
artifact; later editorial documents are separate from that contract.

The original pilot remains terminal at its existing limit. This review does not
reset or enlarge that budget, approve a replacement pilot, amend the design, or
establish that a confirmatory campaign fits the remaining resources. Those
decisions require their separate authorized record.
