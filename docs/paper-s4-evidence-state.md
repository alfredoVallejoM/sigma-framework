# S4 predata evidence and remaining work

Record prepared on 14 December 2026 by `revision_cierre` for
[manuscript-s4-predata.md](../paper/manuscript-s4-predata.md). This is a new
record; it preserves the earlier manuscript, reviews and frozen sources.
Authority remains the complete [plan](SIGMA-PAPER-PLAN.md) and
[plan.json](../experiments/plan.json). This record does not amend the design,
authorize another run or mark S3/S4 complete.

## Evidence classes and current scope

| Class | Supported statement | Limit |
|---|---|---|
| Specification and scoped arguments | Canonical architecture, three suites and M1–M10 can be explained from the frozen specifications | No complete concrete security proof or external cryptographic audit |
| Engineering gate | The preserved integrated-gate JSON records 23 stages with return code zero | Tests/builds are not new scientific C acquisition or empirical security evidence |
| Pilot audit | A different reviewer verified the exact 301 completed pilot IDs, seeds, receipts, hashes and source bindings | Pilot geometry and seeds do not supply confirmatory estimates |
| Terminal resource snapshot | 301 completed attempts and one cancelled report fixture; CPU stop margin reached | The live ledger later includes operational report/custody work and is not the immutable terminal snapshot |
| Incomplete diagnostic projection | Conservative original projector reports violations; report cost is only a lower bound | Not an approved pilot projection, final duration or completed report-cost measurement |
| S4 draft | Theory, methods and limits have been written without acquiring data | Result sections, final figures/tables and independent final claim review remain unfinished |

The reviewer for this manuscript draft did not author the migrated core/API.
The reviewer did author parts of the reduced/statistical/resource/reporting
implementation; those components were reviewed by the other agents recorded
in [paper-internal-review.json](paper-internal-review.json). This draft is not
an independent certification of its author's own components or final article.
The separate [pilot review](paper-pilot-independent-review.md) is by
`library_surface`, distinct from the runner author. No external cryptographic
review is represented by these internal roles.

## Identity and evidence hashes

`PlanHash` is SHA-256 of the canonicalized JSON plan. It differs from SHA-256
of the file's literal bytes; both identities are listed deliberately.

| Object | SHA-256 or identity |
|---|---|
| Canonical PlanHash | `097dd358126f2b4c2db5f97b0e4d1773d7eb6783598af3e1abd73c7e718a2e1a` |
| Literal `experiments/plan.json` bytes | `051762573c3509d956764f6c5c6685a956a3c4d4c80cd3421ee86e7fc4fd150b` |
| Pilot manifest | `912795ac2195bdfcdd89f0b637149798e97a1fd7d7f45072f008b2ad560bfdc0` |
| Manifest source hash | `b1f2ca983ba72fdcdf5a125a7df13bfd6449a79a76527c066e99063ca8996263` |
| Terminal acquisition ledger, 302 attempts | `1731b8f485d2b9f4433322240963fa14e8815c6d9f30e3f69182225a60527f3f` |
| `pilot-outcome.json` | `79ebeadee9c724c4c2d2f23c230f06dc9e12a30aca1dfd98ef64ad18dec57703` |
| `pilot-report.log` | `2904f865168db1b5323aeaae74167ea13da831a186f82dbce19538a2e3abb949` |
| `calibration.json` | `4f72b8e7b7689f833b77607e2e4b751ff688f38b93de4d91879953ed044a7388` |
| `readiness.json` | `fffdb2e78e574d7a9f7bd730a78df8d9825e5ed9a7de3a06b2f0df9e335ef4f6` |
| Integrated engineering gate | `46c100ed271341f043625ee4520a11594323376226331f59020d67ed740d6085` |
| Terminal-pilot custody archive | `6d9f78135663474ff3d2de895f722f5a4906a011ef3f01c737af45a53ac4229b` |
| Updated `paper/references.bib` | `cab566433d6d1486c2584475195fa0c0c792f318b20aab7bdc8dd663ac77a4ad` |
| `docs/paper-statistical-references.md` | `9000b8e725edbdaa555eff922900c59ed889b2205519bb6a36ddacf3f1a4195c` |

