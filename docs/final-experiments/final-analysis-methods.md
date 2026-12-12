# SIGMA-FINAL analysis and evidence binding

`experiments/final_analysis.py` reuses `r15_estimators.py` and the existing F01–F15 and nine-table surface. It does not acquire scientific data. Raw records, receipts, ledgers and acquisition identities remain separate from estimates and rendering. `r15_final_closure.py` closes exact R15 integrity; its compact descriptive surface does not replace the full analysis.

## Units and exclusions

R15 inference resamples independent replicates. HIST-01 uses batch-level rates with their observed denominators; batches with no crossings have undefined conditional rates. Its binomial event is whether a replicate contains any event. Internal trials, branch interventions and output bits do not increase the independent sample size. Natural and conditioned crossings stay separate.

Scientific success, finite-domain no-success and right-censoring remain distinct. Timeout and execution error are counted and excluded from scientific estimators. Stress cells are retained with their labels and excluded from primary scaling. Q50 can be non-estimable; missing intervals remain missing. A primary scaling curve needs at least six frozen estimable widths, complete coverage and estimable Q50 throughout the prescribed curve. No favorable subset is selected.

Search time is evaluated candidate/trace count, not total primitive-oracle calls. RED-03 excludes target construction and RED-05 excludes target preparation. RED-04 preserves the original one-unit convention: successful searches count evaluated alternatives, while censoring stores the cap after skipping target 17.

Original reduced runners fill resource-budget fields using declared or scaled accounting. Those fields are not independent primitive-call, CPU or wall-time measurements. Supplemental measured counters and timings retain their own acquisition and instrumentation identities.

## Frozen estimators and explicit later decisions

The analysis uses Clopper–Pearson 95% intervals, one-sided 99% zero-event bounds, Kaplan–Meier/Q50/RMST, deterministic 10,000-resample bootstrap and exact three-coordinate Pareto membership. The analysis binding and cell-specific labels determine bootstrap randomness from content identities; copying the same dataset to another directory or physical disk does not change those labels.

No numerical RMST horizon was frozen in the historical protocol. The implemented later analysis decision is the minimum frozen candidate cap across estimable cells of the same attack and window count. This gives a common design-derived horizon, independent of observed outcomes; it is explicitly **not** a retroactive preregistration. The integrity surface's observed-maximum RMST is descriptive only and is not compared across cells.

PARAM-02 retains each acquired 5,000-permutation candidate/persistent MI test. The configuration names a Holm family but does not define a test combining independent replicate p-values. The later conservative operationalization adjusts all planned replicate × endpoint tests together, padding missing planned tests with p=1. It reports no averaged or combined global p-value.

With 256 planned tests, the minimum plus-one permutation p-value `1/5001` exceeds the first Holm threshold `0.05/256`. Consequently every adjusted p-value is at least `256/5001`, approximately 0.05119: this conservative operationalization cannot reject at 5%. Its non-rejection is not evidence that association is absent.

PARAM-01 retained deviations, chi-square and observed-pair counts, rather than all 93 joint counts. Exact joint multinomial inference cannot be reconstructed. HIST-06/LAYOUT-04 retain adaptive collision metrics and only unique-plan counts for fixed/values-only variants. These gaps are reported, without manufacturing unobserved data.

A separate code review after the acquisition freeze, before computing final estimates, found that the presentation inherited historical uncertainty labels and omitted implementable simultaneous bands. The analysis amendment corrects those labels and computes bands under a new analysis identity; it leaves the acquisition tag, wheel, installed environment and records intact. Historical figure declarations and configurations are preserved. Plotted intervals are pointwise; simultaneous family results are in the adjacent analysis JSON, with explicit applied/unavailable status.

Simultaneous primary-mean bands reuse the existing deterministic maximum absolute deviation bootstrap over all frozen cells of each `(multiplicity_family, primary_metric)`, with 10,000 resamples of independent replicates inside each cell. Missing cells, execution failures, duplicate/missing replicates or missing endpoints prevent the complete band; the family is never narrowed to favorable observed cells. Constant empirical samples have a zero bootstrap radius, which is not an exact zero-event probability bound. PARAM-03's band concerns the mean of within-replicate saved work ratios; the separately reported paired ratio of total costs keeps its own estimator.

Survival bands retain complete frozen families, including labeled stress cells. Under verified administrative censoring at or after the common horizon, KM RMST equals the mean of `min(time, tau)`; the implementation checks this identity before using the existing simultaneous mean-band estimator. Q50 uses a statistic-specific maximum deviation bootstrap only when every planned cell has a finite observed median. A resample with a non-estimable median contributes infinite deviation and stays in the denominator; an infinite 95th-percentile radius is reported as unavailable finite bounds, without serializing infinity or discarding that resample. These operational details and the design-derived RMST horizon are explicit later analysis decisions. Stress cells still never enter primary scaling fits.

The amended pointwise Q50 interval also retains every bootstrap draw, using the original helper's random sequence. It reports non-estimable-draw counts and any finite endpoint separately; if either percentile endpoint is infinite, the complete `q50_ci95` stays unavailable. It never silently conditions an advertised 95% interval on the subset of finite bootstrap medians. The historical estimator helper remains unchanged for reproducibility.

