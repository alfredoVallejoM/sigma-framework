# Sigma: Wide Input Commitments and Round-Separated Multi-State Hash Iteration

Working manuscript — Sigma v2.2 alpha, 2026-09-03.

> **Evidence status:** F5 removed all historical result data and figures. The
> results section is intentionally empty until F7 produces the single frozen,
> preregistered v2.2 confirmatory dataset. This draft is not an independent
> cryptographic review.

## Abstract

We describe Sigma v2.2, an experimental framework separating a canonical wide
input commitment from an anchor-reinjected sequence of hash transitions and a
digest containing consecutive states. Its engineering contribution is a strict
byte-level specification shared by streaming, tree and parallel backends. Its
analytical contribution is a conditional random-oracle account of
non-coalescence and multi-state collision bounds: unequal anchors make the next
queries distinct after a state collision, while an ordinary chain repeats the
same query. This neither proves sequential work nor overcomes the effective
strength of the anchor. The repository supplies a reference implementation,
independent consumer, normative conformance corpus, local validation gate and
transactional experiment harness. Twenty development pilots validated the
runners and dimensioned a review-ready preregistration, but their measurements
are excluded from the article. Confirmatory evidence and independent
cryptanalysis remain open.

## 1. Scope and contribution

Iterated hashing mixes quantities that must remain distinct: honest work,
adaptive depth, physical state width, output length and source entropy.
Repetition does not create password entropy, memory hardness, authentication or
a succinct proof of prior work. Likewise, retaining multiple branch roots can
support a conservative combiner argument, while deterministically derived
connections receive no automatic additive security credit.

Sigma v2.2 is therefore an **input-bound, round-separated iterated hash
combiner with a multi-state trajectory commitment**. It follows four rules:

1. every suite parameter is canonical and authenticated;
2. the anchor retains standard branch roots;
3. every transition injects the full anchor, context and round index;
4. the digest publishes complete consecutive states in a self-describing wire.

The work contributes versioned codecs; StreamWide, CrossWide and TreeWide
anchors; WideOnce, Deep and DeepVector rounds; backend-invariant execution;
explicit conditional arguments TH-01–TH-08; and a data-first experiment
pipeline. It claims neither production readiness, post-quantum security,
constant-time execution, ASIC resistance nor a proof of sequential work.

## 2. Threat models

The collision adversary chooses distinct canonical `(context,message)` pairs.
A target adversary receives a digest target. A conformance adversary searches
for an adapter, partition or schedule that changes an intermediate or output for
the same bytes and suite. Reduced experiments use small deterministic random
oracles; formal transition arguments use ideal random oracles. Concrete hash
functions retain their standard collision/preimage assumptions and are not
treated as proven independent oracles.

Low-entropy input remains enumerable. The optional composition runs Argon2id
before Sigma and attributes memory hardness only to Argon2id. Sigma can add
context binding and deterministic per-guess work, not entropy.

## 3. Construction

For encoded context `C`, complete anchor evidence `A`, state function `F`,
target round `t` and number of states `k`:

```text
S_0     = F(DST_init  || Enc(C,A))
S_(i+1) = F(DST_round || Enc(C,i,A,S_i))
D_(t,k) = Enc(C,S_t,...,S_(t+k-1)).
```

`SigmaContextV2` is a strict TLV record covering suite, anchor, round/output
profiles, `t`, `k`, ordered branch IDs, tree leaf size, salt, challenge and
application context. Unknown, reordered, duplicate, missing, truncated and
trailing fields are rejected. Scheduling choices are deliberately absent.

StreamWide frames the same message into every registered branch and retains
the roots. CrossWide retains roots and adds connections over their full vector;
these connections are diffusion structure, not independent security bits.
TreeWide uses fixed 65,536-byte leaves and canonical range/height/length node
framing, retaining an O(log N) frontier without duplicating odd nodes.

Deep evaluates every branch at each level and folds the vector with SHA3-512.
DeepVector retains the complete ordered component vector and makes every next
component consume the previous vector. Branches within a level may run in
parallel; levels remain adaptive. Full verification recomputes the message,
anchor and trajectory. Adjacent verification proves one transition only.

## 4. Security analysis boundary

The full games, reductions and assumptions are in
[`security-analysis.md`](../specification/security-analysis.md).

- TH-01 establishes injective accepted encodings and deterministic backend
  conformance.
- TH-02 reduces retained-root anchor collision to the branch assumptions.
- TH-03 establishes distinct successor queries under unequal anchors.
- TH-04 bounds segment collisions by anchor advantage plus a conditional
  random-oracle term and explicit non-ideal error.
- TH-05 treats second preimage separately from collision.
- TH-06 treats target preimage and multi-target factors separately and caps
  claims by source entropy.
