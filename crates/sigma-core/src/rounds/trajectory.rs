//! Causal history trajectories with either a full trace or only the public window.

#[doc(hidden)]
pub mod compat;
pub mod snapshot;

use crate::{
    Context, Error, Result,
    backends::{BackendEvaluation, DeepBranchBackend, DeepBranchTask, SERIAL_DEEP_BRANCH_BACKEND},
    binding::{
        PreparedBinding, PublicTrajectoryHeader, TrajectoryParameters, TrajectoryWindow,
        derive_trajectory_parameters,
        history::{HistoryCommitment, RoundBinding, history_seed, history_step},
        prepare_input,
    },
    crypto::primitives::{HashAccumulator, hash_bytes},
    instrumentation::{Phase, phase},
    layout::{
        LayoutPlan,
        history::{HistoryLayoutPlan, derive_history_layout},
        schedule::derive_layout,
    },
    rounds::{
        control::{CancellableSource, CancellationToken},
        framing::{
            DeepBranchFrame, DeepFoldFrame, InitFrame, RoundFrame, StateFrame, VectorRoundFrame,
        },
    },
    sources::CanonicalSource,
    spec::{
        ids::{DomainId, LayoutKind, RoundProfileId, TrajectoryProfileId},
        transcript::TranscriptSink,
    },
};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct TrajectoryTrace {
    init_layout: LayoutPlan,
    round_layouts: Vec<HistoryLayoutPlan>,
    histories: Vec<HistoryCommitment>,
    states: Vec<Vec<u8>>,
    branch_outputs: Vec<Vec<Vec<u8>>>,
}