Scaling-slope intervals preserve the historical random sequence and draw order as well. If any bootstrap slope lacks a required median, the amended conservative policy leaves the whole slope interval unavailable and reports the count and reason. A missing median has no fixed sign contribution to the slope, so it is not replaced by positive infinity or omitted to form a conditional interval. The point estimate still requires all frozen estimable widths and at least six complete finite observed medians.

HIST-01/HIST-03 declarations name Holm families without fully specified replicate-level null tests. The analysis does not manufacture their missing calibrated p-values or claim that correction was applied. PARAM-02's saved permutation endpoints retain their separately documented Holm adjustment. PARAM-01's joint band and STAT's calibrated battery-family endpoint remain unavailable for the reasons above and below.

As a later descriptive summary, HIST-05, HIST-06/LAYOUT-04 and BRANCH-05 report the probability that a complete independent replicate contains any saved primary collision. Its Clopper–Pearson interval and zero-event 99% upper bound use the number of scientific replicates, excluding execution errors/timeouts; the number of internal pairs or trials is not the sample size. This batch-level event is not a per-pair probability or an extrapolated security-bit bound.

## Comparable trade-offs and statistical batteries

TMTO groups fix attack, state/history widths, strategy and all budget factors. Each construction supplies equal-replicate integer totals for offline queries, online queries and memory entries; these define exact Pareto membership. History queries, depth, strategy-specific reuse and bootstrap uncertainty are retained separately. A completed TMTO record does not mean an attack succeeded. Neither different strategies nor different widths enter a global frontier.

STAT reports battery completion and raw anomaly proportions per independently generated stream. Adverse flags remain valid data. Raw flags alone do not provide calibrated battery-family p-values or a globally adjusted anomaly endpoint. The historical pre-data amendment makes NIST STS 2.1.2 and PractRand pre0.95 mandatory locally; TestU01 remains descriptive continuation and is never represented as executed without evidence.

## Full-width supplemental inference

The prospectively frozen supplemental configuration defines message-level 256-bit raw-output differential distances, paired construction contrasts and six selected bit-dependency pairs. Means and paired differences use 10,000-resample intervals. Secondary paired sign-flip tests assume label exchangeability within a message pair; they do not prove causal equivalence or security. Fisher tests use one observation per message pair and apply Holm across the six predeclared position pairs within suite/size/corpus. Construction contrasts apply Holm within their predeclared family/size/corpus.

Native windows with different derived t or k are positional comparisons; same-window comparisons remain separate. Trace and branch summaries contribute one observation per message pair. Per-pair native, trace and branch distances and trace coverage remain in raw records. Ideal independent-bit references are model assumptions, not inferred independence of output bits.

Performance reports measured means, p50/p95, message-level uncertainty, paired backend speedups and within-record cost-control ratios. With fewer than ten repetitions, p95 remains descriptive. B7's instrumented timing is separate from unprofiled measurements. B8 uses actual selected-message identities and actual t/k; conditional cost per round/output state is not a marginal or population cost. Actual primitive maps and missing-instrumentation coverage are retained. Approximate call matching and pilot wall-budget calibration do not equate bytes, outputs or security.

## Reproduction and output

After amendment validation, run its separately frozen source with the unchanged acquisition environment and the recovered original R15 configurations. `ANALYSIS_SOURCE` is the amended source checkout; the operational reproduction record supplies its exact tag and hash:

```console
python -I -c 'import runpy,sys; source=sys.argv.pop(1); raise SystemExit(runpy.run_path(source,run_name="experiments.final_analysis")["main"]())' ANALYSIS_SOURCE/experiments/final_analysis.py --dataset W1 --dataset W2 --dataset W3A --dataset AMEND --dataset STAT --configs ORIGINAL_CONFIGS --source-root ANALYSIS_SOURCE --suite-workspace FINAL_DATA --suite-config FROZEN_CONFIG --suite-manifest FROZEN_MANIFEST --output NEW_EMPTY_OUTPUT
```

Partial R15 inputs are permitted for an explicitly incomplete report. The output must be separate from all input datasets. Every figure has JSON/CSV/SVG/PNG outputs, and the nine tables have JSON/CSV outputs. F10/F12/F13 remain exploratory application panels; absent data are explicitly unavailable. No duplicate figure series is introduced. The evidence index binds input ledgers and provenance, code, configuration, labels and output SHA-256 values. The manuscript preserves historical v2.2 F7 rather than substituting v3 results for it.

The generated report and C01–C20 ledger classify evidence and preserve conditions and limitations. They do not automatically accept security claims. A different internal reviewer must check representative records, regenerated figures and coverage before closure. External R16 cryptographic review remains a separate open activity.

The acquisition wheel must remain installed unchanged for supplemental auditing. An analysis-only amendment is executed from its separately frozen source file through Python's `runpy.run_path` with package name `experiments.final_analysis`, using that original installed environment and unchanged helper modules. The evidence index binds the actual amended analysis file and its source/configuration documents separately from the acquisition manifest's original wheel identity. The operational reproduction record supplies the exact source/tag/hash and invocation after amendment validation; the original acquisition freeze is never overwritten.