- TH-07 describes evaluator work/span without a universal sequentiality bound.
- TH-08 separates Ed25519 attestation, full recomputation and one-edge checking.

Physical retained width never substitutes for an assumed collision/preimage
strength. Multiple standardized hash names, and distinct domains of one
primitive, are not automatically independent.

## 5. Implementation

Six active presets bind distinct suite IDs: reference StreamWide, Lightweight,
Simultaneous TreeWide, Paranoid Wide, Paranoid Deep and Paranoid DeepVector.
Their names describe profiles rather than grades. RealTime is incremental
execution over Lightweight, not a separate construction.

The serial implementation is normative. Tree multiprocessing hashes canonical
leaves in bounded batches and reduces them identically; Deep threads normalize
completion order before framing. File APIs check one coherent snapshot and the
multiprocess route shares one private immutable copy. `ResourcePolicy`
separates canonical wire validity from local acceptance limits.

The v2.2 PoW profile binds challenge, suite, depth, states and predicate, but is
neither cheap nor succinct and leaves nonces parallelizable. The KDF API keeps
the derived key non-serializable and exposes a separate public password record.
Signed commitments use standard Ed25519 and distinguish attestation from full
trajectory verification.

## 6. Experimental method

Each experiment uses a closed versioned JSON schema and public master seed.
Labelled SHA-256 derivation produces independent child seeds. A transactional
scheduler writes raw compressed observations, summary, canonical config,
per-task result/integrity/log files and a manifest binding commit/tag, wheel
hash/metadata, real import path, command, runtime, dependencies and host.
Retries archive failed attempts; right-censoring, timeout, error and success are
separate states.

Development pilots cover conformance (EXP-01), reduced collision/persistence
models (02–04), structure/diffusion/distribution (05–08), work/performance/
memory (06,09,10), bounded applications/faults (11,12,14) and offensive reduced
models/domain audit (17–21). They establish feasibility only. The exact
hypotheses, matrices, exclusions, censoring, analyses, outputs and resource
rules are fixed in
[`preregistration-v2-2.md`](../experiments/preregistration-v2-2.md).

The confirmatory protocol and configuration set were human-reviewed and
hash-frozen on 2026-09-03. Execution requires a clean exact Git tag, an
installed wheel outside the checkout, controlled hosts where specified and
external distribution-battery logs. Statistical results opposing a hypothesis
are valid results, not execution failures.

## 7. Confirmatory results

Confirmatory execution is in progress; no complete canonical result set exists
yet. After F7 this
section, all tables and all figures will be generated exclusively from the
verified canonical dataset, including adverse, null, censored and failed cells.
No pilot number or hand-edited figure may appear here.

## 8. Limitations and open validation

The implementation is Python and not constant-time. TreeWide and the compound
applications require independent cryptographic review. Reduced-oracle data
cannot be extrapolated directly to 512-bit security. Multi-state output is
bounded by anchor strength. There is no native core, valid leakage acquisition,
RTL, synthesis or physical energy evidence, so no side-channel, gate-area,
energy or ASIC claim is permitted. EXP-13 and EXP-16 remain non-applicable for
those reasons.

## 9. Reproducibility

The repository contains the active specification, one normative vector corpus,
independent consumer, runners, current pilot configs and compact pilot decision
record—no historical raw evidence. The local engineering gate is:

```console
python -m scripts.validate_project --fuzz-iterations 10000 --report /tmp/sigma-gate.json
```

The pilot campaign is recreated with:

```console
python -m experiments.reproduce_all --campaign pilot --output-root OUTPUT
```

The future frozen campaign uses `--campaign confirmatory` and rejects an
unreviewed protocol, dirty/non-tagged source or non-installed artifact. Its raw
dataset, logs, wheel, checksums and SBOM will be archived under one persistent
identifier; Git will retain the frozen configs, manifest, index and hashes.

## 10. Conclusion

Sigma v2.2 replaces an ambiguous prototype with a testable construction whose
encoding, anchor evidence, transition inputs and limitations are explicit.
Anchor reinjection changes conditional persistence in the idealized model, and
consecutive states impose repeated equalities only up to the anchor bottleneck.
The strongest present result is architectural and conditional, not a new
production primitive. The frozen confirmatory campaign and independent review
will determine whether stronger empirical conclusions are justified.

## 11. SIGMA-FINAL research extension (separate from historical v2.2 F7)

The historical v2.2 text and F7 status above are preserved. The later R12/R12.5 constructions, R15 reduced models and prospective full-width measurements use independent sources, configurations, namespaces and datasets under [SIGMA-FINAL](../docs/final-experiments/FINAL-EXPERIMENT-CAMPAIGN.md). They do not complete historical F7 by substitution.

