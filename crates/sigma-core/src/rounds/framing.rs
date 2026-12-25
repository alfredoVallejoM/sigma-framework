//! Validated history-feedback frames, with streaming INIT source verification.

use crate::{
    Context, Error, Result,
    binding::{history::RoundBinding, prepare::PreparedBinding},
    layout::{
        HistoryLayoutPlan, LayoutPlan, derive_history_layout, derive_layout,
        history::validate_round_binding, iter_placed_binding, place_round_binding,
        placed_binding_length, schedule::validate_persistent_binding,
    },
    sources::{CanonicalSource, replay},
    spec::{
        codec::encode_bytes_sequence,
        ids::{AlgorithmId, DomainId, LayoutKind, RoundProfileId},
        transcript::{TranscriptSink, TranscriptWriter, encode_transcript},
    },
};
use sha2::{Digest, Sha256};

#[doc(hidden)]
pub mod owned;

pub const MAX_MATERIALIZED_FRAME: u64 = 1 << 20;

struct BorrowedSink<'a, S: ?Sized>(&'a mut S);
impl<S: TranscriptSink + ?Sized> TranscriptSink for BorrowedSink<'_, S> {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        self.0.update(data)
    }
}

pub struct InitFrame<'a> {
    context: &'a Context,
    prepared: &'a PreparedBinding,
    layout: &'a LayoutPlan,
    source: &'a dyn CanonicalSource,
}

impl<'a> InitFrame<'a> {
    pub fn new(
        context: &'a Context,
        prepared: &'a PreparedBinding,
        layout: &'a LayoutPlan,
        source: &'a dyn CanonicalSource,
    ) -> Result<Self> {
        validate_persistent_binding(context, prepared.binding())?;
        if layout.kind() != LayoutKind::Init {
            return Err(Error::InvalidInput("init frame requires INIT layout"));
        }
        let length = source.byte_length()?;
        if layout.base_length() != length {
            return Err(Error::InvalidInput(
                "init layout length does not match source",
            ));
        }
        if prepared.binding().cardinality().byte_length() != length {
            return Err(Error::InvalidInput(
                "binding cardinality does not match source",
            ));
        }
        if *layout != derive_layout(context, prepared.binding(), LayoutKind::Init, 0, length)? {
            return Err(Error::InvalidInput(
                "layout is not canonical for context and binding",
            ));
        }
        Ok(Self {
            context,
            prepared,
            layout,
            source,
        })
    }
    pub fn encoded_length(&self) -> Result<u64> {
        [
            12u64,
            10,
            self.context.to_bytes()?.len() as u64,
            10,
            self.layout.to_bytes()?.len() as u64,
            10,
            placed_binding_length(self.prepared.binding(), self.layout)?,
        ]
        .into_iter()
        .try_fold(0u64, |total, length| {
            total
                .checked_add(length)
                .ok_or(Error::LimitExceeded("init frame encoded length"))
        })
    }
    /// A failed write leaves a partial borrowed sink; the caller must abort it.
    pub fn write_to<S: TranscriptSink + ?Sized>(&self, sink: &mut S) -> Result<()> {
        let mut source_digest = Sha256::new();
        let mut writer = TranscriptWriter::new(BorrowedSink(sink), DomainId::InitFrame)?;
        writer.write_bytes(1, &self.context.to_bytes()?)?;
        writer.write_bytes(2, &self.layout.to_bytes()?)?;
        let chunks = replay(self.source, self.context.fields().chunk_size as usize)?.map(|chunk| {
            let chunk = chunk?;
            source_digest.update(chunk.as_ref());
            Ok(chunk)
        });
        writer.write_field(
            3,
            placed_binding_length(self.prepared.binding(), self.layout)?,
            iter_placed_binding(Box::new(chunks), self.prepared.binding(), self.layout)?,
        )?;
        if source_digest.finalize().as_slice() != self.prepared.source_sha256() {
            return Err(Error::SourceChanged(
                "init source content does not match prepared binding",
            ));
        }
        writer.finish()
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        if self.encoded_length()? > MAX_MATERIALIZED_FRAME {
            return Err(Error::LimitExceeded(
                "init frame is too large to materialize",
            ));
        }
        let mut sink = Vec::new();
        self.write_to(&mut sink)?;
        Ok(sink)
    }
}

