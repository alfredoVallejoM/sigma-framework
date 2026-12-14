# Sigma: Input-Bound Multi-State Hashing with Historical Feedback

**S4 predata manuscript, 14 December 2026.** This draft develops the construction,
mathematical scope, methods and limitations. S3 is blocked: the nonconfirmatory
pilot retained 301 audited blocks, but its reporting-cost fixture was cancelled
at the pilot CPU stop margin. No confirmatory acquisition or complete approved
projection exists. The empirical sections below state the missing evidence;
they do not report experimental advantages. This draft does not close S4 or
replace the preserved [earlier manuscript](manuscript.md).

## Abstract

We specify an iterative hash family in which a persistent binding to the input
and a causal history value enter each transition. A public window exposes
consecutive visible states. Sigma-Wide has a scalar transition; Sigma-Deep
folds four heterogeneous branches into a scalar state; Sigma-DeepVector retains
their ordered vector. We distinguish equality of the visible representation
from equality of all conditions needed for future coalescence. Canonical
encoding yields query-separation properties, and a sequential fresh-query
model gives a conditional bound on window coincidences. Neither statement
assigns a concrete security level to the construction. A fixed experimental
protocol compares historical feedback with hidden-state capacity, windows with
equal-length direct output, and vector retention with folding. It also measures
preparation, parameter selection, source handling and backend costs. Engineering
conformance was checked, but the pilot did not complete its feasibility gate
within the immutable resource allocation. Consequently, no confirmatory
structural, performance or superiority claims are available. The present
contribution is a specified construction, scoped mathematical arguments and
an implemented, independently reviewed evaluation protocol with an explicit
operationally blocked outcome.

## 1. Introduction

An iterative construction must specify which information determines its next
step. Equality of an exposed state implies future coalescence only when the
other transition inputs are also equal. Sigma makes those inputs explicit:
an input-bound persistent record, a history value, the visible state, a context
and an absolute round index. It then exposes a window of consecutive visible
states rather than a single endpoint. This organisation motivates questions
about representation and cost; it does not by itself answer a cryptographic
security game.

The study has four intended contributions. First, it defines the byte-exact
architecture and its causal dependencies. Second, it examines finite-domain
trajectory separation and window discrimination against capacity and
equal-output-length controls. Third, it separates retaining an ordered vector
from folding heterogeneous branches, including direct component interventions.
Fourth, it accounts for preparation, variable depth, output size, source access
and executor lifecycle when assessing computational cost. The first contribution
is inspectable now. The remaining empirical contributions require the planned
confirmatory data and have not been established by the incomplete pilot.

An increased state or output width can improve finite-domain discrimination
without introducing a new security principle. A comparison must therefore
control for hidden memory, output length and primitive work. Similarly, a
sequence of states is not a proof of sequential work, and multiple primitives
do not confer the sum of their advertised strengths. These distinctions govern
both the arguments and the reporting protocol.

## 2. Related work

Lucks's *Design Principles for Iterated Hash Functions* studies a larger
internal state than the output. It supplies prior context for separating
internal capacity from the public representation; additional stored bits alone
cannot establish Sigma's originality or security [lucks-2004]. The relevant
comparison here is historical feedback against a hidden-state control of
matched capacity, with any difference left to measurement.

Joux's multicollision work gives a reason to distinguish a finite-domain
coincidence experiment from adversarial collision resistance [joux-2004]. Its
results cannot be transferred to Sigma without checking the attack hypotheses.
Conversely, exposing several states does not justify assigning the product of
their number and width as security bits. Robust hash combiners address
property-specific preservation under explicit assumptions [fischlin-lehmann-pietrzak-2008].
The vector/fold experiment in this study is not a robust-combiner theorem.

HAIFA incorporates metadata into iteration [biham-dunkelman-haifa]. NIST
SP 800-185 specifies customization and unambiguous tuple processing
[nist-sp800-185]. Explicit framing and metadata are therefore prior design
ideas; Sigma's own records are separate encodings. SHA-512, SHA3-512,
SHAKE256 and BLAKE2b are existing primitives, specified in FIPS 180-4, FIPS 202
and RFC 7693 [fips180-4; fips202; rfc7693]. The label SHAKE256-512 here means
512 requested output bits, not a 512-bit security claim.