As of 2026-12-12, F0 recovered all 1,231 inventory artifacts to two physical disks and verified their published digests. F1 verified the exact 143,552 internal RunKeys in 1,224 shards without reacquisition: 132,600 success, 9,619 scientifically censored and 1,333 finite-domain no-success records, with no error or timeout records. Integrity does not imply a favorable security result. Dataset roots and report hashes are in [closure-status.json](../docs/final-experiments/closure-status.json).

STAT retains its full frozen 1,536-stream matrix. Generation-prefix and battery pilots project approximately 22 days at four available workers; this is not yet a full-throughput measurement. The negative-control smoke completed after the benchmark window, with a complete 512-sequence NIST report and valid early PractRand failure at 1 MiB over a generated 64 MiB input. Its out-of-plan key was rejected by the global auditor, and all evidence has verified copies on two disks. The full frozen STAT matrix started locally on 2026-12-12 at 18:13:42 UTC with four workers; no confirmatory STAT result was complete at the initial observation. The first four canonical SHA512/counter records completed by 18:41:56 UTC and passed individual receipt/source/seed/log verification; both batteries completed, two NIST flags were retained and PractRand reported the full 64 MiB. Four further SHA512/ff-tail records completed by 19:10:08 UTC, retaining NIST flagged-line counts of 1, 1, 1 and 3 and one PractRand suspicious line in replicate 1, with no PractRand FAIL and all four reporting 64 MiB. All eight records have individually verified copies on two disks. By 19:35:27 UTC the first four three-record shards had completed all three corpora, giving 12 verified records; the four new alternating runs retained NIST flagged-line counts of 1, 0, 1 and 1, no PractRand FAIL or suspicious line, and full 64 MiB PractRand reports. The four closed shard ledgers, reports and individual evidence also have verified copies on two disks; each observed cell still has only four of its 64 planned replicates. This is partial execution evidence, with the global STAT dataset audit still pending. By 20:47:23 UTC eight shards and 24 records were individually verified, with the first 12 revalidated. The new replicates 4–7 retained NIST flagged-line counts of 3/1/0/1 for counter, 1/1/0/0 for ff-tail and 0/1/0/0 for alternating. PractRand reported 64 MiB throughout, no FAIL and one mildly suspicious line in alternating/replicate 4. That flag is preserved separately from the frozen raw indicator, which counts NIST flags or PractRand FAIL; the adjusted endpoint remains unavailable. The new four-shard evidence has verified copies on two disks. Each observed SHA512 cell still has only eight of 64 planned replicates, with 1,512 streams and the global audit pending. D1 and preliminary inference shared these CPUs after completion of all timing benchmarks. The independent full-width campaign passed its 121-record functional/calibration pilot and seven-case large-input pilot, including 1 GiB inputs. These observations are non-confirmatory; they support retaining the complete 88,864-case design and its 1,800-second/4-GiB per-case limits. The 36 wall-budget control settings and acquisition source are frozen under local tag `sigma-final-experiment-freeze-20261212-v1` (commit `52c3a745184c00affccc24243ef740c261eb7d09`); the wheel SHA-256 is `25a2a472e073290097e22ca7126292daa6bafa75a96b212eda9689b4f74037d4`. Confirmatory conformance and corruption checks completed 1,440/1,440 cases successfully (C1: 1,056; C2: 384), ledger root `0852eb0b8307354bfc748baf7898b242bc8f538031a2a07caf069ffdc13491ad`. Performance acquisition completed all 8,512 benchmark cases and 576 cost controls successfully. The cumulative pre-differential ledger contains 10,528 records, root `d1ebea8034bdbda68d1011877954074094ce91ef4b72028d962311a1514940d9`; the milestone metadata and a separate complete snapshot of its 10,528 raw records, receipts and closed case logs have verified copies on two disks. The installed acquisition auditor reproduced the milestone ledger and summary from the independent snapshot, retaining incomplete status with all 78,336 D1 cases absent. Differential acquisition is active; the full 88,864-case coverage audit remains pending. This functional result is not a security-strength estimate. No R15 PASS, final full-width result, external validation or research-completion verdict is asserted here. The corrected STAT tooling uses a new local identity; historical tags and scientific streams remain unchanged. The two mandatory local batteries follow the recovered historical pre-data amendment; TestU01 has not been executed.

Final estimates must retain replicate-level uncertainty, distinguish candidates from primitive calls, keep TMTO widths/strategies/budgets comparable, and exclude stress widths from primary scaling. The absence of a frozen numerical RMST horizon and retained joint PARAM-01 counts is an explicit analysis limitation. The final evidence index, claim ledger and separate reviewer record will accompany the generated scientific report before this extension receives a closure verdict.