fn validate_state_frame(
    context: &Context,
    binding: &RoundBinding,
    layout: &HistoryLayoutPlan,
    round_index: u64,
    state: &[u8],
    vector: bool,
) -> Result<()> {
    validate_round_binding(context, binding)?;
    if binding.history().round_index() != round_index {
        return Err(Error::InvalidInput(
            "history and frame round indices differ",
        ));
    }
    let expected = if vector {
        context.fields().joint_algorithms.len() * 64
    } else {
        usize::from(context.fields().state_size)
    };
    if vector && state.is_empty() {
        return Err(Error::InvalidInput("vector must be non-empty bytes"));
    }
    if state.len() != expected {
        return Err(Error::InvalidInput(if vector {
            "vector width does not match joint algorithms"
        } else {
            "state size does not match context"
        }));
    }
    if layout.base_length() != state.len() as u64 {
        return Err(Error::InvalidInput(if vector {
            "layout length does not match vector"
        } else {
            "layout length does not match state"
        }));
    }
    if *layout != derive_history_layout(context, binding, round_index, state.len() as u64)? {
        return Err(Error::InvalidInput(
            "history layout is not canonical for round binding",
        ));
    }
    Ok(())
}

#[derive(Clone, Debug)]
pub struct RoundFrame<'a> {
    context: &'a Context,
    binding: &'a RoundBinding,
    layout: &'a HistoryLayoutPlan,
    round_index: u64,
    state: &'a [u8],
}

impl<'a> RoundFrame<'a> {
    pub fn new(
        context: &'a Context,
        binding: &'a RoundBinding,
        layout: &'a HistoryLayoutPlan,
        round_index: u64,
        state: &'a [u8],
    ) -> Result<Self> {
        validate_state_frame(context, binding, layout, round_index, state, false)?;
        Ok(Self {
            context,
            binding,
            layout,
            round_index,
            state,
        })
    }
    pub fn context(&self) -> &Context {
        self.context
    }
    pub fn round_index(&self) -> u64 {
        self.round_index
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_transcript(
            DomainId::HistoryRoundFrame,
            [
                (1, self.context.to_bytes()?.as_slice()),
                (2, self.round_index.to_be_bytes().as_slice()),
                (3, self.layout.to_bytes()?.as_slice()),
                (
                    4,
                    place_round_binding(self.state, self.binding, self.layout)?.as_slice(),
                ),
            ],
        )
    }
    pub fn write_to<S: TranscriptSink + ?Sized>(&self, sink: &mut S) -> Result<()> {
        sink.update(&self.to_bytes()?)
    }
}

#[derive(Clone, Debug)]
pub struct VectorRoundFrame<'a> {
    context: &'a Context,
    binding: &'a RoundBinding,
    layout: &'a HistoryLayoutPlan,
    round_index: u64,
    vector: &'a [u8],
}

impl<'a> VectorRoundFrame<'a> {
    pub fn new(
        context: &'a Context,
        binding: &'a RoundBinding,
        layout: &'a HistoryLayoutPlan,
        round_index: u64,
        vector: &'a [u8],
    ) -> Result<Self> {
        validate_state_frame(context, binding, layout, round_index, vector, true)?;
        Ok(Self {
            context,
            binding,
            layout,
            round_index,
            vector,
        })
    }
    pub fn context(&self) -> &Context {
        self.context
    }
    pub fn round_index(&self) -> u64 {
        self.round_index
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_transcript(
            DomainId::HistoryVectorRoundFrame,
            [
                (1, self.context.to_bytes()?.as_slice()),
                (2, self.round_index.to_be_bytes().as_slice()),
                (3, self.layout.to_bytes()?.as_slice()),
                (
                    4,
                    place_round_binding(self.vector, self.binding, self.layout)?.as_slice(),
                ),
            ],
        )
    }
    pub fn write_to<S: TranscriptSink + ?Sized>(&self, sink: &mut S) -> Result<()> {
        sink.update(&self.to_bytes()?)
    }
}

#[derive(Clone, Debug)]
pub enum StateFrame<'a> {
    Scalar(RoundFrame<'a>),
    Vector(VectorRoundFrame<'a>),
}

impl StateFrame<'_> {
    fn context(&self) -> &Context {
        match self {
            Self::Scalar(frame) => frame.context(),
            Self::Vector(frame) => frame.context(),
        }
    }
    fn round_index(&self) -> u64 {
        match self {
            Self::Scalar(frame) => frame.round_index(),
            Self::Vector(frame) => frame.round_index(),
        }
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        match self {
            Self::Scalar(frame) => frame.to_bytes(),
            Self::Vector(frame) => frame.to_bytes(),
        }
    }
}

#[derive(Clone, Debug)]
pub struct DeepBranchFrame<'a> {
    context: &'a Context,
    round_index: u64,
    branch_index: usize,
    algorithm: AlgorithmId,
    state_frame: StateFrame<'a>,
}

