//! Functional compatibility entry points sharing the evaluator's canonical work.

use super::*;

pub struct BaseSetup {
    pub prepared: PreparedBinding,
    pub parameters: TrajectoryParameters,
    pub init_layout: LayoutPlan,
    pub state: Vec<u8>,
    pub history: HistoryCommitment,
}

pub fn base_setup(
    context: &Context,
    source: &dyn CanonicalSource,
    token: &CancellationToken,
) -> Result<BaseSetup> {
    require_history_context(context, None)?;
    token.raise_if_cancelled()?;
    let source = CancellableSource::new(source, token);
    let prepared = prepare_input(context, &source, None, token)?;
    let binding = prepared.binding();
    let parameters = derive_trajectory_parameters(context, binding)?;
    let init_layout = derive_layout(
        context,
        binding,
        LayoutKind::Init,
        0,
        binding.cardinality().byte_length(),
    )?;
    let state = super::initial_state(context, &prepared, &init_layout, &source)?;
    let history = history_seed(context, binding)?;
    Ok(BaseSetup {
        prepared,
        parameters,
        init_layout,
        state,
        history,
    })
}

pub fn initial_state(
    context: &Context,
    prepared: &PreparedBinding,
    layout: &LayoutPlan,
    source: &dyn CanonicalSource,
) -> Result<Vec<u8>> {
    super::initial_state(context, prepared, layout, source)
}

pub fn history_deep_tasks(
    context: &Context,
    round_binding: &RoundBinding,
    index: u64,
    state: &[u8],
    layout: &HistoryLayoutPlan,
) -> Result<Vec<DeepBranchTask>> {
    let frame = match context.fields().round_profile {
        RoundProfileId::Deep => StateFrame::Scalar(RoundFrame::new(
            context,
            round_binding,
            layout,
            index,
            state,
        )?),
        RoundProfileId::DeepVector => StateFrame::Vector(VectorRoundFrame::new(
            context,
            round_binding,
            layout,
            index,
            state,
        )?),
        _ => return Err(Error::InvalidInput("context is not a history Deep suite")),
    };
    context
        .fields()
        .joint_algorithms
        .iter()
        .enumerate()
        .map(|(position, &algorithm)| {
            let branch = DeepBranchFrame::new(context, index, position, algorithm, frame.clone())?;
            DeepBranchTask::new(
                position as u16,
                algorithm,
                branch.to_bytes()?,
                DomainId::HistoryDeepBranchFrame,
            )
        })
        .collect()
}

pub fn history_wide_transition(
    context: &Context,
    prepared: &PreparedBinding,
    index: u64,
    state: &[u8],
    history: &HistoryCommitment,
) -> Result<(HistoryLayoutPlan, Vec<u8>, HistoryCommitment)> {
    let binding = prepared.binding();
    let round_binding = RoundBinding::new(binding.clone(), history.clone());
    let layout = derive_history_layout(context, &round_binding, index, state.len() as u64)?;
    let frame = RoundFrame::new(context, &round_binding, &layout, index, state)?;
    let successor = hash_bytes(
        context.fields().state_algorithm,
        DomainId::HistoryRoundFrame,
        &frame.to_bytes()?,
    )?;
    let next_history = history_step(context, binding, history, index, state)?;
    Ok((layout, successor.to_vec(), next_history))
}

pub struct DeepTransition {
    pub layout: HistoryLayoutPlan,
    pub branches: Vec<Vec<u8>>,
    pub state: Vec<u8>,
    pub history: HistoryCommitment,
}
pub fn history_deep_transition(
    context: &Context,
    prepared: &PreparedBinding,
    index: u64,
    state: &[u8],
    history: &HistoryCommitment,
    backend: &dyn DeepBranchBackend,
) -> Result<DeepTransition> {
    if context.fields().round_profile == RoundProfileId::WideOnce {
        return Err(Error::InvalidInput("context is not a history Deep suite"));
    }
    let token = CancellationToken::new();
    let mut session = BackendEvaluation::new(backend, &token);
    let next = super::transition(context, prepared, index, state, history, &mut session)?;
    session.finish()?;
    Ok(DeepTransition {
        layout: next.layout,
        branches: next.branches,
        state: next.state,
        history: next.history,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Suite, rounds::evaluate::evaluate, sources::BytesSource};
    #[test]
    fn functional_helpers_match_the_existing_evaluator_without_source_provenance_claims() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let context = Context::for_suite(suite, b"compat helpers", b"", b"").unwrap();
            let source = BytesSource::new(b"message".to_vec());
            let original = evaluate(&context, &source, None, None, true).unwrap();
            let setup = base_setup(&context, &source, &CancellationToken::new()).unwrap();
            let trace = original.trace().unwrap();
            assert_eq!(setup.prepared, *original.prepared());
            assert_eq!(setup.parameters, *original.parameters());
            assert_eq!(setup.init_layout, *trace.init_layout());
            assert_eq!(setup.state, trace.states()[0]);
            assert_eq!(setup.history, trace.histories()[0]);
            if suite == Suite::Wide {
                let (layout, state, history) = history_wide_transition(
                    &context,
                    &setup.prepared,
                    0,
                    &setup.state,
                    &setup.history,
                )
                .unwrap();
                assert_eq!(layout, trace.round_layouts()[0]);
                assert_eq!(state, trace.states()[1]);
                assert_eq!(history, trace.histories()[1]);
            } else {
                let next = history_deep_transition(
                    &context,
                    &setup.prepared,
                    0,
                    &setup.state,
                    &setup.history,
                    &SERIAL_DEEP_BRANCH_BACKEND,
                )
                .unwrap();
                assert_eq!(next.layout, trace.round_layouts()[0]);
                assert_eq!(next.state, trace.states()[1]);
                assert_eq!(next.history, trace.histories()[1]);
                assert_eq!(next.branches, trace.branch_outputs()[0]);
            }
        }
    }
}