impl TrajectoryTrace {
    pub fn init_layout(&self) -> &LayoutPlan {
        &self.init_layout
    }
    pub fn round_layouts(&self) -> &[HistoryLayoutPlan] {
        &self.round_layouts
    }
    pub fn histories(&self) -> &[HistoryCommitment] {
        &self.histories
    }
    pub fn states(&self) -> &[Vec<u8>] {
        &self.states
    }
    pub fn branch_outputs(&self) -> &[Vec<Vec<u8>>] {
        &self.branch_outputs
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Evaluation {
    context: Context,
    prepared: PreparedBinding,
    parameters: TrajectoryParameters,
    header: PublicTrajectoryHeader,
    window: TrajectoryWindow,
    trace: Option<TrajectoryTrace>,
}

impl Evaluation {
    /// Transfer the public output without copying a retained history or window.
    /// Use digest_from_evaluation when the caller still needs the evaluation.
    pub fn into_digest(self) -> Result<crate::outputs::Digest> {
        crate::outputs::Digest::new(self.context, self.header, self.window)
    }

    pub fn context(&self) -> &Context {
        &self.context
    }
    pub fn prepared(&self) -> &PreparedBinding {
        &self.prepared
    }
    pub fn parameters(&self) -> &TrajectoryParameters {
        &self.parameters
    }
    pub fn header(&self) -> &PublicTrajectoryHeader {
        &self.header
    }
    pub fn window(&self) -> &TrajectoryWindow {
        &self.window
    }
    pub fn trace(&self) -> Option<&TrajectoryTrace> {
        self.trace.as_ref()
    }

    fn validate_common_trace(&self) -> Result<(&TrajectoryTrace, usize)> {
        require_history_context(&self.context, None)?;
        let trace = self
            .trace
            .as_ref()
            .ok_or(Error::InvalidState("full trace was not retained"))?;
        let binding = self.prepared.binding();
        if derive_trajectory_parameters(&self.context, binding)? != self.parameters {
            return Err(Error::InvalidInput(
                "parameters do not match context and persistent binding",
            ));
        }
        let expected_init = derive_layout(
            &self.context,
            binding,
            LayoutKind::Init,
            0,
            binding.cardinality().byte_length(),
        )?;
        if trace.init_layout != expected_init {
            return Err(Error::InvalidInput(
                "init layout does not match persistent binding",
            ));
        }
        let expected_count = self
            .parameters
            .target_round()
            .checked_add(self.parameters.state_count())
            .and_then(|count| usize::try_from(count).ok())
            .ok_or(Error::InvalidInput("trace length overflows platform size"))?;
        if trace.states.len() != expected_count {
            return Err(Error::InvalidInput("trace does not cover requested window"));
        }
        if trace.histories.len() != trace.states.len() {
            return Err(Error::InvalidInput("one causal history required per state"));
        }
        if trace.round_layouts.len() != trace.states.len() - 1 {
            return Err(Error::InvalidInput(
                "one history layout required per transition",
            ));
        }
        if trace
            .states
            .iter()
            .any(|state| state.len() != usize::from(self.context.fields().state_size))
        {
            return Err(Error::InvalidInput(
                "trace contains a state with incorrect width",
            ));
        }
        if trace.histories[0] != history_seed(&self.context, binding)? {
            return Err(Error::InvalidInput(
                "genesis history does not match persistent binding",
            ));
        }
        let expected_header = make_header(&self.prepared, &self.parameters)?;
        if self.header != expected_header {
            return Err(Error::InvalidInput(
                "header does not match persistent binding",
            ));
        }
        let start = usize::try_from(self.parameters.target_round())
            .map_err(|_| Error::InvalidInput("window index overflows platform size"))?;
        let expected_window =
            TrajectoryWindow::new(self.parameters, trace.states[start..].to_vec())?;
        if self.window != expected_window {
            return Err(Error::InvalidInput("window does not match trace tail"));
        }
        Ok((trace, expected_count))
    }

    /// Validate retained transitions without a source; this does not authenticate INIT's message.
    pub fn validate_trace(&self) -> Result<()> {
        let (trace, expected_count) = self.validate_common_trace()?;
        let deep = self.context.fields().round_profile != RoundProfileId::WideOnce;
        if deep && trace.branch_outputs.len() != trace.round_layouts.len() {
            return Err(Error::InvalidInput(
                "one branch set required per transition",
            ));
        }
        if !deep && !trace.branch_outputs.is_empty() {
            return Err(Error::InvalidInput(
                "wide trace cannot contain branch outputs",
            ));
        }
        let cancellation = CancellationToken::new();
        let mut backend = BackendEvaluation::new(&SERIAL_DEEP_BRANCH_BACKEND, &cancellation);
        for index in 0..expected_count - 1 {
            let transition = transition(
                &self.context,
                &self.prepared,
                index as u64,
                &trace.states[index],
                &trace.histories[index],
                &mut backend,
            )?;
            if transition.layout != trace.round_layouts[index] {
                return Err(Error::InvalidInput(
                    "history layout does not match trajectory",
                ));
            }
            if deep && transition.branches != trace.branch_outputs[index] {
                return Err(Error::InvalidInput(
                    "branch outputs do not match history tasks",
                ));
            }
            if transition.state != trace.states[index + 1] {
                return Err(Error::InvalidInput(
                    "state transition does not match history frame",
                ));
            }
            if transition.history != trace.histories[index + 1] {
                return Err(Error::InvalidInput(
                    "history transition does not match causal step",
                ));
            }
        }
        backend.finish()?;
        Ok(())
    }
}

fn require_history_context(context: &Context, profile: Option<RoundProfileId>) -> Result<()> {
    if context.fields().trajectory_profile != TrajectoryProfileId::HistoryFeedback {
        return Err(Error::InvalidInput("context does not use history feedback"));
    }
    if profile.is_some_and(|profile| profile != context.fields().round_profile) {
        return Err(Error::InvalidInput("context has the wrong round profile"));
    }
    Ok(())
}

struct HashFanout<'a>(&'a mut [HashAccumulator]);

impl TranscriptSink for HashFanout<'_> {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        for sink in self.0.iter_mut() {
            sink.update(data)?;
        }
        Ok(())
    }
}