Cohen and Pietrzak formulate proofs of sequential work with prover/verifier
requirements and a sequential-query soundness model [cohen-pietrzak-2018].
Sigma's full recomputation verifier provides no such proof system or transferred
soundness result. The focused [source review](../docs/paper-related-work.md)
records which primary texts or metadata were checked. It is not an exhaustive
novelty search. Bibliographic keys in this draft refer to
[references.bib](references.bib). Statistical method references and their
verified reading scope are recorded separately in
[paper-statistical-references.md](../docs/paper-statistical-references.md).

## 3. Sigma architecture

Let M be a finite byte string and C a canonical typed context. Preparation
produces a persistent record P=(A,κ,Λ,J): four ordered 512-bit anchors over the
input transcript, a byte-length descriptor, a length signature and an internal
joint commitment. Preparation also derives t∈{2,…,32} and k∈{2,3,4} using a
domain-separated SHAKE stream and rejection sampling. The number of transitions
is r=t+k−1, from 3 to 35. These are input-derived parameters; scheduling and
source chunk size are not additional suite parameters.

The visible state S₀ depends on M and P, while H₀ depends on C and P. At index i,
both successors consume the old pair:

\[
  H_{i+1}=G(C,P,i,H_i,S_i),\qquad
  S_{i+1}=F_{\rm suite}(C,P,i,H_i,S_i).
\]

In particular, the state update does not consume Hᵢ₊₁. Its canonical transcript
contains typed persistent, history and state fields. The layout may depend on
history, but the history value remains explicit even when two layouts agree.
Thus history-dependent placement is additional organisation of the transcript,
not the only way history enters it. The complete dynamic pair is Zᵢ=(Hᵢ,Sᵢ);
C, P and the index are further transition conditions.

The public window is W=(Sₜ,…,Sₜ₊ₖ₋₁). The canonical digest includes its context,
a header containing the public anchors, length information and t/k, and W.
The internal J and the history sequence are not published as ordinary window
states. Consequently, a reduced window match and a collision of the full
canonical digest are distinct events. Syntax inspection checks the record;
full verification additionally requires the caller's expected context/suite
and recomputes the digest. Inspection does not authenticate a claimed input or
prove that earlier work was performed.

The normative byte-level definition, including accepted schemas, field order,
placement and rejection rules, is [SIGMA.md](../specification/SIGMA.md). The
notation above abstracts those bytes and does not introduce another wire format.

## 4. Algorithmic constructions

| Suite | Visible state | History | Transition organisation |
|---|---:|---:|---|
| Sigma-Wide | 512 bits | 512 bits | One scalar SHA-512 transition |
| Sigma-Deep | 512 bits | 512 bits | Four heterogeneous branches followed by a scalar SHA-512 fold |
| Sigma-DeepVector | 2048 bits | 512 bits | Four heterogeneous branches retained in their ordered vector |

The four branch algorithms are SHA-512, SHA3-512, BLAKE2b-512 and SHAKE256-512.
Each DeepVector branch consumes the full previous vector, with its branch
position, algorithm and shared frame; it is not an independent chain for one
component. The anchor vector uses these four algorithms in every suite,
including Sigma-Wide. An anchor-algorithm descriptor does not imply that Wide
performs four visible-state branches per transition.

At the level needed to explain causality, evaluation is:

```text
P, t, k = prepare(C, M)
S, H = initialise(C, P, M)
for i = 0, ..., t+k-2:
    next_H = history_step(C, P, i, H, S)
    next_S = suite_step(C, P, i, H, S)
    H, S = next_H, next_S
    retain S if its absolute index lies in [t, t+k-1]
return canonical_digest(C, public_header(P, t, k), retained_states)
```

Both assignments use the old S/H regardless of execution order. Conforming
serial, thread and process backends must preserve branch order and bytes.
Conforming byte, file and replayable-stream sources must supply the same input
snapshot. A backend or source violating these contracts is not an alternative
mathematical suite. Output volume, retained trajectory and execution memory
remain separate resources; the vector representation has larger native states
and windows, so a scalar/vector comparison alone cannot isolate every cause.

