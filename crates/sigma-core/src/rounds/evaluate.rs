//! Dispatch only the three registered construction profiles.

use crate::{
    Context, Error, Result,
    backends::{DeepBranchBackend, SERIAL_DEEP_BRANCH_BACKEND},
    rounds::{
        control::CancellationToken,
        trajectory::{evaluate_deep, evaluate_deep_vector, evaluate_wide},
    },
    sources::{BytesSource, CanonicalSource},
    spec::ids::RoundProfileId,
};

pub use crate::rounds::trajectory::{Evaluation, TrajectoryTrace};

pub fn evaluate(
    context: &Context,
    source: &dyn CanonicalSource,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    match context.fields().round_profile {
        RoundProfileId::WideOnce => {
            if backend.is_some() {
                return Err(Error::InvalidInput(
                    "Wide does not accept a Deep branch backend",
                ));
            }
            evaluate_wide(context, source, cancellation, retain_trace)
        }
        RoundProfileId::Deep => evaluate_deep(
            context,
            source,
            backend.unwrap_or(&SERIAL_DEEP_BRANCH_BACKEND),
            cancellation,
            retain_trace,
        ),
        RoundProfileId::DeepVector => evaluate_deep_vector(
            context,
            source,
            backend.unwrap_or(&SERIAL_DEEP_BRANCH_BACKEND),
            cancellation,
            retain_trace,
        ),
    }
}

pub fn evaluate_bytes(
    context: &Context,
    message: &[u8],
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    evaluate(
        context,
        &BytesSource::new(message.to_vec()),
        backend,
        cancellation,
        retain_trace,
    )
}
