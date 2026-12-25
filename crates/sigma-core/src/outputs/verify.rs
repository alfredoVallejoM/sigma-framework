//! Parsing and message verification deliberately return different result types.

use subtle::ConstantTimeEq;

use super::{Digest, ExplicitAuditEvidence, digest_from_evaluation};
use crate::rounds::{control::CancellationToken, evaluate::evaluate, trajectory::Evaluation};
use crate::sources::CanonicalSource;
use crate::{Context, Result};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct StructureVerification {
    evidence: Digest,
}

impl StructureVerification {
    pub fn evidence(&self) -> &Digest {
        &self.evidence
    }
    pub fn structure_valid(&self) -> bool {
        true
    }
    pub fn message_binding_verified(&self) -> bool {
        false
    }
}

pub fn verify_structure(data: &[u8]) -> Result<StructureVerification> {
    Ok(StructureVerification {
        evidence: Digest::from_bytes(data)?,
    })
}

pub fn verify_prepared(evaluation: &Evaluation, evidence: &Digest) -> Result<bool> {
    let expected = digest_from_evaluation(evaluation)?.to_bytes()?;
    Ok(bool::from(expected.ct_eq(&evidence.to_bytes()?)))
}

pub fn verify_full(
    source: &dyn CanonicalSource,
    evidence: &Digest,
    expected_context: &Context,
    cancel: Option<&CancellationToken>,
) -> Result<bool> {
    if evidence.context() != expected_context {
        return Ok(false);
    }
    let evaluation = evaluate(expected_context, source, None, cancel, false)?;
    verify_prepared(&evaluation, evidence)
}

pub fn verify_explicit_full(
    source: &dyn CanonicalSource,
    evidence: &ExplicitAuditEvidence,
    expected_context: &Context,
    cancel: Option<&CancellationToken>,
) -> Result<bool> {
    if evidence.digest().context() != expected_context {
        return Ok(false);
    }
    let evaluation = evaluate(expected_context, source, None, cancel, false)?;
    let actual_binding = evaluation.prepared().binding().to_bytes()?;
    Ok(
        bool::from(actual_binding.ct_eq(&evidence.binding().to_bytes()?))
            && verify_prepared(&evaluation, evidence.digest())?,
    )
}