fn initial_state(
    context: &Context,
    prepared: &PreparedBinding,
    layout: &LayoutPlan,
    source: &dyn CanonicalSource,
) -> Result<Vec<u8>> {
    let _phase = phase(Phase::Init);
    let frame = InitFrame::new(context, prepared, layout, source)?;
    if context.fields().round_profile != RoundProfileId::DeepVector {
        let mut accumulator =
            HashAccumulator::new(context.fields().state_algorithm, DomainId::InitFrame)?;
        frame.write_to(&mut accumulator)?;
        return Ok(accumulator.digest()?.to_vec());
    }
    let mut accumulators = context
        .fields()
        .joint_algorithms
        .iter()
        .map(|&algorithm| HashAccumulator::new(algorithm, DomainId::InitFrame))
        .collect::<Result<Vec<_>>>()?;
    frame.write_to(&mut HashFanout(&mut accumulators))?;
    let mut state = Vec::with_capacity(usize::from(context.fields().state_size));
    for accumulator in &mut accumulators {
        state.extend_from_slice(&accumulator.digest()?);
    }
    Ok(state)
}

fn make_header(
    prepared: &PreparedBinding,
    parameters: &TrajectoryParameters,
) -> Result<PublicTrajectoryHeader> {
    let binding = prepared.binding();
    PublicTrajectoryHeader::new(
        *binding.cardinality(),
        binding.anchor().clone(),
        binding.length_signature().clone(),
        *parameters,
    )
}

struct Transition {
    layout: HistoryLayoutPlan,
    state: Vec<u8>,
    history: HistoryCommitment,
    branches: Vec<Vec<u8>>,
}

fn transition(
    context: &Context,
    prepared: &PreparedBinding,
    index: u64,
    state: &[u8],
    history: &HistoryCommitment,
    backend: &mut BackendEvaluation<'_>,
) -> Result<Transition> {
    let _phase = phase(Phase::Rounds);
    let binding = prepared.binding();
    let round_binding = RoundBinding::new(binding.clone(), history.clone());
    let layout = derive_history_layout(context, &round_binding, index, state.len() as u64)?;
    let (successor, branches) = match context.fields().round_profile {
        RoundProfileId::WideOnce => {
            let frame = RoundFrame::new(context, &round_binding, &layout, index, state)?;
            let successor = hash_bytes(
                context.fields().state_algorithm,
                DomainId::HistoryRoundFrame,
                &frame.to_bytes()?,
            )?;
            (successor.to_vec(), Vec::new())
        }
        profile => {
            let tasks = compat::history_deep_tasks(context, &round_binding, index, state, &layout)?;
            let branches = {
                let _phase = phase(Phase::Branches);
                backend
                    .execute(index, &tasks)?
                    .into_iter()
                    .map(|result| result.into_value())
                    .collect::<Vec<_>>()
            };
            let successor = if profile == RoundProfileId::Deep {
                let _phase = phase(Phase::Fold);
                let fold = DeepFoldFrame::new(context, index, &branches)?;
                hash_bytes(
                    context.fields().state_algorithm,
                    DomainId::HistoryDeepFold,
                    &fold.to_bytes()?,
                )?
                .to_vec()
            } else {
                branches.concat()
            };
            (successor, branches)
        }
    };
    if successor.len() != usize::from(context.fields().state_size) {
        return Err(Error::InvalidState(
            "history successor width does not match suite",
        ));
    }
    let next_history = history_step(context, binding, history, index, state)?;
    Ok(Transition {
        layout,
        state: successor,
        history: next_history,
        branches,
    })
}