## 5. Mathematical properties and games

The following arguments restate the scope of
[SECURITY-ANALYSIS.md](../specification/SECURITY-ANALYSIS.md). They are not a
complete security reduction for the composition. Encoding claims concern
accepted canonical records. Probabilistic claims require the explicit ideal
model; concrete library conformance is a different obligation.

**M1 — Canonical encoding.** For each closed schema, decoding an accepted
encoding recovers its typed fields. Lengths, tags, order and discriminators fix
the record boundaries; decoding the placement plan recovers its fields and
remaining base. Hence Enc(x)=Enc(y) implies x=y on that accepted domain, and
Enc(Dec(b))=b for accepted b. This is injectivity of representation, not of a
hash function applied to it. Rejecting noncanonical alternatives is part of the
claim, rather than a permissive-decoder convention.

**M2 — Strict causal prefix.** With C and P fixed, induction on the recurrence
gives Hᵢ=Φ(C,P,S₀,…,Sᵢ₋₁). The base H₀ uses no visible state; the induction step
adds Sᵢ when constructing Hᵢ₊₁. Thus Hᵢ is a function of the strict prefix, not of
Sᵢ itself at that index. The statement asserts neither recoverability nor
injective commitment of an arbitrarily long prefix into 512 bits.

**M3 — Separation of queries.** Fix C, suite and absolute index. Distinct P, H
or S in valid canonical frames entails a distinct decoded transcript and
therefore distinct query bytes by M1. Equal placement plans do not remove an
unequal explicitly encoded H. Branch frames also identify their position and
algorithm. Distinct query bytes can still produce equal hash outputs; this
lemma excludes an encoding alias, not a cryptographic collision.

**M4 — Full-state coalescence.** Fix C, P and i. If Zᵢ=Z′ᵢ, determinism gives
equal successors, then equal continuations by induction. Equality of Sᵢ alone
does not supply the premise, because Hᵢ can differ. Equality of the pair with
different P also leaves a transition condition unequal. The useful diagnostic
is therefore whether all relevant conditions agree, not whether two displayed
endpoints cross.

**M5 — One-step ideal coincidence.** In an ideal scalar n-bit random function,
two fresh, distinct queries fixed before their replies have equal replies with
probability 2⁻ⁿ, conditional on their prior query/reply history. An analogous
claim can be stated for an ideal history function. Reusing an old query or
assuming independence between concrete SHA3 and SHAKE does not meet those
premises. Matched hidden capacity may produce similar separation; the study
does not assume historical feedback is superior to that control.

**M6 — Sequential window bound.** Include the queries generating Sₜ as the
first of k pairs. Immediately before replies at step j, let Goodⱼ mean that
the two queries are fresh and distinct relative to the history then available,
and Matchⱼ mean equal replies. If the ideal model, including interleaved or
adaptive queries, supplies

\[
 \Pr(\mathrm{Match}_j\mid\text{past, current good queries})\leq2^{-n},
\]

conditioning successively on the past bounds the *joint* event:

\[
 \Pr\!\left(\bigcap_{j=1}^{k}(\mathrm{Match}_j\cap\mathrm{Good}_j)\right)
 \leq 2^{-kn}.
\]

Splitting off a failure of any Good event and using a union bound gives

\[
 \Pr\!\left(\bigcap_j\mathrm{Match}_j\right)
 \leq 2^{-kn}+\Pr\!\left(\bigcup_j\neg\mathrm{Good}_j\right).
\]

An additional model-deviation term would require its own justification.
Conditioning on a future conjunction of Good events is not a substitute for
this argument. Equal/different persistent bindings, a history collision, a
join before t, repeated queries, encoding errors, fold collisions and concrete
instantiation effects belong in distinct failure cases. No numerical bound
for those cases in the full construction is established here, so the display
is not a concrete kn-bit security guarantee.

**M7 — Vector retention and folding.** Equality of an ordered vector implies
equality of each component. For fixed C and index, the deterministic fold is a
function of that vector: it cannot separate equal vectors and may merge
additional classes. This assertion holds with the fold metadata fixed; its
real frame also includes C and the index. It neither implies independent
components nor adds their strengths. A same-width folded control is needed to
separate retained dimension from branch organisation.

