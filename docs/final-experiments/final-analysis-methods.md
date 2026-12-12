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

PARAM-01 retained deviations, chi-square and observed-pair counts, rather than all 93 joint counts. Exact joint multinomial inference cannot be reconstructed. HIST-06/LAYOUT-04 retain adaptive collision metrics and only unique-plan counts for fixed/values-only variants. These gaps are reported, without manufacturing unobserved data.

## Comparable trade-offs and statistical batteries

TMTO groups fix attack, state/history widths, strategy and all budget factors. Each construction supplies equal-replicate integer totals for offline queries, online queries and memory entries; these define exact Pareto membership. History queries, depth, strategy-specific reuse and bootstrap uncertainty are retained separately. A completed TMTO record does not mean an attack succeeded. Neither different strategies nor different widths enter a global frontier.

STAT reports battery completion and raw anomaly proportions per independently generated stream. Adverse flags remain valid data. Raw flags alone do not provide calibrated battery-family p-values or a globally adjusted anomaly endpoint. The historical pre-data amendment makes NIST STS 2.1.2 and PractRand pre0.95 mandatory locally; TestU01 remains descriptive continuation and is never represented as executed without evidence.

## Full-width supplemental inference

The prospectively frozen supplemental configuration defines message-level 256-bit raw-output differential distances, paired construction contrasts and six selected bit-dependency pairs. Means and paired differences use 10,000-resample intervals. Secondary paired sign-flip tests assume label exchangeability within a message pair; they do not prove causal equivalence or security. Fisher tests use one observation per message pair and apply Holm across the six predeclared position pairs within suite/size/corpus. Construction contrasts apply Holm within their predeclared family/size/corpus.

Native windows with different derived t or k are positional comparisons; same-window comparisons remain separate. Trace and branch summaries contribute one observation per message pair. Full raw traces remain available. Ideal independent-bit references are model assumptions, not inferred independence of output bits.

Performance reports measured means, p50/p95, message-level uncertainty, paired backend speedups and within-record cost-control ratios. With fewer than ten repetitions, p95 remains descriptive. B7's instrumented timing is separate from unprofiled measurements. B8 uses actual selected-message identities and actual t/k; conditional cost per round/output state is not a marginal or population cost. Actual primitive maps and missing-instrumentation coverage are retained. Approximate call matching and pilot wall-budget calibration do not equate bytes, outputs or security.

## Reproduction and output

Run the analysis with the frozen installed artifact for supplemental data and the recovered original R15 configurations:

```console
python -m experiments.final_analysis --dataset W1 --dataset W2 --dataset W3A --dataset AMEND --dataset STAT --configs ORIGINAL_CONFIGS --source-root CONTROLLER_SOURCE --suite-workspace FINAL_DATA --suite-config FROZEN_CONFIG --suite-manifest FROZEN_MANIFEST --output NEW_EMPTY_OUTPUT
```

Partial R15 inputs are permitted for an explicitly incomplete report. The output must be separate from all input datasets. Every figure has JSON/CSV/SVG/PNG outputs, and the nine tables have JSON/CSV outputs. F10/F12/F13 remain exploratory application panels; absent data are explicitly unavailable. No duplicate figure series is introduced. The evidence index binds input ledgers and provenance, code, configuration, labels and output SHA-256 values. The manuscript preserves historical v2.2 F7 rather than substituting v3 results for it.

The generated report and C01–C20 ledger classify evidence and preserve conditions and limitations. They do not automatically accept security claims. A different internal reviewer must check representative records, regenerated figures and coverage before closure. External R16 cryptographic review remains a separate open activity.
