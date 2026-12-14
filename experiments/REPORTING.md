# Paper reporting contract

Authority: `docs/SIGMA-PAPER-PLAN.md` S2.4–S2.6 and S4, together with the complete
`experiments/plan.json`. `experiments/figures.py` is a consumer. It imports no
runner, acquisition executor, historical campaign, or historical data loader.
It performs no new cryptographic evaluations, benchmark, selection, pilot, or
stream acquisition. Recounting persisted arrays is analysis, not acquisition.

## Interface and identities

`report(records, manifest, output, *, plan=None)` consumes an iterable of decoded
records with `block_id`, `battery`, `parameters`, terminal `status`, and `data`.
`parameters` is the frozen `Block.parameters`, including `section`. The optional
`block` dataclass/mapping form is also accepted without importing its class.
The runner validates receipts, blobs, source/seed bindings and payload hashes
before supplying records. This consumer does not replace that integrity audit.

The manifest supplies `plan_hash`, `phase`, `master_seed_hex` (or an explicit
`bootstrap_seed_hex`), `source_hash`, `source_files`, `manifest_hash`, and
`blocks`. Each expected block supplies `block_id`, `battery`, `parameters` and
its independent integer `block` index. If `block_id` is absent, its identity is
SHA-256 of canonical JSON `[plan_hash,battery,cell,block]`, matching the runner.
The complete plan bytes interpreted as canonical JSON must match `plan_hash`.
Bootstrap seeds are exactly 32 bytes. No implicit randomness is used.

Output must be a new directory. No raw record, manifest, receipt or prior report
is changed. File names include the seven exact F IDs and the three exact T IDs.
CSV and JSON retain complete conditions, units, source block IDs, estimands,
sampling units, interval methods and coverage. The evidence index binds every
other emitted file by SHA-256 and length. It does not recursively hash itself.
PDF/SVG dates are omitted, SVG IDs have a fixed salt, and PNG is 300 dpi.
Same inputs, source and rendering environment yield identical plot bytes.

`phase="fixture"` explicitly labels every figure/table JSON and figure title
`SYNTHETIC DEVELOPMENT FIXTURE — NOT OBSERVATIONS`. Small fixtures neither
satisfy the confirmatory matrix nor become experimental evidence. Pilot and
confirmatory labels remain distinct. A rendered report always records
`acquisition_pass_claimed=false`; exact identity coverage alone is not S3 PASS.

## Coverage and primary contrasts

Coverage compares exact ID sets with the supplied frozen expected manifest,
including absent, unexpected, duplicate and parameter-drifted records. Invalid
terminal states supply no observations. Duplicate identities are excluded in
their entirety. Malformed persisted scientific arrays are quarantined with an
analysis issue, never repaired or replaced. Group coverage retains exact IDs;
every figure JSON links that coverage. Missing panels say MISSING/UNAVAILABLE.
W additionally requires all fifteen exact metadata keys, widths (h=n,pbits16),
t2, planned k sets, maximal-trace shapes and all 39 window projections. The
thirteen search arrays must equal their reconstructed persisted projections.
All 208 unique (series,permutation_index) pairs must have valid terminals and
candidate counts; timeout is not no-match. An incomplete W block is quarantined
before it can contribute a primary contrast.

H1/H2 select T1 `n=h=8`, all 256 histories; H3 selects fixed W(8,2);
H4 selects derived HistoryFeedback A+W(4,2) against A; H5 selects derived
HistoryFeedback A+W(4,3) against the same A+XOF12; H6 selects the twelve
off-diagonal VectorCoupled distances from D3. H7–H9 pair each of the three
Sigma 512-bit projections with SHAKE256-512 within the very same D1 message
pair at 128 B uniform. Expected counts are exactly 40 independent contexts/base
states for H1–H6 and 400 independent message pairs for H7–H9. W primaries
require precisely candidate IDs 0..4095 and their complete planned tables.

`statistics.py` supplies the exact integer predicates, binomial tests, strict
TOST, physical-count checks, CP intervals and Holm adjustment over all nine.
Missing/invalid primary inputs produce unavailable status and p=1 for the
family. They are never negative experimental observations. H2 is the declared
factor-two context criterion; it is not a global equivalence theorem. TOST has
the declared paired Student-t model and strict four-bit margin, including its
explicit zero-variance convention. These margins are not security bits.

## Secondary estimands and uncertainty