fn evaluate_profile(
    context: &Context,
    source: &dyn CanonicalSource,
    backend: &dyn DeepBranchBackend,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    require_history_context(context, None)?;
    let default_token = CancellationToken::new();
    let token = cancellation.unwrap_or(&default_token);
    token.raise_if_cancelled()?;
    let mut backend = BackendEvaluation::new(backend, token);
    let compat::BaseSetup {
        prepared,
        parameters,
        init_layout,
        mut state,
        mut history,
    } = compat::base_setup(context, source, token)?;
    let mut trace = retain_trace.then(|| TrajectoryTrace {
        init_layout,
        round_layouts: Vec::new(),
        histories: vec![history.clone()],
        states: vec![state.clone()],
        branch_outputs: Vec::new(),
    });
    let mut window_states = Vec::with_capacity(parameters.state_count() as usize);
    let count = parameters
        .target_round()
        .checked_add(parameters.state_count())
        .and_then(|value| value.checked_sub(1))
        .ok_or(Error::LimitExceeded("trajectory transition count overflow"))?;
    for index in 0..count {
        token.raise_if_cancelled()?;
        let next = transition(context, &prepared, index, &state, &history, &mut backend)?;
        token.raise_if_cancelled()?;
        state = next.state;
        history = next.history;
        if let Some(trace) = &mut trace {
            trace.round_layouts.push(next.layout);
            trace.histories.push(history.clone());
            trace.states.push(state.clone());
            if context.fields().round_profile != RoundProfileId::WideOnce {
                trace.branch_outputs.push(next.branches);
            }
        }
        if index + 1 >= parameters.target_round() {
            window_states.push(state.clone());
        }
    }
    let header = make_header(&prepared, &parameters)?;
    let window = TrajectoryWindow::new(parameters, window_states)?;
    token.raise_if_cancelled()?;
    backend.finish()?;
    token.raise_if_cancelled()?;
    Ok(Evaluation {
        context: context.clone(),
        prepared,
        parameters,
        header,
        window,
        trace,
    })
}

pub fn evaluate_wide(
    context: &Context,
    source: &dyn CanonicalSource,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    require_history_context(context, Some(RoundProfileId::WideOnce))?;
    evaluate_profile(
        context,
        source,
        &SERIAL_DEEP_BRANCH_BACKEND,
        cancellation,
        retain_trace,
    )
}

pub fn evaluate_deep(
    context: &Context,
    source: &dyn CanonicalSource,
    backend: &dyn DeepBranchBackend,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    require_history_context(context, Some(RoundProfileId::Deep))?;
    evaluate_profile(context, source, backend, cancellation, retain_trace)
}

pub fn evaluate_deep_vector(
    context: &Context,
    source: &dyn CanonicalSource,
    backend: &dyn DeepBranchBackend,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    require_history_context(context, Some(RoundProfileId::DeepVector))?;
    evaluate_profile(context, source, backend, cancellation, retain_trace)
}

/// Wide evaluation from borrowed message bytes, including optional trace.
pub fn evaluate_wide_bytes(
    context: &Context,
    message: &[u8],
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    evaluate_wide(
        context,
        &crate::sources::SliceSource::new(message),
        cancellation,
        retain_trace,
    )
}

pub fn evaluate_deep_bytes(
    context: &Context,
    message: &[u8],
    backend: &dyn DeepBranchBackend,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    evaluate_deep(
        context,
        &crate::sources::SliceSource::new(message),
        backend,
        cancellation,
        retain_trace,
    )
}

pub fn evaluate_deep_vector_bytes(
    context: &Context,
    message: &[u8],
    backend: &dyn DeepBranchBackend,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    evaluate_deep_vector(
        context,
        &crate::sources::SliceSource::new(message),
        backend,
        cancellation,
        retain_trace,
    )
}

#[cfg(test)]
mod tests {
    use std::{borrow::Cow, cell::Cell};

    use super::*;
    use crate::{
        Suite,
        backends::DeepBranchResult,
        rounds::evaluate::{evaluate, evaluate_bytes},
        sources::{BytesSource, SourceChunks},
    };

    fn context(suite: Suite) -> Context {
        Context::for_suite(suite, b"trajectory-test", &[], &[]).unwrap()
    }

