# Concrete reduced model — implementation contract

Status: S2 implementation contract, before pilot or confirmatory acquisition.
Authority: [SIGMA-PAPER-PLAN.md](../docs/SIGMA-PAPER-PLAN.md), §S2.3–S2.5,
and [plan.json](plan.json). This model is not a public Sigma suite. It neither
imports a historical runner nor uses a programmable random oracle. Historical
observations are not inputs. New context/seed manifests and PlanHash belong to
the campaign runner; the functions here receive context bytes explicitly.

## Bytes and primitives

`C` is exactly 32 bytes. Candidate `x` is `u16be(x)`, `0 <= x < 4096`.
Widths are one six-byte field `u16be(n)||u16be(h)||u16be(pbits)`.
An integer with width `b` is the first `b` MSB bits of a hash output interpreted
as an unsigned integer; its stored encoding is `ceil(b/8)` unsigned big-endian
bytes, with unused high bits zero. Widths remain part of the frame. The helpers
allow widths 1–16 for small development fixtures; the campaign expands only the
widths in plan.json. Development fixture sizes do not change the campaign.

Every frame is exactly:

```text
E(d; f1,...,fm) = u16be(len(ASCII(d))) || ASCII(d) || u16be(m)
                 || concat(u64be(len(fj)) || fj)
```

There is no implicit terminator, public-Sigma DST prefix, record envelope,
candidate ID, RunKey, repetition ID or random nonce inside a transition.
The following domain names are literal ASCII, including the prefix:

| Domain | Primitive | Fields, in order |
|---|---|---|
| sigma-reduced/fixed-binding | SHA-512 | C, u16be(pbits) |
| sigma-reduced/fixed-state | SHA-512 | C, u16be(n) |
| sigma-reduced/fixed-history | SHA3-512 | C, u16be(h) |
| sigma-reduced/anchor | SHA-512 | C, x |
| sigma-reduced/joint | SHA3-512 | C, x, encoded A (4 bits) |
| sigma-reduced/init | SHA-512 | C, widths, P, x |
| sigma-reduced/history-seed | SHA3-512 | C, widths, P |
| sigma-reduced/visible-round | SHA-512 | C, widths, u64be(i), P, S, H |
| sigma-reduced/history-step | SHA3-512 | C, widths, u64be(i), P, S, H |
| sigma-reduced/hidden-round | SHAKE256 | C, widths, u64be(i), P, Z |
| sigma-reduced/direct-xof | SHAKE256 | C, x |

All integer fields other than widths/index use their declared reduced width.
Fixed S depends on C and n, not on h or the treatment. Fixed H depends on C and
h. Fixed P depends on C and pbits, not on n/h, so W shares its value across rows.
These three domains specify the deterministic intervention inputs left open by
the high-level plan; they are not additional treatments or experimental factors.

`A = trunc4(SHA512(E(anchor; C,x)))` and
`J = trunc12(SHA3_512(E(joint; C,x,encode4(A))))`.
Derived `P=(A<<12)|J` is the concatenation of four and twelve bits, encoded as
two bytes. Fixed W P has 16 bits. T2 enumerates all 8-bit P values.

## Init and successors

`S0=trunc_n(SHA512(E(init;C,widths,P,x)))` and
`H0=trunc_h(SHA3_512(E(history-seed;C,widths,P)))`.
HistoryFeedback and HiddenState share both initial values. BindingOnly shares
the same S0; its unused history component is stored as zero, including index0.
The initialization helper returns common S0/H0 before that canonicalization.

For HistoryFeedback, both outputs consume the old S/H and the fields listed in
the table: S' is the n-bit visible-round hash, H' the h-bit history-step hash.
BindingOnly uses the identical visible-round domain/frame with H=0, retains
P, returns hidden=0 and does not evaluate history-step. HashChain uses that
same frame with P=0 and H=0, returns hidden=0 and does not evaluate history-step.

For HiddenState, `Z=encode_h(H)||encode_n(S)` is one field, in that order. The
individual encodings retain their zero padding; there is no ambiguous bit
concatenation at non-byte-aligned boundaries. Extract `ceil((n+h)/8)` bytes from
SHAKE256, retain their first n+h bits, assign their first n bits to S' and the
remaining h bits to H'. This differs from two independent hashes or two XOFs.
HiddenState is a capacity control, not a control with identical primitive cost.

## T intervention blocks

