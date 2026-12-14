# Sigma: Input-Bound Multi-State Hashing with Historical Feedback

**Working manuscript — SIGMA-PAPER.** Architecture draft; no new confirmatory data acquired, no final security claim. The experimental protocol is [experiments/plan.json](../experiments/plan.json) and the [research plan](../docs/SIGMA-PAPER-PLAN.md). Replace all pending results with verified estimates; do not reuse historical measurements as observations of this study.

## Abstract (draft, results pending)

We study a family of input-bound iterative hash constructions that combine a persistent commitment to a canonical input, a causal history commitment, and a public window of consecutive states. Sigma-Wide uses a scalar transition, Sigma-Deep combines heterogeneous branches through a scalar fold, and Sigma-DeepVector preserves the full ordered vector. We distinguish equality of the observable state from coalescence of the complete dynamical state, and separate encoding properties from conditional ideal-model collision arguments. The preregistered evaluation will compare historical feedback with hidden-state capacity, windows with matched output and anchor controls, and component preservation with folding. It covers concrete reduced models, full-width differential behaviour and computational cost. **Scientific results pending S3 acquisition and review.** This is an experimental research framework, not a production-security claim.

## 1. Introduction

The object of study is the organisation of information across an iterative hash trajectory, not the invention of a replacement for standardized primitives. A conventional deterministic chain that reaches the same complete state under the same transition conditions coalesces. A persistent input binding and a causal history commitment change which equalities suffice for this conclusion. A multi-state representation can distinguish candidates whose individual states coincide, provided that the effective transition inputs remain distinguishable. Heterogeneous branch organisation and the choice to retain or fold components affect the representation and computational cost.

The intended contribution is a specified, reproducible study of this combination and its controls: input-bound history dynamics, discrimination of consecutive-state windows, scalar/vector branch organisation, and their measured costs and limitations. The construction and software can be inspected now; empirical contributions remain pending S3. Larger internal states, combinations of hash functions, explicit metadata and variable-length output all have prior art. We make no priority claim for these ingredients or their combination.

## 2. Related Work