    struct Unreadable;
    impl CanonicalSource for Unreadable {
        fn byte_length(&self) -> Result<u64> {
            panic!("source must not be touched")
        }
        fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
            panic!("source must not be touched")
        }
    }

    #[test]
    fn cancelled_operation_and_wide_backend_rejection_do_not_read_source() {
        let token = CancellationToken::new();
        token.cancel();
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            assert!(matches!(
                evaluate(&context(suite), &Unreadable, None, Some(&token), true),
                Err(Error::Cancelled)
            ));
        }
        assert!(
            evaluate(
                &context(Suite::Wide),
                &Unreadable,
                Some(&SERIAL_DEEP_BRANCH_BACKEND),
                None,
                true
            )
            .is_err()
        );
        assert!(evaluate_wide(&context(Suite::Deep), &Unreadable, None, true).is_err());
        assert!(
            evaluate_deep(
                &context(Suite::DeepVector),
                &Unreadable,
                &SERIAL_DEEP_BRANCH_BACKEND,
                None,
                true
            )
            .is_err()
        );
    }

    struct ChangingThirdReplay(Cell<usize>);
    impl CanonicalSource for ChangingThirdReplay {
        fn byte_length(&self) -> Result<u64> {
            Ok(3)
        }
        fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
            let replay = self.0.get() + 1;
            self.0.set(replay);
            let data = if replay >= 3 { b"abd" } else { b"abc" };
            Ok(Box::new(std::iter::once(Ok(Cow::Owned(data.to_vec())))))
        }
    }

    #[test]
    fn changed_init_replay_cannot_publish_an_evaluation() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let source = ChangingThirdReplay(Cell::new(0));
            assert!(matches!(
                evaluate(&context(suite), &source, None, None, true),
                Err(Error::SourceChanged(_))
            ));
            assert_eq!(source.0.get(), 3);
        }
    }

    struct CancellingBackend(CancellationToken);
    impl DeepBranchBackend for CancellingBackend {
        fn name(&self) -> &str {
            "cancelling-extension"
        }
        fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
            let result = SERIAL_DEEP_BRANCH_BACKEND.execute(tasks)?;
            self.0.cancel();
            Ok(result)
        }
    }

    #[test]
    fn cancellation_from_a_backend_prevents_result_publication() {
        for suite in [Suite::Deep, Suite::DeepVector] {
            let token = CancellationToken::new();
            let backend = CancellingBackend(token.clone());
            let source = BytesSource::new(b"cancel-in-branch".to_vec());
            assert!(matches!(
                evaluate(
                    &context(suite),
                    &source,
                    Some(&backend),
                    Some(&token),
                    false
                ),
                Err(Error::Cancelled)
            ));
        }
    }

    #[test]
    fn explicit_validation_detects_inconsistent_retained_objects() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let original =
                evaluate_bytes(&context(suite), b"trace-validator", None, None, true).unwrap();
            original.validate_trace().unwrap();
            let mut changed_state = original.clone();
            changed_state.trace.as_mut().unwrap().states[1][0] ^= 1;
            assert!(changed_state.validate_trace().is_err());
            let mut missing_layout = original.clone();
            missing_layout.trace.as_mut().unwrap().round_layouts.pop();
            assert!(missing_layout.validate_trace().is_err());
            let mut missing_history = original.clone();
            missing_history.trace.as_mut().unwrap().histories.pop();
            assert!(missing_history.validate_trace().is_err());
            let mut changed_window = original.clone();
            let mut states = changed_window.window.states().to_vec();
            states[0][0] ^= 1;
            changed_window.window =
                TrajectoryWindow::new(changed_window.parameters, states).unwrap();
            assert!(changed_window.validate_trace().is_err());
            if suite != Suite::Wide {
                let mut changed_branch = original.clone();
                changed_branch.trace.as_mut().unwrap().branch_outputs[0][0][0] ^= 1;
                assert!(changed_branch.validate_trace().is_err());
            }
        }
    }
}
