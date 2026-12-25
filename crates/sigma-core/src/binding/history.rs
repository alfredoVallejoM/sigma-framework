//! Functional history commitments and effective round bindings.

use super::types::PersistentBinding;
use crate::{
    Context, Error, Result,
    crypto::hash_bytes,
    instrumentation::{Phase, phase},
    spec::{
        codec::{decode_record, encode_record},
        encoding::decode_uint,
        ids::{AlgorithmId, DomainId, TrajectoryProfileId},
        transcript::encode_transcript,
    },
};

pub const HISTORY_ALGORITHM: AlgorithmId = AlgorithmId::Sha3_512;

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct HistoryCommitment {
    round_index: u64,
    digest: [u8; 64],
}

impl HistoryCommitment {
    pub fn new(round_index: u64, digest: &[u8]) -> Result<Self> {
        Ok(Self {
            round_index,
            digest: digest.try_into().map_err(|_| {
                Error::InvalidInput("history digest must match algorithm output size")
            })?,
        })
    }
    pub fn round_index(&self) -> u64 {
        self.round_index
    }
    pub fn digest(&self) -> &[u8; 64] {
        &self.digest
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_record(
            b"SIG3HIST",
            &[(1, &self.round_index.to_be_bytes()), (2, &self.digest)],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIG3HIST", &[1, 2], None)?;
        Self::new(decode_uint(fields[&1], 8)?, fields[&2])
            .map_err(|_| Error::Decode("invalid history commitment"))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct RoundBinding {
    persistent: PersistentBinding,
    history: HistoryCommitment,
}

impl RoundBinding {
    pub fn new(persistent: PersistentBinding, history: HistoryCommitment) -> Self {
        Self {
            persistent,
            history,
        }
    }
    pub fn persistent(&self) -> &PersistentBinding {
        &self.persistent
    }
    pub fn history(&self) -> &HistoryCommitment {
        &self.history
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_record(
            b"SIG3RDBD",
            &[
                (1, &self.persistent.to_bytes()?),
                (2, &self.history.to_bytes()?),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIG3RDBD", &[1, 2], None)?;
        Ok(Self::new(
            PersistentBinding::from_bytes(fields[&1])?,
            HistoryCommitment::from_bytes(fields[&2])?,
        ))
    }
}

fn validate_history_context(context: &Context, binding: &PersistentBinding) -> Result<()> {
    if context.fields().trajectory_profile != TrajectoryProfileId::HistoryFeedback {
        return Err(Error::InvalidInput("context does not use history feedback"));
    }
    if binding.anchor().suite_id() != context.fields().suite_id {
        return Err(Error::InvalidInput("binding and context suites differ"));
    }
    Ok(())
}

pub fn history_seed(context: &Context, binding: &PersistentBinding) -> Result<HistoryCommitment> {
    let _phase = phase(Phase::History);
    validate_history_context(context, binding)?;
    let transcript = encode_transcript(
        DomainId::HistorySeed,
        [
            (1, context.to_bytes()?.as_slice()),
            (2, binding.to_bytes()?.as_slice()),
        ],
    )?;
    HistoryCommitment::new(
        0,
        &hash_bytes(HISTORY_ALGORITHM, DomainId::HistorySeed, &transcript)?,
    )
}

pub fn history_step(
    context: &Context,
    binding: &PersistentBinding,
    history: &HistoryCommitment,
    round_index: u64,
    state: &[u8],
) -> Result<HistoryCommitment> {
    let _phase = phase(Phase::History);
    validate_history_context(context, binding)?;
    let next = round_index
        .checked_add(1)
        .ok_or(Error::InvalidInput("round_index is out of range"))?;
    if history.round_index != round_index {
        return Err(Error::InvalidInput(
            "history does not belong to round_index",
        ));
    }
    if state.len() != usize::from(context.fields().state_size) {
        return Err(Error::InvalidInput("state width does not match context"));
    }
    let transcript = encode_transcript(
        DomainId::HistoryStep,
        [
            (1, context.to_bytes()?.as_slice()),
            (2, binding.to_bytes()?.as_slice()),
            (3, round_index.to_be_bytes().as_slice()),
            (4, history.to_bytes()?.as_slice()),
            (5, state),
        ],
    )?;
    HistoryCommitment::new(
        next,
        &hash_bytes(HISTORY_ALGORITHM, DomainId::HistoryStep, &transcript)?,
    )
}
