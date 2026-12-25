//! Public operations share the canonical evaluator and source policies.

use std::{io::Read, path::Path};

pub use crate::{
    Context, Suite,
    outputs::{Digest, StructureVerification, verify_structure},
    sources::{Checkpoint, Hasher},
};
use crate::{
    Result,
    backends::DeepBranchBackend,
    outputs::{digest_from_evaluation, verify_full},
    rounds::{
        control::CancellationToken,
        evaluate::{Evaluation, evaluate as evaluate_source, evaluate_bytes},
    },
    sources::{CanonicalSource, FileOptions, SourcePolicy},
};

pub fn evaluate(
    context: &Context,
    source: &dyn CanonicalSource,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
) -> Result<Evaluation> {
    evaluate_source(context, source, backend, cancellation, true)
}

pub fn hash_bytes(
    context: &Context,
    message: &[u8],
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
) -> Result<Digest> {
    digest_from_evaluation(&evaluate_bytes(
        context,
        message,
        backend,
        cancellation,
        false,
    )?)
}

pub fn hash_file(
    context: &Context,
    path: impl AsRef<Path>,
    options: FileOptions,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
) -> Result<Digest> {
    crate::sources::digest_file(context, path, options, backend, cancellation)
}

pub fn hash_reader(
    context: &Context,
    reader: &mut dyn Read,
    policy: SourcePolicy,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
) -> Result<Digest> {
    digest_from_evaluation(&crate::sources::evaluate_reader(
        context,
        reader,
        policy,
        backend,
        cancellation,
        false,
    )?)
}

pub fn verify(
    source: &dyn CanonicalSource,
    digest: &Digest,
    expected_context: &Context,
) -> Result<bool> {
    verify_full(source, digest, expected_context, None)
}