A later fixed-cutoff snapshot at 19:50:17.311383 UTC preserves 19,984 differential cases plus the 10,528 pre-differential cases, with their closed receipts and logs on two physical disks. The original acquisition auditor validates this 30,512-case copy and records exactly 58,352 missing D1 cases, retaining incomplete global status. Execution interleaves all 153 differential cells; each contains only 119–149 of 512 planned cases at this cutoff. Selection uses frozen identities and closed evidence before the cutoff, without filtering outcomes. This preservation milestone supports neither a complete-cell estimate nor a final differential conclusion. An independent reviewer checked one available record in each cell, representing nine paired input messages across 17 constructions. The review reconstructed input seeds and bit flips, recounted retained projection XORs, and directly reproduced the 45 standard-hash cases with hashlib. For Sigma, preparation and parameter checks reuse frozen helpers; internal native, trace and branch distances permit arithmetic and coverage checks only because the underlying state bytes were not retained. No Sigma trajectory, cell-level inference or bootstrap was rerun for this review. A subsequent one-pass reproduction reevaluated 12 existing Sigma cases at 1,024 B/uniform, replicate 6, representing one paired message block. Independent metric arithmetic over the frozen shared engine states and traces reproduced all 19 scientific fields per case exactly, including 33 native positions, 208 matched trace entries and 432 branch distances. This checks reproducibility with the same Sigma implementation and can retain shared defects; it adds no observations or cell completeness. The 24 helper invocations and validation resource diagnostics were kept separate from benchmark acquisition.

A separate internal code review before final inference identified inherited presentation labels and missing simultaneous calculations. An analysis-only amendment now computes feasible complete-family bands, retains non-estimable bootstrap medians, makes unknown slope intervals explicit and separates batch-level zero-event bounds from internal trial counts. Its 59 focused tests, format/lint, type checks and unchanged-wheel/amended-source preflight passed after the benchmark window. The validated analysis source SHA-256 is `98373a7c9892630b23a4726ee26ca5384d374adffb6d4d405b0be2c13afe7e39`; local tag `sigma-final-analysis-amendment-20261212-v1` identifies commit `c5434ae0a4c61d5597ed8f8ffce69d0e856a3872`, with verified source copies on two disks. Preliminary inference over the 143,552 audited internal records completed its numerical computation. Reporting initially failed because the extracted source tar lacked Git metadata; a verified checkout of the same frozen commit resolved the invocation. The saved inference JSON was retained byte for byte while the unchanged reporting functions produced 15 figures, nine tables, a 20-claim ledger and an evidence index, all preserved with the original failure on two physical disks. This preliminary report explicitly lacks STAT and supplemental results and does not close R15. The acquisition source, wheel and records remain unchanged. The methods and remaining limits are documented in [final-analysis-methods.md](../docs/final-experiments/final-analysis-methods.md). In particular, the conservative 256-test Holm operationalization with 5,000 permutations has minimum adjusted p-value 256/5001, above 0.05; non-rejection cannot establish absence of association.

A separate internal reviewer sampled all 17 historical families, the 11 closed pre-differential phases and eight partial STAT records, independently checked three complete 512-replicate cells, and regenerated 81 preliminary presentation files byte for byte. This review is recorded in [final-internal-review.md](../docs/final-experiments/final-internal-review.md) and remains in progress for the complete combined inputs. Figures that project several conditions at one width require their companion CSV group identities and explanatory captions; the preliminary F09 contains reduced controls only, without D1. No final scientific or external-review verdict follows from these preliminary checks.

The final synthesis follows the question numbers in SIGMA-FINAL, rather than the mismatched Q3–Q5 labels in the preserved preliminary generated report. An editorial correction in commit `ad235425af6fae59c7ba287948482a38d60631eb`, tag `sigma-final-analysis-amendment-20261212-v2`, changes only those three report rows. Independent validation confirms unchanged numerical code and a regenerated report differing only in those rows; it does not rerun inference or add observations.

| Protocol question | Evidence for the final synthesis |
|---|---|
| Q1 Historical separation and persistence of collisions | HIST-01/02/03/05, D1 and conformance |
| Q2 Window and feedback effects | RED-02/03/04/05 |
| Q3 Layout and branches | HIST-06, LAYOUT-04, BRANCH-05/06 and D1 |
| Q4 Parameters and work reuse | PARAM-01/02/03, TMTO-01/02 and B8 |
| Q5 Statistical anomalies | STAT-01 and separate D1 screening |
| Q6 Cost and practical utility | B1–B8 and versioned historical measurements |

This correspondence identifies the required scope; complete combined results and their final review remain pending.