All ordinary intervals are descriptive, pointwise 95% percentile bootstrap with
10,000 resamples. `SeedStream(seed,"bootstrap",label)` separates analyses and
exact independent-unit ID sets. `cluster_mean_intervals` shares a counts matrix
across metrics only when their sorted IDs match exactly, retaining pairing while
avoiding duplicate random draws. Rejection sampling for these matrices consumes
bounded batches of the same SeedStream bytes: accepted indices and the following
stream cursor match scalar `randbelow` exactly, including one-/two-byte widths,
256-way no-rejection boundaries and rejected candidates. It changes no RNG page,
seed, threshold or number of resamples. Arithmetic across metric columns is vectorized
with NumPy's direct `einsum` loop; it starts no native BLAS worker pool. Different
ID sets, including different per-round exposure, use distinct SHAKE streams.
A resampled unit is the complete context,
message pair, base state or benchmark block. Repeated candidates, derived pairs,
bits, branches and rounds never become independent samples. Within-unit values
are averaged first, then units receive equal weight. Constant observations may
use the exact degenerate interval without redundant arithmetic. Ordinary CI with
one independent unit is visibly degenerate and provides no variability estimate.

W collision probabilities and multiplicities are exact for the retained finite
domain/context. Their CI concerns variation between contexts. Window codes are
reconstructed from retained row-major states, t, k, widths and the shared A/P
arrays. Longer windows must refine classes. `log2(C_k/C_(k+1))` is available only
when both counts are positive; otherwise it is null, without pseudocounts.
Reachable crossings group only equal P, visible state and absolute index, and
separate equal full states from distinct-history crossings. Conditional rates
with zero exposure are unavailable; exact numerator/exposure counts remain in
`window-exact.json`. Different bindings never imply full-state coalescence.

Finite second-preimage survival is computed exactly at explicitly listed query
counts 0,1,16,256,N−1, removing duplicates/out-of-domain values. Numerator and
denominator are retained as integers. It uses the predeclared multiplicity-
weighted hypergeometric formula, including singleton targets. These exact
finite-domain query points are not an interpolated full-width security curve.

Generic first-collision searches retain completed event versus exhausted-domain
no-match censoring. KM, Q50 and RMST use the common frozen candidate cap as
horizon; a median not reached remains null. Context bootstrap retains all
permutations together, including the duplicate XOF16 reference labels. Search
series with identical context-ID sets also share exactly the same bootstrap
orders, preserving paired uncertainty. Duplicate
labels are analyzed separately and are never pooled as independent evidence.
Bootstrap Q50 draws that are not estimable remain infinity in the percentile
denominator; nonfinite percentile bounds are null. Unsupported RMST bootstrap
draws make its interval unavailable rather than extrapolating follow-up.
Survival intervals use conservative empirical order-statistic percentiles
(indices 249 and 9749, zero-based); ordinary mean intervals use the interpolated
percentiles implemented by `statistics.py`. A2 applies the same censoring rules
to finding the first cheap candidate, with the frozen 40-candidate horizon.
Timeout/error never becomes no-match. Successful A2 cost ratios explicitly
condition on success; censoring and the cost of the examined prefix remain.

P2/P3/P7 ratios use paired P1 records with the same suite, size, independent
index, input fingerprint and context. P8 uses the matching P8 serial block and
identical output digest, including executor lifecycle cost. The estimator is
ratio of sums with paired whole-block bootstrap; no pairing by available row
order. Missing or ambiguous baselines produce no derived ratio. Instrumented
phase times and primitive counts stay separate from ordinary benchmark times;
observer overhead remains explicit. CPU, wall, worker RSS, sampled aggregate RSS,
spool and read bytes keep separate units/scopes. Forced P4 parameters are research
outputs, not official digests. A3 reports placement/frame fingerprints, not proof
that distinct hashes/positions imply absence of frame collisions.

## Figures and tables

| ID | Panels and source |
|---|---|
| F1 Sigma Architecture | normative binding, history and three dynamics; C coverage |
| F2 Trajectory Separation | visible persistence, matched hidden state, coalescence, binding; T/W |
| F3 Window Discrimination | refinement, equal width (8/16 bits), A vs A+W/A+XOF, generic search; W |
| F4 Structural Dependency | 512-bit projection Hamming, matched absolute rounds, intervention matrix, fold additions, degradation; D |
| F5 Computational Performance | latency, throughput, memory/spool, paired speedup; P1/5/6/7/8 |
| F6 Structural Cost and Adaptivity | instrumented decomposition/controls, forced depth/window, history/layout, parameter selection; A/P2–4 |
| F7 Algorithm Tradeoffs | latency/RSS, latency/evidence bytes, logical reduced work/discrimination; P/W |