The pilot manifest is at
`/tmp/sigma-paper-data/pilot/912795ac2195bdfcdd89f0b637149798e97a1fd7d7f45072f008b2ad560bfdc0/manifest.json`.
It has 4153 expanded blocks: the full matrix description, not 4153 completed
pilot or confirmatory blocks. The terminal ledger has a preserved copy at
`/tmp/sigma-paper-terminal-pilot-ledger.json`; all pilot costs in this record
refer to that cut, not subsequent operational entries in
`/tmp/sigma-paper-data/resource-ledger.json`.

Other JSON/log paths above are under `/tmp/sigma-paper-data`, except the
engineering gate at `/tmp/sigma-s1-s2-integrated-gate.json`. The pre-pilot
[internal review](paper-internal-review.json) is a historical cut: its
acquisition-not-started field does not supersede the later pilot state.

The custody receipt is
`/tmp/sigma-paper-data/custody/pilot-terminal-912795ac2195/custody.json`.
It records a 3,730,067-byte archive with 1233 inventory files and readback on
two devices: `/var/tmp/sigma-framework-resume-20261214/paper-custody/pilot-terminal-912795ac2195/evidence.tar.gz`
and `/home/alfred/Documentos/python/sigma-framework-r15-local-data/paper-custody/pilot-terminal-912795ac2195/evidence.tar.gz`.
The archive hash is in the table. The manuscript reviewer read the receipt;
independent archive readback was performed by the custody operator, rather
than repeated here. This receipt does not yet custody these new S4 files.

## Resource outcome and diagnostic interpretation

The terminal snapshot records a start at 2026-12-14 19:10:58.828194 UTC,
1199.146809 CPU seconds in pilot and 721.507795559 elapsed wall seconds. Its
pilot limit is 1200 CPU seconds; the 0.853191-second remainder is below the
one-second stop margin. Its `blocked_reason` is null at that cut; the explicit
last-attempt cancellation and `pilot-outcome.json` record the blocked outcome.
There is no need to assert an actual overrun to explain this stop.

The reporting fixture attempt has ID
`f97493125cbc5a9c02658ac2c74c0ee23a5ec3e5d875660a95dedf8b79355a88`,
status `cancelled`, return code `-15` and reason
`CPU limit/stop margin for pilot`. It consumed 19.539637 CPU seconds and
20.232628349 wall seconds. The 326-byte log contains only its command/cwd/phase
header. There is no per-stage timing or progress trace. Thus neither a
bootstrap bottleneck nor a full report cost greater than 35 CPU minutes has
been demonstrated. No scientific result follows from cancellation.

The diagnostic
`/tmp/sigma-paper-data/diagnostic-projection-incomplete-v3.json` applies the
original conservative projector to retained measurements. It records
`passed=false`, `scientific_acquisition_authorized=false`,
`report_fixture_completed=false` and `report_cost_is_lower_bound_only=true`.
Its violation labels are `pilot CPU`, `C CPU`, `D CPU`, `A CPU`, `P CPU`,
`total CPU` and `total serial wall`. The pilot label includes the required
25% reserve criterion; it must not be read as proof that the terminal pilot
exceeded its literal 1200-second cap. Because reporting is incomplete, the
diagnostic is not a full-duration estimate, even where numeric totals exist.
Its operational preparation is distinct from new scientific acquisition.

No `confirmatory/`, `active-confirmatory.json`, `pilot-projection.json` or final
report-fixture artifact existed at the terminal review. There is no valid
automatic continuation, reset, transfer of the cancelled pilot to another
phase or selection of another master seed. The preserved 301 valid pilot
blocks remain evidence and are not reacquired by this documentation task.

## S4 coverage and the work that depends on data