**M8 — Full-digest collision and anchors.** For distinct messages under the
same C, equal canonical digests have equal public headers and ordered anchors.
Their distinct canonical message transcripts therefore collide under each
anchor algorithm. This is a collision implication with explicit domain and
context, not a preimage reduction, an additive strength claim or a statement
that the internal J is public. A window-only comparison does not impose this
header condition. The protocol consequently distinguishes A, (A,W) and
(A,XOF) when quantifying finite-domain discrimination.

**M9 — Parameter rejection sampling.** For an ideal uniform n-byte draw and
range width w, accepting x below the largest multiple of w no greater than
2⁸ⁿ leaves an equal number of representatives of each residue. Reduction
modulo w is therefore uniform. The sampler uses at least one byte, including
a singleton range. In the ideal parameter source the 31×3=93 pairs are
uniform; concrete distributional uniformity and resistance to searching many
input bindings are separate questions. The resulting variable r is not a
proof-of-work or password-hardening guarantee.

**M10 — Execution conformance.** If sources supply the same canonical bytes
and conforming backends return the same ordered branches, deterministic
preparation and initialization coincide. Induction over the transition gives
identical traces and digests. Source snapshot/replay validation and backend
ordering are premises. Reference vectors and negative tests provide finite
implementation evidence for those premises, not a theorem about every
implementation or cryptographic security.

The relevant games remain separate: full-digest collision, preimage and second
preimage; window match; visible crossing; full-state and history collision;
and implementation conformance. Each needs its own domain, distribution,
queries, preprocessing, time, memory and success event. The reduced experiments
below answer narrower questions about specified finite functions.

## 6. Experimental methodology

### 6.1 Fixed design, input identity and controls

The complete [research plan](../docs/SIGMA-PAPER-PLAN.md) and
[plan.json](../experiments/plan.json) fix the design. Domain-separated seeds
separate pilot and confirmatory phases, purposes, contexts and block indices.
Manifests bind the canonical plan, source bytes, environment, order, block and
input seeds. Receipts bind persisted scientific arrays and logs to exact block
IDs. Coverage is equality of expected and observed identity sets, not just a
file count. Invalid, duplicated, drifted or incomplete blocks supply no
observations; they cannot be repaired through favourable replacement seeds.

| Battery | Planned confirmatory scope | Main control or interpretation |
|---|---|---|
| C — conformity | 102 references; 814 execution routes; 48 negative cases/contracts; 12,288 parser mutations | Byte conformance, distinct from structural or security claims |
| T — trajectories | 40 contexts; 128,160 reduced transitions | History width, persistent binding and matched hidden capacity |
| W — windows | 40 contexts × 4096 candidates × 15 tables; 39 window projections | Equal output width, shared anchors, generic finite-domain search |
| D — dependency | 700 input pairs × five algorithms; 40 component-intervention bases; 40 × 4096 degradation frames | Common 512-bit projection; native/vector, fold and intervention diagnostics |
| A — adaptivity | 4800 preparations; at most 240 continuations; 61,920 layout cases | Full selection prefix cost and separation of values from placement |
| P — computation | 2460 timing blocks and 240 separate instrumentation blocks | Matched raw-window, binding, iteration, source and backend controls |

These are design quantities, not achieved coverage. C development tests do not
replace the new acquisition's C matrix. No previous campaign supplies an
observation for this protocol.

The reduced model has its own exact
[contract](../experiments/REDUCED-MODEL.md). Every field uses a domain-separated
length frame E; truncation retains the most significant bits. Contexts are
32 bytes, candidates are indexed 0,…,4095, and the persistent binding has
fixed width 16 bits, independent of visible/history widths. HistoryFeedback
updates H and S from their preceding values; BindingOnly uses the declared
zero-history visible frame without history updates; HashChain removes binding
and history; HiddenState updates a combined n+h-bit state and exposes n bits.
The last is a capacity control, not a primitive-work match. Candidate identity
is absent from transitions after initialization, and k is absent from both
initialization and transition: increasing k exposes a longer shared trajectory.

