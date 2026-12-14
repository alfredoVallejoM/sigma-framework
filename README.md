# Sigma

**Input-bound multi-state hashing with historical feedback**

Research edition under development on `paper/sigma`. The current scope is a clean library and scientific article, not the former product platform. **No production-security claim.**

## Active research plan

- [SIGMA-PAPER: sole active development plan](docs/SIGMA-PAPER-PLAN.md)
- [Exact experimental design](experiments/plan.json)
- [Consolidated specification — S1 draft](specification/SIGMA.md)
- [Mathematical properties — S1 draft](specification/SECURITY-ANALYSIS.md)
- [Article draft](paper/manuscript.md)

| Suite | Organisation |
|---|---|
| Sigma-Wide | Scalar history-feedback transition |
| Sigma-Deep | Four branches and scalar fold |
| Sigma-DeepVector | Four branches, full vector retained |

The three suites share canonical input binding, causal history, derived trajectory parameters and multi-state evidence. The official names are independent of historical development labels. Existing wire identities are preserved.

## Status

S1 (core consolidation) has started with the new design/specification drafts. S2 (experimental implementation), S3 (new acquisition) and S4 (publication) are pending. The legacy package/CLI are still present until migration and regression tests pass. Do not interpret the target API in the plan as already implemented. Do not invoke old campaign entrypoints on this branch. No new experiments have been launched.

Existing validated source and vectors will be reused, not reimplemented unnecessarily. Prior research and product branches are preserved at their own commits. Their data are not new observations for this study. No Actions; do not merge to main or publish a release before separate authorization and local validation.

## Scope of use

Experimental cryptographic research software. No claim of production readiness, numeric security strength, memory hardness, constant-time execution, or proof of sequential work. See SECURITY.md and the mathematical analysis draft.
