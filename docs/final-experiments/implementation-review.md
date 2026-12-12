# Implementation and calibration review

Status: implementation and calibration reviewed; confirmatory acquisition has not started. This record does not replace the final review of scientific data or external R16 review.

The supplemental runner was implemented by agent `nucleo_experimentos` and independently inspected by agent `runner_campanas`. The coordinator integrated analysis and controller changes. The independent recheck approved runner SHA-256 `3d9aecccff5a1d3b733c30c47b129c84a32ac52b693a77a7295c8b765960e904` after the following reproduced defects were fixed:

| Defect | Resolution and regression |
|---|---|
| Resealed records could carry inconsistent attack/cell/replicate identities, receipt metadata or empty D1 metrics. | Strict field types and identities, exact receipt schema/path, hashes of parsed bytes, phase-specific success requirements and consistent 256-bit D1 distance. Validation runs before resume and in audit. |
| B8 cache identities and repeated selected candidates were not independently bound. | Cache schema, namespace, code/config/suite/size, complete strata and globally distinct bounded indices are validated. A logical digest excludes timing. Audit binds each record to the exact stratum/replicate candidate without creating a cache. |
| Resuming could append measurements under a stale host/storage snapshot. | Acquisition compares current host/CPU/ISA/OS/Python/OpenSSL/affinity/storage/code/lock invariants. Audit on a verified copy remains possible. |

The supplemental author ran 105 focused tests; the independent reviewer reran 27 relevant regressions. The coordinator ran 1,187 repository tests excluding that file and the complete 105-test supplemental file: **1,292 passed, one skipped**. The skip is the historical v2.2 release gate whose ignored release artifacts are not available locally. Ruff, formatting of 365 files and mypy over 298 source files passed. Existing multiprocessing fork deprecation warnings remain.

The analysis review also corrected lost nested C1 checks, discarded primitive maps and ambiguous file-versus-canonical manifest hashes. Fifteen-figure rendering has a deterministic SVG regression. Copying an R15 dataset preserves its analysis seed identity. The real loader validated all 143,552 recovered internal records using approximately 349 MiB peak RSS. Final R15 merging now retains and checks the STAT sidecars and both battery logs.

The historical integrity surface no longer presents a global TMTO frontier or binomial intervals that count internal HIST-01 trials as independent samples. Full replicate-level inference is in `final_analysis.py`; historical observed-maximum RMST remains explicitly descriptive.

The non-confirmatory functional/calibration pilot completed 121/121 records with verified integrity, and the separately identified large-input pilot completed 7/7 records including 1 GiB inputs. The largest sampled aggregate RSS was 464,822,272 bytes; the slowest measured operation was 51.694 seconds (case preparation/warmup excluded). These are one-observation pilot measurements, not confirmatory estimates. The 36 control calibrations are now frozen, retaining all 88,864 planned cases and the existing limits. The focused 105-test suite passed after making its negative calibration fixture explicitly empty.

The different internal reviewer rechecked all 36 calibration values against their raw pilot records, all 121 functional and seven stress receipts/hashes/ledgers, namespaces/seeds and the complete 88,864 unique RunKeys. The calibrated configuration canonical SHA-256 is `ed8c0158950d3ec4be6b731d77439dbb65f9aa70592cdd18f27acd0ec0a07cb9`. Both completed pilots have identical read-back verified copies on sdb1 and sda2: 411 files, 715,876 bytes; inventory SHA-256 `505eeab64886b8b5e132d9ac1b35e86db3033201c7553f4c5210001c1c8a38b2`, custody report SHA-256 `268204bc8d286f6cd8922602973bf4fb59837d28d4c88c6b549809ee6428620b`.

Remaining gates: frozen source/wheel/config/analysis identities, acquisition and terminal coverage, complete evidence-bound analysis, manuscript results and a separate reviewer checking samples and regenerated scientific outputs. The STAT compute-scope question remains open after calibration projected approximately 22 days with four workers; the projection is not a full-run measurement. One standard battery smoke completed, while the broken-control smoke was interrupted and is not classified as complete.

All reviews above are automated internal engineering reviews, not independent human cryptanalysis or security certification.