T1 fixes binding and visible state at index 2 and enumerates histories, with
n=8 and h=6,8,10. T2 fixes the state/history and varies 256 bindings with n=h=8.
W uses fixed-binding widths n=4,8,16 and derived-binding widths n=4,8, always
h=n and t=2. Its three dynamics have exactly 15 maximal-trace tables and 39
planned projections. It entails 8,847,360 logical transitions and at most
11,796,480 transition primitive invocations, excluding preparation,
initialization and direct XOF. Memoizing an identical transition frame is
permitted for table acquisition; the cached physical time is not an online
attack cost.

D1 applies one-bit input flips at 128 B and 8192 B in uniform and structured
corpora. The primary projection is the first 512 bits of the first public
visible state for each Sigma suite and the standard outputs. Native
DeepVector's 2048 bits, absolute-index traces, history and public positional
comparisons are separately labelled. D3 holds context, binding, history and
index fixed for the preselected DeepVector bases and intervenes on each input
component. D4 compares healthy, constant and correlated branches through
ScalarFold4, VectorOutput16 and WideFold16 representations. This separates
degradation and dimension; it does not model every possible component attack.

### 6.2 Estimands, finite search and censoring

For a persisted finite representation f with class sizes mᵧ on N=4096
candidates, the exact coincident-pair count is
C(f)=Σᵧ mᵧ(mᵧ−1)/2 and its pair probability is C(f)/binom(N,2). Image size,
singletons and multiplicities are exact for that context. Appending a state or
an anchor refines equivalence classes and cannot increase C. This monotonicity
is mathematical, so its existence is not an experimental discovery. The
magnitude and comparisons with equally long XOF output remain empirical.
Log₂ ratios require positive counts; zero counts stay explicit and unresolved
ratios remain unavailable, without pseudocounts.

For a uniformly selected target whose class has size m, searching other
candidates uniformly without replacement gives exact finite second-preimage
survival

\[
 S(q\mid m)=\frac{\binom{N-m}{q}}{\binom{N-1}{q}},\qquad 0\leq q\leq N-1.
\]

The numerator is zero when q>N−m. Class probabilities m/N include singleton
targets. This is a finite enumeration/search calculation, not an extrapolation
to a full-width cryptographic second-preimage attack.

First-collision search uses 16 frozen permutations per context and 13 declared
series, totalling 8320 searches. Exhausting the candidate domain without a
match is a valid no-event observation censored at the fixed horizon for the
survival summary. A timeout, error or missing block is not no-match.
Kaplan–Meier survival [kaplan-meier-1958] and restricted mean search length
[royston-parmar-2013] use a common declared
horizon; a median not reached remains unavailable, rather than becoming the
cap. Context resampling keeps its permutations together. The two XOF16
reference labels use the same array and, when permutations agree, are
duplicate derived references rather than independent evidence.

Ordinary intervals are descriptive, pointwise 95% grouped bootstrap intervals
from 10,000 resamples. The independent unit is the context, input pair, base
state or benchmark block. Candidates, pairs of candidates, bits, branches and
rounds are not independent replicates. Whole-unit summaries are formed before
averaging across units. Shared bootstrap draws require the same exact sorted
unit-ID set; varying round coverage does not silently inherit another round's
sample. Independent Bernoulli proportions use Clopper–Pearson intervals
[clopper-pearson-1934], and
the declared one-sided 99% rare-event bound is used only when such a sampling
unit exists. Uncertainty between contexts does not change the exactness of a
finite count within one context. Nonestimable bootstrap survival quantiles and
unsupported restricted means remain visible as such.

Grouped bootstrap has model-dependent justification [field-welsh-2007]. The
method references establish antecedents, not coverage of Sigma's particular
grouped survival/ratio estimators. Their reading scope and the design's own
independence, censoring and support assumptions remain explicit in
[paper-statistical-references.md](../docs/paper-statistical-references.md).

### 6.3 Nine primary contrasts

