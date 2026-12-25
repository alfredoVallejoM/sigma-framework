//! Audit external typed snapshots without creating evaluated-result provenance.

use super::{Evaluation, TrajectoryTrace, require_history_context};
use crate::{
    Context, Result,
    binding::{
        PreparedBinding, PublicTrajectoryHeader, TrajectoryParameters, TrajectoryWindow,
        history::HistoryCommitment,
    },
    layout::{LayoutPlan, history::HistoryLayoutPlan},
    spec::ids::RoundProfileId,
};

/// Saved public fields may be inconsistent; only `audit` validates their relation.
/// A successful audit checks retained transitions, not the source behind INIT.
pub struct TraceSnapshot {
    pub context: Context,
    pub prepared: PreparedBinding,
    pub parameters: TrajectoryParameters,
    pub init_layout: LayoutPlan,
    pub round_layouts: Vec<HistoryLayoutPlan>,
    pub histories: Vec<HistoryCommitment>,
    pub states: Vec<Vec<u8>>,
    pub branch_outputs: Vec<Vec<Vec<u8>>>,
    pub header: PublicTrajectoryHeader,
    pub window: TrajectoryWindow,
}

impl TraceSnapshot {
    pub fn audit(self, profile: RoundProfileId) -> Result<()> {
        require_history_context(&self.context, Some(profile))?;
        self.into_evaluation().validate_trace()
    }

    pub fn audit_common(self) -> Result<()> {
        self.into_evaluation().validate_common_trace().map(|_| ())
    }

    fn into_evaluation(self) -> Evaluation {
        // The temporary value cannot escape this module or gain an FFI result.
        Evaluation {
            context: self.context,
            prepared: self.prepared,
            parameters: self.parameters,
            header: self.header,
            window: self.window,
            trace: Some(TrajectoryTrace {
                init_layout: self.init_layout,
                round_layouts: self.round_layouts,
                histories: self.histories,
                states: self.states,
                branch_outputs: self.branch_outputs,
            }),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Error, Suite, rounds::evaluate::evaluate_bytes};

    fn snapshot(evaluation: &Evaluation) -> TraceSnapshot {
        let trace = evaluation.trace().unwrap();
        TraceSnapshot {
            context: evaluation.context().clone(),
            prepared: evaluation.prepared().clone(),
            parameters: *evaluation.parameters(),
            init_layout: trace.init_layout().clone(),
            round_layouts: trace.round_layouts().to_vec(),
            histories: trace.histories().to_vec(),
            states: trace.states().to_vec(),
            branch_outputs: trace.branch_outputs().to_vec(),
            header: evaluation.header().clone(),
            window: evaluation.window().clone(),
        }
    }

    fn invalid(value: TraceSnapshot, profile: RoundProfileId, expected: &str) {
        match value.audit(profile) {
            Err(Error::InvalidInput(message)) => {
                assert!(message.contains(expected), "{message:?} lacks {expected:?}")
            }
            result => panic!("expected invalid snapshot {expected:?}, got {result:?}"),
        }
    }

    #[test]
    fn audits_original_fields_and_rejects_all_saved_trace_mutations_with_exact_causes() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let context = Context::for_suite(suite, b"external trace snapshot", &[], &[]).unwrap();
            let original = evaluate_bytes(
                &context,
                b"saved trace without retained input",
                None,
                None,
                true,
            )
            .unwrap();
            let profile = context.fields().round_profile;
            snapshot(&original).audit(profile).unwrap();
            let mut common = snapshot(&original);
            common.states[1][0] ^= 1;
            common.audit_common().unwrap();

            let mut value = snapshot(&original);
            value.round_layouts[0] = value.round_layouts[1].clone();
            invalid(value, profile, "history layout does not match");
            let mut value = snapshot(&original);
            value.states[1][0] ^= 1;
            invalid(value, profile, "state transition does not match");
            let mut value = snapshot(&original);
            let mut digest = value.histories[1].digest().to_vec();
            digest[0] ^= 1;
            value.histories[1] =
                HistoryCommitment::new(value.histories[1].round_index(), &digest).unwrap();
            invalid(value, profile, "history transition does not match");

            for (field, cause) in [
                (0, "trace does not cover"),
                (1, "one causal history required"),
                (2, "one history layout required"),
                (3, "incorrect width"),
            ] {
                let mut value = snapshot(&original);
                match field {
                    0 => {
                        value.states.pop();
                    }
                    1 => {
                        value.histories.pop();
                    }
                    2 => {
                        value.round_layouts.pop();
                    }
                    _ => {
                        value.states[0].pop();
                    }
                }
                invalid(value, profile, cause);
            }
            let mut value = snapshot(&original);
            let parameters = value.parameters;
            value.parameters = TrajectoryParameters::new(
                if parameters.target_round() == 2 { 3 } else { 2 },
                parameters.state_count(),
            )
            .unwrap();
            invalid(value, profile, "parameters do not match");
            let mut value = snapshot(&original);
            let plan = &value.init_layout;
            value.init_layout = LayoutPlan::new(
                plan.kind(),
                plan.round_index(),
                plan.base_length() + 1,
                plan.placements().to_vec(),
            )
            .unwrap();
            invalid(value, profile, "init layout does not match");
            let mut value = snapshot(&original);
            let mut genesis = value.histories[0].digest().to_vec();
            genesis[0] ^= 1;
            value.histories[0] = HistoryCommitment::new(0, &genesis).unwrap();
            invalid(value, profile, "genesis history does not match");
            let mut value = snapshot(&original);
            let parameters = *value.header.parameters();
            value.header = PublicTrajectoryHeader::new(
                *value.header.cardinality(),
                value.header.anchor().clone(),
                value.header.length_signature().clone(),
                TrajectoryParameters::new(
                    if parameters.target_round() == 2 { 3 } else { 2 },
                    parameters.state_count(),
                )
                .unwrap(),
            )
            .unwrap();
            invalid(value, profile, "header does not match");
            let mut value = snapshot(&original);
            let mut states = value.window.states().to_vec();
            states[0][0] ^= 1;
            value.window = TrajectoryWindow::new(*value.window.parameters(), states).unwrap();
            invalid(value, profile, "window does not match");
            if suite != Suite::Wide {
                let mut value = snapshot(&original);
                value.branch_outputs[0][0][0] ^= 1;
                invalid(value, profile, "branch outputs do not match");
                let mut value = snapshot(&original);
                value.branch_outputs.pop();
                invalid(value, profile, "one branch set required");
            }
            let different_profile = if suite == Suite::Wide {
                RoundProfileId::Deep
            } else {
                RoundProfileId::WideOnce
            };
            invalid(
                snapshot(&original),
                different_profile,
                "wrong round profile",
            );
            // External validation never mutates the original or creates a new result.
            original.validate_trace().unwrap();
        }
    }
}