impl<'a> DeepBranchFrame<'a> {
    pub fn new(
        context: &'a Context,
        round_index: u64,
        branch_index: usize,
        algorithm: AlgorithmId,
        state_frame: StateFrame<'a>,
    ) -> Result<Self> {
        if branch_index >= context.fields().joint_algorithms.len() {
            return Err(Error::InvalidInput("branch_index is out of range"));
        }
        if context.fields().joint_algorithms[branch_index] != algorithm {
            return Err(Error::InvalidInput(
                "branch algorithm does not match context",
            ));
        }
        match (context.fields().round_profile, &state_frame) {
            (RoundProfileId::Deep, StateFrame::Scalar(_))
            | (RoundProfileId::DeepVector, StateFrame::Vector(_)) => {}
            (RoundProfileId::Deep | RoundProfileId::DeepVector, _) => {
                return Err(Error::InvalidInput(
                    "state_frame has the wrong type for the Deep profile",
                ));
            }
            _ => {
                return Err(Error::InvalidInput(
                    "history branch frame requires a Deep profile",
                ));
            }
        }
        if state_frame.context() != context {
            return Err(Error::InvalidInput(
                "state frame context differs from branch context",
            ));
        }
        if state_frame.round_index() != round_index {
            return Err(Error::InvalidInput(
                "state frame round differs from branch round",
            ));
        }
        Ok(Self {
            context,
            round_index,
            branch_index,
            algorithm,
            state_frame,
        })
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        self.encode_parts(&self.context.to_bytes()?, &self.state_frame.to_bytes()?)
    }

    /// The context and state are immutable within a round. Serialize them once,
    /// keeping per-branch validation and independently owned output buffers.
    pub(super) fn map_round<T>(
        context: &'a Context,
        index: u64,
        frame: StateFrame<'a>,
        mut emit: impl FnMut(u16, AlgorithmId, Vec<u8>) -> Result<T>,
    ) -> Result<Vec<T>> {
        let context_bytes = context.to_bytes()?;
        let state_bytes = frame.to_bytes()?;
        context
            .fields()
            .joint_algorithms
            .iter()
            .enumerate()
            .map(|(position, &algorithm)| {
                let branch = Self::new(context, index, position, algorithm, frame.clone())?;
                let payload = branch.encode_parts(&context_bytes, &state_bytes)?;
                emit(position as u16, algorithm, payload)
            })
            .collect()
    }

    fn encode_parts(&self, context: &[u8], state: &[u8]) -> Result<Vec<u8>> {
        encode_transcript(
            DomainId::HistoryDeepBranchFrame,
            [
                (1, context),
                (2, self.round_index.to_be_bytes().as_slice()),
                (3, (self.branch_index as u16).to_be_bytes().as_slice()),
                (4, u16::from(self.algorithm).to_be_bytes().as_slice()),
                (5, state),
            ],
        )
    }
    pub fn write_to<S: TranscriptSink + ?Sized>(&self, sink: &mut S) -> Result<()> {
        sink.update(&self.to_bytes()?)
    }
}

#[derive(Clone, Debug)]
pub struct DeepFoldFrame<'a> {
    context: &'a Context,
    round_index: u64,
    branches: &'a [Vec<u8>],
}

impl<'a> DeepFoldFrame<'a> {
    pub fn new(context: &'a Context, round_index: u64, branches: &'a [Vec<u8>]) -> Result<Self> {
        if context.fields().round_profile != RoundProfileId::Deep {
            return Err(Error::InvalidInput(
                "history fold frame requires Deep scalar profile",
            ));
        }
        if branches.len() != context.fields().joint_algorithms.len() {
            return Err(Error::InvalidInput("branches must match joint algorithms"));
        }
        if branches.iter().any(|branch| branch.len() != 64) {
            return Err(Error::InvalidInput(
                "branch width does not match algorithm output size",
            ));
        }
        Ok(Self {
            context,
            round_index,
            branches,
        })
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        let branches = self.branches.iter().map(Vec::as_slice).collect::<Vec<_>>();
        encode_transcript(
            DomainId::HistoryDeepFold,
            [
                (1, self.context.to_bytes()?.as_slice()),
                (2, self.round_index.to_be_bytes().as_slice()),
                (3, encode_bytes_sequence(&branches)?.as_slice()),
            ],
        )
    }
    pub fn write_to<S: TranscriptSink + ?Sized>(&self, sink: &mut S) -> Result<()> {
        sink.update(&self.to_bytes()?)
    }
}