| S4 obligation | Available now | Remaining dependency |
|---|---|---|
| Introduction and prior-art positioning | Four questions, bounded prior-art comparison and six verified primary statistical references | Exhaustive originality is not claimed; reading scope and method applicability remain limited |
| Architecture and three constructions | Canonical P/H/state/window description and old-state update ordering | Final independent manuscript/spec correspondence check |
| M1–M10 | Scoped proof arguments, fixed-metadata conditions and sequential fresh-query bound | No complete security reduction; no quantitative concrete bad-event bounds |
| Methods | Full matrices, independent units, nine predicates, Holm, censoring, budget and missingness rules | No replacement of fixed factors, margins, sample sizes or seeds |
| Structural results | Finite-domain definitions and declared outcomes | Authorized full T/W/D evidence, all exact ID sets, estimates/intervals, nine primary statuses and audit |
| Computational results | Lifecycle, pairing, instrumentation and resource scopes | Authorized full A/P evidence and measured complete report cost |
| F1–F7 and data tables T1–T3 | Names, sources and reporting contract; normative architecture can be illustrated | No final observed figures/tables attached; data rendering and independent regeneration/claim audit pending |
| Discussion and conclusion | Logical properties, alternative explanations, scope and explicit blocked conclusion | No empirical superiority, cryptographic strength or broad performance conclusion is available |
| Distribution | Recorded engineering installation/build/CLI gate and reproduction guidance | Persistent final artifact inventory/readback and final package/source/claim correspondence review are separate tasks |

The paper can be delivered now as a labelled predata/construction-and-methods
draft with a blocked pilot record. This does not satisfy the original complete
S3/S4 empirical scope. Any later explicitly authorized scope change must
retain this distinction and the original evidence. No such decision is
implemented by this record.

## Bibliography limits

The nine cryptographic entries in [references.bib](../paper/references.bib) cover
wide internal states, multicollisions, robust combiners, metadata in iteration,
structured/XOF hashing, primitive definitions and proofs of sequential work.
[paper-related-work.md](paper-related-work.md) records the available reading
scope; several sources were checked through abstracts/metadata or particular
sections, not complete proofs. The draft transfers no theorem to Sigma from
those limited checks and makes no exhaustive novelty claim.

`library_validation` separately verified six primary statistical entries:
`clopper-pearson-1934`, `kaplan-meier-1958`, `holm-1979`, `field-welsh-2007`,
`schuirmann-1987` and `royston-parmar-2013`. Their verified metadata, accessible
reading scope and applicability limits are recorded in
[paper-statistical-references.md](paper-statistical-references.md). No invented
DOI was supplied for Holm; several other records were accessible through
metadata/abstracts rather than full proofs. The RMST source supports the
definition and discusses estimation; it does not certify Sigma's grouped
KM/bootstrap implementation. The missing bibliographic entries have therefore
been supplied, while model assumptions, finite-sample coverage and the study's
particular estimators still require their own justification. The manuscript
retains those limits. No acquisition or estimator source changed. This
manuscript task performed no web search; it read the separate verifier's
bibliography and scope record. The finite no-replacement survival formula is
derived from the declared finite sampling experiment, not a full-width attack
theorem.

## Cross-review and actions performed

Read-only review of [paper-reproduction.md](paper-reproduction.md) and
[paper-pilot-independent-review.md](paper-pilot-independent-review.md) found
their principal scope statements consistent with the preserved terminal
snapshot: exact pilot coverage, 301/1 terminal attempts, the sub-cap stop
margin, separate later operational ledger entries, unknown complete report
cost and absent confirmatory authorization. Their overhead discussion does
not claim a per-function profile or measured future optimization benefit.
The command examples are explicitly future reproduction instructions, not
permission to restart the exhausted campaign. No concrete contradictory
claim was reproduced in those two documents during this review.

This task read the complete S4 plan and relevant mathematical/reduced/reporting
contracts, the existing manuscript and bibliography, integrated-gate JSON,
pilot log/outcome/ledger and custody receipt, and the incomplete diagnostic.
It used file reads, JSON inspection and SHA-256 checks only. It did not import
the acquisition engines or runner, instantiate a resource ledger, create
process jobs, run tests, bootstrap, render figures, benchmark, acquire data or
touch a campaign process. It added only the two new S4 Markdown files. Frozen
`sigma/`, `experiments/`, `tests/`, prior manuscript and REPORTING were preserved.
Final text/source checks and custody of the new files are reported separately
to avoid a self-referential file hash in this record.
