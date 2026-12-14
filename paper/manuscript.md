# Sigma: Input-Bound Multi-State Hashing with Historical Feedback

**Working manuscript — SIGMA-PAPER.** Architecture draft; no new confirmatory data acquired, no final security claim. The experimental protocol is [experiments/plan.json](../experiments/plan.json) and the [research plan](../docs/SIGMA-PAPER-PLAN.md). Replace all pending results with verified estimates; do not reuse historical measurements as observations of this study.

## Abstract (draft, results pending)

We study a family of input-bound iterative hash constructions that combine a persistent commitment to a canonical input, a causal history commitment, and a public window of consecutive states. Sigma-Wide uses a scalar transition, Sigma-Deep combines heterogeneous branches through a scalar fold, and Sigma-DeepVector preserves the full ordered vector. We distinguish equality of the observable state from coalescence of the complete dynamical state, and separate encoding properties from conditional ideal-model collision arguments. The evaluation is designed to isolate historical feedback from hidden-state capacity, window discrimination from output length and the input anchor, and component preservation from output width. We evaluate concrete reduced models, differential behaviour at full width, and computational trade-offs. [Empirical findings and limitations pending acquisition and review.] This is an experimental research framework, not a production-security claim.

## 1. Introduction

The object of study is the organisation of information across an iterative hash trajectory, not the invention of a replacement for standardized primitives. A conventional deterministic chain that reaches the same complete state under the same transition conditions coalesces. A persistent input binding and a causal history commitment change which equalities suffice for this conclusion. A multi-state representation can distinguish candidates whose individual states coincide, provided that the effective transition inputs remain distinguishable. Heterogeneous branch organisation and the choice to retain or fold components affect the representation and computational cost.

We investigate four contributions: the architecture and its canonical specification; dynamic separation and discrimination of windows; scalar and vector branch organisation; and the measured cost and limitations of these mechanisms. Exact novelty claims depend on the related-work review and actual evidence; a longer state, multiple hashes and longer output alone are not new cryptographic principles.

## 2. Related Work

[Complete primary-source literature review during S1/S4.] Cover iterated and wide/hidden-state hashing, combiners, domain separation and framing, XOF and structured hashing, multi-collision results, trajectory commitments, and benchmarking methods. Explain differences without claiming superiority to standardized designs or numerical security from output length. Bibliography must be verified before publication.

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

The project will publish a clean library, independent reference, normative specification, exact experimental design, code, frozen manifests, hashes, data access information, compact numerical tables and reproducible SVG/PDF/PNG figures. The source and acquisition identities will be recorded in the supplementary material; historical implementation details are not part of the mathematical presentation. Release requires completed engineering and scientific review. See the research plan for gates and current status.