`trajectory_t1(C)` fixes n=8, i=2, fixed16 P and S determined by C/n. For each
h=6/8/10 it evaluates every H=0..2^h-1 for HistoryFeedback and HiddenState,
and BindingOnly once. The latter output represents all H interventions in its
visible-class summary, rather than pretending that 2^h hashes were executed.
The block records the input S/P and successor S/H arrays and distinguishes
physical evaluations from represented input multiplicities. These are
interventions, not assertions that every H is reachable from candidate init.

`trajectory_t2(C)` fixes n=h=8, i=2 and S/H determined by C and their widths.
It enumerates P=0..255 for BindingOnly and HistoryFeedback; HashChain is
evaluated once. Its class summary represents all 256 P values. A match of the
dynamic pair across different P is never labeled full-condition coalescence.

Default transition evaluations per context are
`2*(64+256+1024)+3=2691` for T1 and `2*256+1=513` for T2. Across 40 contexts
they give the planned 107640 and 20520. Primitive counts reported here cover
these successors only; fixed-input setup is not included in that field.

## W tables and comparisons

`prepare_candidates(C, ids)` computes each candidate's A/J/derived P and one
16-bit DirectXOF output once. Those inputs are shared across n, k and dynamics.
The same fixed16 P is reused in all fixed rows. Candidate IDs remain explicit
and unique; no outcome-based selection is performed. A prefix of the 16-bit
XOF output supplies 4/8/12/16 bits. A+XOF uses that candidate's exact same A.

`build_window_tables(prepared,n,binding,k_values)` uses h=n, pbits=16 and t=2.
For each dynamic it stores S/H at indices0..t+kmax-1 and extracts
`W_k=(S_t,...,S_(t+k-1))` from that single table. k is absent from init and round
frames. Init is shared across dynamics. Each table carries logical transitions
and logical primitive calls, plus actual executed transitions/calls after
memoization. Cache keys are (i,P,S,H) within one C/widths/dynamic; caches are
discarded after each table. These physical table-construction costs do not
estimate the cost of an uncached online attack. Prep/init calls are separate
from transition counts. No figure, k extraction or search regenerates a trace.

`build_window_block(prepared,permutations=...)` assembles exactly the five rows
in plan.json, fifteen dynamic tables and thirteen search series. Its per-candidate
logical totals are 54 transitions and 72 transition primitive invocations;
40×4096 gives 8847360 and 11796480. The caller still enforces the full 4096 IDs,
40 context blocks and sixteen frozen permutations; a small development input
never acquires or satisfies that coverage.

S/H, A/J/P and XOF are compact `array('H')` values; window codes without A fit
16 bits, and A+window/A+XOF fit `array('I')`. Trace arrays are row-major
`[candidate_position, absolute_index]`, shape N×indices. Arrays use native
byte order; serialization metadata must record the actual itemsize, typecode,
byte order and shape, or serialize explicitly to a chosen byte order. The
runner must hash those payloads and store shared prepared arrays only once.

`class_summary` uses multiplicity counts to compute image size,
`C=sum m*(m-1)/2`, denominator `N*(N-1)/2`, singleton classes and counts of class
sizes. It does not enumerate candidate pairs, introduce pseudocounts or treat
derived pairs as independent observations. Undefined probabilities remain null.

`crossing_counts(table,i)` groups by (P,S_i), with C/i fixed by the table. It
subtracts (P,S_i,H_i) class pairs to count distinct-history visible crossings.
Intersections with the saved next S or (H,S) count their persistence/full joins.
At the last saved index next-step counts are unavailable, never extrapolated.

## Finite survival and permutation searches

For a uniformly selected target among N candidates and a uniformly ordered
search without replacement among the other N-1 candidates, a class of size m
has `S(q|m)=comb(N-m,q)/comb(N-1,q)`, q=0..N-1. Zero numerator applies when
q>N-m. Classes carry weight m/N. `finite_second_preimage_survival(values,q)`
returns this mixture as an exact `Fraction`, with integer combinatorial
arithmetic, including singleton targets. It is not a generic adaptive attack
or a survival estimate from censored observations. No full 4096-point curve is
computed implicitly when a table or block is built.

`first_match_search` consumes an explicit exact permutation of candidate
positions. It stops on the first repeated output, retaining both positions
and the number of candidates evaluated; exhaustion is `no-match`, not timeout
or scientific censoring. `permuted_searches` applies the same supplied orders
to all series, without RNG or primitive evaluation. The runner supplies the
16 frozen orders and the 13 planned series. If the two XOF16 reference labels
reuse the same values/orders, their results are derived duplicates, not
independent observations. All-primary-block coverage and inference between
contexts are responsibilities of the separate runner/statistics modules.