H1–H6 are one-sided exact binomial tests of q≤0.5 over exactly 40 independent
contexts or intervention bases. Here C_B, C_H and C_Z denote pair counts for
BindingOnly, HistoryFeedback and HiddenState in the specified cell. Integer
products implement the following predicates without rounded ratios.

| Contrast | Frozen favourable event per independent unit |
|---|---|
| H1 | T1, n=h=8: C_B>0 and 2C_H≤C_B |
| H2 | Same T1: C_H,C_Z>0, C_H≤2C_Z and C_Z≤2C_H |
| H3 | Fixed W, n=h=8,k=2: C_B>0 and 2C_H≤C_B |
| H4 | Derived HistoryFeedback W(4,2): C_A>0 and 2C_(A,W)≤C_A |
| H5 | Derived HistoryFeedback W(4,3): C_(A,XOF12)>0 and C_(A,W)<2C_(A,XOF12) |
| H6 | D3 VectorCoupled: sum of changed bits in the twelve off-diagonal 512-bit distances >1536 |

H2 is a context-level factor-two criterion, not equivalence of the underlying
functions. H4 quantifies refinement already guaranteed by concatenation. H5
and H6 have strict boundaries. A complete valid block with an unresolved ratio
is nonfavourable and is counted separately; missing or invalid required blocks
make the primary contrast unavailable.

H7–H9 compare each Sigma suite with SHAKE256-512 on the same 400 independent
128 B uniform input pairs. Their paired outcome is the difference of the
512-bit projection's changed-bit counts. The two one-sided procedure
[schuirmann-1987] uses the declared paired Student-t tests with
strict margins (−4,+4) bits and p=max(p_left,p_right). A zero-variance sample
uses the declared deterministic convention: strictly inside the margin has
p=0; a boundary or outside value has p=1. The margin is an outcome tolerance,
not a security parameter. Model-based interpretation depends on the paired
difference distribution; descriptive bootstrap summaries do not remove that
assumption.

All nine p-values enter Holm familywise adjustment [holm-1979] at 0.05. An unavailable
contrast retains p=1 for multiplicity accounting, explicitly labelled
unavailable; it is not evidence for a null. Secondary outcomes remain
descriptive and cannot replace a failed primary after inspection. The plan's
power calculations assume q=0.8 for H1–H6 or mean zero and paired standard
deviation 18 bits for H7–H9. They are design calculations, not attained power
or guaranteed significance.

### 6.4 Computational and selection methodology

A1 records all 93 possible t/k pairs across 40 contexts and 40 messages per
suite/context. A2 examines the frozen sequence for the first candidate with
r≤6, preserving the cost of the examined preparation prefix and comparing
with the first unscreened candidate. An attempt finding no qualifying candidate
is recorded as censored at the declared 40-candidate horizon. A successful selected/unscreened ratio is
conditioned on that success and must be accompanied by success coverage. A3
separates fixed placement, changing values only and adaptive placement;
placement equality and frame equality are different outcomes.

P uses fresh timing processes, two warmups and frozen calibrated lots. Warmups
are outside the timed observation and inside the resource budget. Ordinary
latency is separated from instrumentation and its observer overhead. The
controls include an equal-raw-window-length SHAKE output, anchor-only and
persistent-only preparation, iteration by primitive calls and measured time,
and forced depth/window/history/layout research outputs. Forced parameters
are not canonical public digests. Files, replayable streams and structure-only
versus full verification are separate conditions.

P8 pairs a backend with its matching serial block, input, context and output;
process/pool creation is included in the observed lifecycle. Ratios use paired
whole-block resampling and a ratio of sums, not arbitrary row-order matching.
Wall time, CPU including children, worker peak RSS, sampled aggregate RSS,
spool bytes and read bytes have different units and scopes. A sampled memory
maximum is not an exact aggregate peak. Twenty ordinary blocks fix the
precision attempt; five memory/streaming blocks remain descriptive. Wider
than hoped intervals do not authorize more observations.

### 6.5 Resource gate and observed operational state