Internal state width already has a distinct role in iterated hashing. [Lucks (2004)](https://eprint.iacr.org/2004/253) studies enlarging the internal state beyond the output width against generic attacks. Sigma's H and vector states therefore cannot establish novelty or security merely by adding stored bits. The relevant study question is whether history feedback changes observed separation beyond the hidden-state controls at matched capacity; this is a comparison to be measured, not a consequence of the cited analysis.

[Joux (2004)](https://link.springer.com/chapter/10.1007/978-3-540-28628-8_19) shows efficient multicollision construction for iterated hashes and consequences for concatenated iterated constructions. This is a reason to distinguish finite-domain window discrimination from adversarial collision security. It neither supplies an attack on Sigma without checking its hypotheses nor allows a window of k n-bit states to be assigned k n security bits.

Robust combiners give a separate, property-specific notion of preserving security when a component remains secure. [Fischlin, Lehmann and Pietrzak (2008)](https://www.cryptoplexity.informatik.tu-darmstadt.de/media/crypt/publications_1/fischlinmulti-revisited2008.pdf) distinguish collision resistance, pseudorandomness and other properties, with constructions and assumptions for each combination. Their introduction explains why concatenation preserves collision resistance while XOR does not generally do so. Sigma's vector/fold comparison concerns retained information and concrete dependence; no general multi-property robustness theorem or primitive independence is asserted.

Metadata in iteration is also established prior art. [Biham and Dunkelman's HAIFA workshop manuscript (2006)](https://csrc.nist.rip/groups/ST/hash/documents/DUNKELMAN_NIST3.pdf), Section 3, incorporates the number of bits hashed and a salt into compression. Sigma instead fixes a context and persistent input binding and evolves a history value with the state. This architectural distinction does not transfer HAIFA's security analysis to Sigma.

Standardized structured and variable-length hashing are essential comparison points. [NIST SP 800-185 (2016)](https://csrc.nist.gov/pubs/sp/800/185/final) specifies customization through cSHAKE and unambiguous tuple hashing through TupleHash; explicit framing is therefore not a new hashing principle. Sigma uses its own canonical records, not an implementation of those functions. [FIPS 202 (2015)](https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.202.pdf) defines SHA3-512 and SHAKE256 and relates XOF security strength to more than requested output length. Our SHAKE256-512 label denotes SHAKE256 requested for 512 output bits. The study also uses SHA-512 from [FIPS 180-4 (August 2015)](https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf) and unkeyed BLAKE2b-512 from [RFC 7693 (2015)](https://www.rfc-editor.org/rfc/rfc7693). Reuse of these primitives does not establish a security level for their composition.

Finally, an iterative trajectory is different from a proof of sequential work. [Cohen and Pietrzak (2018)](https://link.springer.com/chapter/10.1007/978-3-319-78375-8_15) formulate prover/verifier requirements and sequential-query soundness. Sigma's public window and full recomputation provide neither that proof system nor its soundness claim. The present contribution is limited to the specified construction and controlled structural/cost study.

These comparisons are our interpretation of Sigma relative to the cited work; they are not results claimed by those authors about Sigma. The [source review](../docs/paper-related-work.md) records reading scope and bibliographic checks, with entries in [references.bib](references.bib). This focused review does not establish an exhaustive novelty claim.

## 3. Sigma Architecture

For canonical input M and context C, the persistent binding P=(A,kappa,Lambda,J) contains the ordered anchor vector, byte-length descriptor, length signature and internal joint commitment. Derive t and k from the binding through rejection sampling. Initialise S0 from M and P, H0 from C and P. The full dynamic state is Z_i=(H_i,S_i); both next-state and history updates consume the preceding pair, the binding, context and round index. The history commits to the strict prefix, and the round layout adapts to it while explicitly encoding the typed history value. The public digest contains the canonical context, public header and W=(S_t,...,S_(t+k-1)); it is not a succinct proof of prior work. See [SIGMA.md](../specification/SIGMA.md) for byte-exact draft.

## 4. Algorithmic Constructions

| Suite | Visible state (bits) | History (bits) | Round organisation |
|---|---:|---:|---|
| Sigma-Wide | 512 | 512 | scalar |
| Sigma-Deep | 512 | 512 | four branches + scalar fold |
| Sigma-DeepVector | 2048 | 512 | four branches, ordered vector |

The three share preparation, history, domain-separated framing and parameter derivation. Every DeepVector branch consumes the full previous vector. Execute t+k-1 transitions; t=2..32 and k=2..4 are the registered derived ranges. Scheduling, source chunking and memory policy are not suite parameters. The independent implementation and canonical vectors establish software conformance, not security.

## 5. Mathematical Properties

[Develop and review M1–M10 in SECURITY-ANALYSIS.md.] State injectivity of accepted encodings, strict causal prefix, separation of frames, sufficiency of full-state equality for coalescence, conditional fresh-query coincidence, joint event bound for windows, vector/fold refinement, reduction from full digest equality to anchor collision under fixed context and distinct messages, rejection-sampling assumptions and conformance. Distinguish games; no unconditional equality 2^(-kn) after conditioning on future events, no additive security bits.

## 6. Experimental Methodology

Six batteries C, T, W, D, A, P; 40 independent contexts for reduced structural blocks; W enumerates 4096 candidates; T varies hidden/history capacity; W compares same-length direct output and shared-anchor representations; D uses paired one-bit perturbations and direct component interventions; A measures derived parameters and layout; P measures controlled cost with ordinary timings separate from instrumentation. Exact factors and counts, nine primary contrasts, Holm familywise 0.05, 95% ordinary intervals, 99% rare-event bounds, 10000 grouped bootstrap resamples when applicable. Power is conditional on predeclared effects and variability. No pairing of independent units by output, no treating internal pairs/bits as replicates. Pilot nonconfirmatory, resource gates, incomplete data explicit. The prior research history does not supply observations for the new protocol.

## 7. Structural Evaluation

[Pending acquisition T,W,D.] F2: trajectory separation; F3: window discrimination including matched-output and anchor controls; F4: branch dependencies, degradation and diffusion. Report context-level uncertainty, exact finite-domain counts, missing/censored data, effect sizes and adjusted primary tests. Include negative or inconclusive results. Do not equate window match with full digest collision or infer production security from truncation.

## 8. Computational Evaluation

[Pending A,P.] F5: latency/throughput/RSS/spool/speedup; F6: decomposition, depth/window, history/layout and parameter selection. Compare raw-window length to XOF, binding and iterative controls, preserve measured rather than scaled primitive counts. Report environment, block structure, intervals and actual cost. No implication of equal security.

## 9. Discussion

[Pending results.] F7 tradeoffs uses comparable costs and properties only; distinguish limited structural utility, output-size costs and potential drawbacks. Three tables: construction and conformance; structural/statistical evaluation; computational evaluation. State explicitly what the study cannot show, including cryptographic security level, independence of primitives and suitability for production. Review final claims against actual evidence.

## 10. Conclusion

[Write only after analysis and separate review.]

## Reproducibility and availability

The intended research package contains the clean library, independent reference, specification, experimental design, frozen manifests, hashes, data access information, compact tables and reproducible SVG/PDF/PNG figures. Source and acquisition identities belong in the supplementary material. Engineering, scientific and manuscript gates require their own recorded evidence; this draft does not mark them complete. External cryptographic review has not been obtained. Publication, release, upload and merge require separate authorization; see the [review checklist](review-checklist.md) and research plan.