Each figure exports CSV/JSON/SVG/PDF/PNG. Different estimands/units get separate
facets. Observations have markers and intervals, suites use Wide blue, Deep green,
DeepVector violet; controls are gray with distinct marker shapes. The ideal
Hamming reference is explicitly theoretical and dashed. Missing conditions are
not connected or interpolated. The diagrams are normative illustrations, not
measurements. All full conditions remain available even where labels are dense.

F7 uses actual latency on the horizontal axis where relevant, and logical
transition primitive calls for each particular reduced window; neither cached
acquisition cost nor this reduced count is a real full-width attack cost. No
cross-property Pareto frontier, invented score, bits-of-security axis or additive
branch-security claim is produced. Comparability must be established before a
future explicitly grouped Pareto summary can be drawn.

T1 `construction_and_conformance` retains C identities, route/reference/negative/
mutation counts and terminal status. T2 `structural_and_statistical_evaluation`
retains all nine adjusted primary results and structural descriptive estimands.
T3 `computational_evaluation` retains computational/adaptivity/tradeoff estimands.
Tables export CSV and JSON. Supplementary derived-observation, exact-window,
search-survival and diagnostic files retain cells, unavailable estimates,
exposures, 93-way parameter counts, censoring, instrumentation/resource scopes
and source IDs. Interpretations stay descriptive outside the nine frozen tests.

## Development validation and limits

The unit fixture contains exactly 16 synthetic block cases spanning all batteries
and all seven figure panels, with 16-candidate arithmetic categorical W arrays.
It invokes no Sigma/reduced-model evaluator. Its static search event schedule is
synthetic and deliberately is not presented as an observation of those arrays.
It renders all seven figures and three tables twice and checks identical plot
bytes, output
hashes, dpi, labels, identity sets, primary missing policy, cluster weighting,
censoring and malformed data. Additional primary-selector fixtures use integer
records only, without acquisition. These checks do not time the scientific
workload or demonstrate that full report analysis fits its immutable 35 CPU-
minute allocation. The resource ledger must include analysis/rendering and
serialization CPU/wall during S3. Independent review and the pilot projection
remain required before acquiring confirmatory data.

`make_fixture(contexts=40,candidates=4096,primary_pairs=400,*,blocks=None,support="staggered")` is
available for the separately supervised S3 pilot. Pass the complete expanded
runner `manifest.blocks` as `blocks` to include all C/A/P conditions without
duplicating the runner's expansion logic. Without them the manifest explicitly
records that only sixteen representative case types are present. Full geometry
uses 15 W tables, 13 search series and 16 distinct event times per context, all
nine primary units, and
nonconstant synthetic block values to exercise ordinary bootstrap work. It
does not acquire or hash inputs with any scientific construction. D4 reporting
consumes persisted exact summaries; it does not reevaluate branch/fold engines.
The default D2 support is deliberately a conservative synthetic cost envelope:
round0 has full support; rounds1..35 have distinct, nearly full ID sets per
suite/cell. In frozen manifest order, with N blocks and L=min(35,N−1), round i
uses code=suite_index*L+((i−1) mod L) for its exclusion schedule when L>0.
It removes rank code mod N and, if code>=N, also
(code mod N+1+floor(code/N)) mod N. This prevents accidental shared matrices
between suites. With N=1 every round remains present. These exclusions are not
claimed to be physical reachable/prefix traces; they overapproximate the cost
of variable-support analysis. `support="full"` is available for comparison,
and cannot authorize the report budget by itself. Metadata retains the mode,
each round's count, the number of distinct ID sets and the nonconstant draw
upper bound. Geometry and costs are copied into report provenance. The fixture
does not establish a time bound merely by being generated.

`report_cost_bound(plan)` exposes structural counts and an explicitly blocked
unmeasured time gate. The default W search bootstrap processes 83,200,000 event
rows. D2 ordinary bootstraps with shared complete support generate 7,000,000
resampling draws across its four message cells. Variable per-round support can
produce distinct ID sets, with a conservative 756,000,000-draw upper bound before
other estimands/rendering. The complete-support fixture is not a measured bound
for all variable-support paths. The staggered full matrix with D1 cell sizes
400/100/100/100 exercises 737,650,000 potential ordinary resampling draws,
represented by the same scalar SHAKE sequence with batched extraction. Data-dependent paths and nonconstant
bootstrap arithmetic must be included in the measured projection. The report
budget must not be extended or declared satisfied by scaling a one-context
fixture. Resource cancellation remains an incomplete report, not a null result.