The immutable CPU allocations in minutes are pilot 20, C 15, T 15, W 120,
D 90, A 25, P 160 and report 35: 480 in total. Absolute wall time is capped at
240 minutes from the first pilot start, with at most four workers and separate
2 GiB retained-evidence and scratch limits. CPU includes the supervisor,
serialization, warmups, workers and descendants. Resume does not reset
consumption. Timed P and A1/A2 jobs are exclusive of other campaign jobs.
The feasibility projection requires a 25% reserve per phase and globally;
it must measure relevant geometry rather than assume fourfold wall speedup
or scale a tiny reporting fixture.

The recorded pilot began at 2026-12-14 19:10:58.828194 UTC. Its terminal
acquisition snapshot contains 301 completed, subsequently audited pilot blocks
and one cancelled synthetic reporting-cost attempt. It records
1199.146809 seconds of CPU and 721.507796 seconds of elapsed wall time. The
remaining 0.853191 CPU seconds were below the one-second dispatch/stop margin.
The report fixture itself consumed 19.539637 CPU seconds and 20.232628 wall
seconds before SIGTERM. Its log contains the invocation header, with no
internal progress diagnostic; neither its complete cost nor its bottleneck
can be inferred from that prefix.

A preserved, explicitly incomplete conservative projection fails C, D, A, P,
total CPU and serial wall limits, as well as the pilot reserve criterion. Its
report entry is a lower bound from the cancelled attempt, not a completed
measurement. It is diagnostic evidence of the blocked gate, not an approved
projection or a reliable full-campaign duration. No confirmatory acquisition
has begun. The [S4 evidence record](../docs/paper-s4-evidence-state.md) binds
these statements to the terminal snapshot and distinguishes later operational
ledger entries. This manuscript neither extends a budget nor authorizes a
rerun, redesign or reuse of pilot data as confirmatory observations.

## 7. Structural evaluation: evidence not yet available

The 301 pilot blocks were audited for exact IDs, source/seed identity, receipts
and hashes. They are calibration/feasibility evidence from pilot seeds and
reduced pilot geometry. This draft does not pool them into the confirmatory
T/W/D matrix or compute primary p-values from them. No confirmatory estimate,
interval, adjusted result or observed structural figure is reported.

The outstanding structural deliverable is the complete, identity-audited T/W/D
matrix with exact finite counts, context-level uncertainty, all nine primary
statuses, Holm adjustment, zero-event and unavailable cases, and traceable
secondary diagnostics. F2 must show trajectory separation with capacity
controls; F3 must show window refinement, equal-width and shared-anchor
comparisons and finite searches; F4 must show common-projection Hamming,
matched absolute rounds, component intervention and degradation. These figures
must be read against exact coverage, including variable t/k support, rather
than treating rounds as additional replicates. Until authorized acquisition
and review satisfy those conditions, a directional structural conclusion is
unavailable.

## 8. Computational evaluation: feasibility outcome only

The pilot stop is an observed operational result of this implementation and
host under the declared budget. It is not a confirmatory comparison of the
algorithms' latency, throughput, memory use or speedup. Aggregate supervisor
and child accounting identifies costs to preserve and investigate, but lacks
a function-level profile that would quantify an optimization's benefit.
In particular, an incomplete reporting attempt does not demonstrate that the
report itself needs more than its separate 35-minute allocation.

The missing computational evidence is A/P at the planned independent units,
including preparation and selection coverage, paired controls, ordinary and
instrumented measurements kept separate, source/I/O scope and real executor
lifecycle. F5 would present performance, memory/spool and paired speedup;
F6 would present controls, depth/window, history/layout and selection cost;
F7 would compare only commensurable properties. No current pilot total is
substituted for those estimates or turned into a security-versus-cost score.

## 9. Discussion and limitations

Several statements can be assessed without new data: the explicit canonical
fields distinguish transition queries under M3's fixed metadata; the full
state and conditions suffice for deterministic coalescence; appending fields
refines finite equivalence classes; and retaining a vector preserves at least
the distinctions preserved by its deterministic fold with metadata fixed.
None establishes an empirical advantage over a capacity-, width- or work-matched
alternative. The reduced protocol was designed to separate those explanations,
not to presume their outcome.

