# Paired engineering cost analysis

`tools/rust_native_cost_analysis.py` reads an existing supervisor run. It never
starts clients, generates inputs, compiles code, or acquires measurements. Freeze
this file in `config.artifacts` before the pilot, together with the supervisor,
clients and protocol. Use the external manifest SHA printed at initialization:

```sh
python3 tools/rust_native_cost_analysis.py --run /absolute/run --manifest-sha256 FROZEN_SHA --output /absolute/new-analysis.json
```

The output must be new and outside the run directory. Exit zero means the
ordinary comparison is complete. Exit two writes an explicit `PENDING` or
`INVALID` result. Existing outputs and acquisition files are never overwritten.

The analyzer checks the manifest anchor, exact 74-cell/1,030-block matrix,
artifact identities, chained journals, preserved response streams, original
case bytes, calibrated lots and completed phase receipts. It groups by block
identifier and requires four distinct successful A/B/C/D responses. Partial or
failed pairs never enter a timing distribution. Failures and missing clients
remain individually visible; divergence, unknown outcomes and preserved first
diagnostics invalidate the comparison. Files are hashed again before returning
to detect mutation during analysis. Missing calibration or completion evidence
leaves the decision pending.

Every cell reports planned and valid blocks, individual paired values, median,
quartiles and range of `elapsed_ns / lot`, plus geometric means and individual
ratios A/D, A/B, C/B, D/C and D/B. Quartiles use linear interpolation at
`(n - 1) * probability`. Five-repeat cells are descriptive only.

Only the six predeclared P1 cells at 1 MiB and 64 MiB in the three suites receive
intervals. Once the ordinary matrix is complete and valid, each uses 50,000
resamples of its paired blocks. The fixed seed is
`tools.rust_performance_plan.SEED ^ 0x414E414C59534953`; each cell initializes
`random.Random(f"{seed}:{cell_id}")`. A/D log ratios are averaged within each
resample. Two-sided percentile limits at `0.05 / 12` and `1 - 0.05 / 12` apply
Bonferroni correction for the six-cell family at 95%. These are approximate
percentile intervals. No interval treats inner lot iterations as independent.

Cell classifications follow the sealed protocol: lower limit above 1 supports
improvement in that cell, above 1.25 supports the proposed substantial label,
and upper limit below 0.95 requests review for material regression. The report
never infers an overall speedup or authorizes a default-engine change. The 960
observation passes remain separate; observed divergence invalidates the run.
Missing observations or their completion receipt leave the decision pending
and no intervals are calculated. A receipt that claims missing records is
invalid. These passes never become ordinary timing samples. Supplementary
consumer, checkpoint, cold-start and profiling diagnostics require their own
review.

`python3 -B -m unittest tools.test_rust_native_cost_analysis -v` uses fabricated
timings and tiny wire fixtures only. No Sigma engine or measurement client is
executed by these tests.
