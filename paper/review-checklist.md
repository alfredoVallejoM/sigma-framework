# Research closure and external authorization checklist

This checklist follows [SIGMA-PAPER-PLAN.md](../docs/SIGMA-PAPER-PLAN.md) and
[plan.json](../experiments/plan.json). It does not certify a gate by its presence.
Record completion against the final source/plan hashes and supporting artifacts;
the [review log](../docs/sigma-paper-review.md) records work already reviewed.
S3 scientific results remain pending. A passing engineering fixture is not a
new experimental observation.

## S1 — specification, library and engineering

- [ ] Reconcile the three suites, 23 context fields, codecs, domain identifiers,
  state widths and output window with the independent reference and frozen corpus.
  Preserve byte-exact behaviour during API and package consolidation.
- [ ] Review M1–M10 in [SECURITY-ANALYSIS.md](../specification/SECURITY-ANALYSIS.md),
  including strict causal history, complete-state coalescence, fixed metadata,
  freshness/separation events, vector/fold limits and the fixed-context anchor
  reduction. State conditional assumptions separately from encoding facts.
- [ ] Record the final engineering gate: regression/property/differential/parser
  checks, source/backend equivalence, resource/cancellation tests, formatting,
  types, build and isolated installation/CLI. Verification must use the explicit
  expected context; syntax inspection does not authenticate a message.
- [ ] Check the normal wheel contains only `sigma`; the independent reference,
  experiment code, specification and paper belong in the separate reproducible
  research package. Check license, provenance, versions and artifact hashes.

## S2 — design, executors, inference and review

- [ ] Reconcile all six batteries and their exact identifiers/counts with the
  frozen plan. Check source/seed/phase identity, paired input recipes, independence
  of sampling units and all reuse dependencies. No historical campaign data or
  configuration may supply observations to this study.
- [ ] Test C/T/W/D/A/P executors and estimators with labelled development fixtures;
  preserve raw typed arrays, shape/byte order, recipes, hashes and terminal states.
  Check actual native transcript boundaries, not only message sizes.
- [ ] Review the nine primary contrasts, exact integer predicates, zero or
  impossible counts, strict TOST margins and zero variance. Check the complete
  Holm family, unavailable contrasts, grouped bootstrap, finite-domain survival,
  censoring and non-estimable medians. Derived pairs/bits are not replicates.
- [ ] Fix timing and workload-calibration rules before the pilot. Ordinary timings
  exclude heavy observers; instrumentation records actual calls and bytes.
  Check source/backend controls, managed process groups and CPU/cancellation of
  descendants. Freeze calibrated lots before confirmatory observations.
- [ ] Obtain a review by someone other than each implementation's author and
  close material defects in the monotonic review log. Do not treat this team
  review as an external cryptographic audit.

## S3 — bounded pilot, acquisition and evidence

- [ ] Require recorded S1/S2 gates before pilot/acquisition. Preflight host,
  capacity and scratch. Keep pilot and confirmatory seeds/data distinct; do not
  relaunch the historical STAT campaign.
- [ ] Retain the pilot observations and worst-case projections, including
  analysis/report cost and the required 25% margin. Respect the 20-minute pilot
  CPU ceiling, all phase limits, 480 CPU minutes total, 240 wall minutes total,
  four workers, 2GiB retained evidence and the preflighted scratch ceiling.
  If the design does not fit, stop before acquisition; a redesign needs an
  explicit decision rather than extra time or selective omissions.
- [ ] Account persistently for supervisor, workers, descendants, warmups,
  serialization and analysis, including resume. Test global stopping and cleanup;
  never reset a ledger or extend a deadline to make completion appear feasible.
- [ ] Audit the exact set of planned IDs and receipt/input/source identities.
  Reuse validated acquisitions; preserve errors, missing units, censoring, N/A,
  zero events and adverse results. A failed or partial acquisition is not PASS
  and is not evidence for the null hypothesis.
- [ ] Recompute estimands from retained raw observations with the declared
  independent units. Report effect sizes, coverage, achieved uncertainty and
  adjusted H1–H9 status, including unavailable results and model limitations.
- [ ] Generate seven figures and three tables from the same audited dataset,
  without new acquisition. Check numeric exports, units, legends, uncertainty,
  condition labels, missing coverage and evidence links. Have another reviewer
  reproduce representative estimates and outputs.

## S4 — manuscript and distributable artifacts

- [ ] Complete the ten manuscript sections only with evidence supported by the
  completed or explicitly delimited study. Keep results pending where evidence
  is absent. Distinguish state/window matches, full digest collisions, conditional
  models and concrete software observations; do not add security bits from
  branches or output length.
- [ ] Verify primary citations and their actual scope, novelty comparisons and
  every final claim against the evidence ledger. The [related-work record](../docs/paper-related-work.md)
  states reading limits; an abstract is not a checked proof of a stronger theorem.
- [ ] Independently review manuscript, claims, figures, specification correspondence
  and package contents. Record source/plan/data hashes, reproduction commands,
  checksums, license and provenance with the final artifacts. Internal scientific
  closure and engineering closure require separate evidence.

## External cryptographic review

Current status: **not reviewed externally**. No external audit is claimed or
commissioned by this checklist. Internal tests and agent cross-review do not
change that status. If such a review is later commissioned, retain the reviewer's
identity, date, exact scope and assumptions, findings, affected claims, resolution
commit/hash and reviewer disposition. Absence of a report means "not reviewed",
not "no findings". Do not make a production-security or audit claim from this
research package.

## External actions require a separate instruction

Preparing a reviewable package does not authorize publishing a paper, uploading
data, opening a PR, creating a release, merging or publishing to PyPI. Record a
separate explicit instruction identifying the external action, destination and
reviewed artifact before taking it. This checklist performs none of those actions.

For every closure finding, record a stable ID, evidence, severity, affected
source/claim, repair and independent disposition. Unresolved material defects
remain open; any accepted limitation must remain visible in the paper and status.