An equal-width XOF may provide the same or better discrimination at lower cost.
A hidden-state control may explain persistence attributed to history. A
same-width fold may expose a dimension effect, and input-derived depths may
make preparation/search strategies cheaper than a typical unscreened path.
Future negative or inconclusive results would therefore answer the declared
questions and must remain in the final report. They must not be relabelled
as support, excluded as unfavourable seeds or replaced by new primary tests.

The protocol has further limits even if completed. Reduced finite domains do
not estimate full-width collision or second-preimage strength. Concrete
primitives are not proved independent, and ideal fresh-query premises can
fail along adaptive or repeated trajectories. Changed-bit similarity is not
indistinguishability, and a TOST margin is not security bits. Context or message
sampling covers only its declared distribution. A normal paired-difference
model may not describe every population. Pointwise secondary intervals are
not simultaneous inference. Variable support and censoring restrict which
round summaries, medians and restricted means are estimable.

Computational results would be specific to the recorded implementation,
Python/runtime, executor lifecycle, host and source access conditions. The
recorded environment is Python 3.13.18 on a four-CPU-visible x86-64 host;
repeatability metadata are preserved, but no universal hardware ranking follows.
No constant-time, memory-hardness, GPU/ASIC resistance, proof-of-sequential-work,
cheap-verification or production-suitability claim is made. The internal review
and engineering gate are not an external cryptographic audit.

Finally, the present resource failure prevents evaluating the predeclared
empirical contribution within its authorized allocation. It cannot be repaired
editorially. Engineering optimizations could be proposed under a new source
identity, but would neither refund consumed CPU nor make a changed source
conform to the old manifest. A later change of scope or resources requires an
explicit decision and preserved provenance; no such change is enacted here.
Verified statistical references do not validate the study's particular
estimators or their assumptions. A final applicability and claim/figure audit
remains a publication prerequisite, independently of acquiring data.

## 10. Conclusion

Sigma specifies three input-bound iterative constructions with causal history
and consecutive-state public windows. Its accepted encodings and deterministic
dependencies support scoped mathematical statements; its ideal coincidence
argument requires fresh distinct queries and does not assign a concrete
security level. The implementation and analysis protocol have recorded
engineering validation. The nonconfirmatory pilot did not complete its
feasibility gate, and no confirmatory evidence supports an advantage in
discrimination, dependence or computation. The present deliverable is the
construction, conditional analysis, reproducible protocol and transparent
blocked state. The planned empirical paper remains unfinished.

## Reproducibility, figure inventory and review state

The planned seven figures are F1 Sigma Architecture, F2 Trajectory Separation,
F3 Window Discrimination, F4 Structural Dependency, F5 Computational Performance,
F6 Structural Cost and Adaptivity, and F7 Algorithm Tradeoffs. F1's architecture
is normative, with C coverage separate; an illustration is not a measurement.
No rendered final figure is included in this draft. The three planned data
tables are T1 construction and conformance, T2 structural and statistical
evaluation, and T3 computational evaluation. The methods tables above are
protocol descriptions, not replacements for those final data tables.

The frozen [reporting contract](../experiments/REPORTING.md) requires linked
CSV/JSON with estimands, units, independent units, source IDs, coverage and
uncertainty; figures also require SVG/PDF/PNG at 300 dpi. Wide is blue, Deep
green and DeepVector violet; controls are gray with distinct markers.
Theoretical references are labelled and dashed. Missing values are not
interpolated. Synthetic development renders demonstrate software paths, not
observed panels. Final reproducible figures, full evidence-index review and
claim-to-data review remain dependent on the missing scientific evidence.

The [reproduction guide](../docs/paper-reproduction.md) distinguishes the
dependency-free library wheel/sdist from the separate research source/evidence
package, preserves AGPL-3.0-or-later provenance and records the installation/CLI
engineering gate. The library gate has 23 recorded successful stages, including
tests, parser mutation, builds and isolated API/CLI checks. It is not scientific
acquisition authorization. Source and manifest identities, terminal-pilot
hashes, custody scope and outstanding publication work are recorded in the
[S4 evidence state](../docs/paper-s4-evidence-state.md). Review of the final
article by a different reviewer remains required; preparation of this draft
does not certify itself. No external publication, release or merge is implied.
