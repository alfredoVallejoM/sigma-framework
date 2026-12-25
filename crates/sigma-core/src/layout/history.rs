//! Functional history-layout codecs, derivation and streaming placement.

use super::{
    placement::{PlacedChunks, PlacementEncoding, materialize},
    schedule::MAX_MATERIALIZED_PLACEMENT,
};
use crate::{
    Context, Error, Result,
    binding::{
        history::RoundBinding, parameters::sample_uniform, prepare::derive_length_signature,
    },
    crypto::ShakeReader,
    instrumentation::{Phase, phase},
    sources::SourceChunks,
    spec::{
        codec::{decode_record, encode_record},
        encoding::{decode_tlv, decode_uint, encode_tlv},
        ids::{DomainId, LayoutKind, RoundBindingFieldId, TrajectoryProfileId},
        transcript::encode_transcript,
    },
};
use std::borrow::Cow;

pub const ROUND_BINDING_FIELDS: [RoundBindingFieldId; 5] = [
    RoundBindingFieldId::Anchor,
    RoundBindingFieldId::Cardinality,
    RoundBindingFieldId::LengthSignature,
    RoundBindingFieldId::JointSignature,
    RoundBindingFieldId::History,
];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct HistoryLayoutPlacement {
    field: RoundBindingFieldId,
    slot: u64,
}

impl HistoryLayoutPlacement {
    pub fn new(field: RoundBindingFieldId, slot: u64) -> Self {
        Self { field, slot }
    }
    pub fn field(&self) -> RoundBindingFieldId {
        self.field
    }
    pub fn slot(&self) -> u64 {
        self.slot
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_record(
            b"SIG3HPLC",
            &[
                (1, &u16::from(self.field).to_be_bytes()),
                (2, &self.slot.to_be_bytes()),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIG3HPLC", &[1, 2], None)?;
        Ok(Self::new(
            RoundBindingFieldId::try_from(decode_uint(fields[&1], 2)? as u16)?,
            decode_uint(fields[&2], 8)?,
        ))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct HistoryLayoutPlan {
    round_index: u64,
    base_length: u64,
    placements: Vec<HistoryLayoutPlacement>,
}

impl HistoryLayoutPlan {
    pub fn new(
        round_index: u64,
        base_length: u64,
        placements: Vec<HistoryLayoutPlacement>,
    ) -> Result<Self> {
        if placements.len() != ROUND_BINDING_FIELDS.len()
            || ROUND_BINDING_FIELDS.iter().any(|field| {
                placements
                    .iter()
                    .filter(|item| item.field == *field)
                    .count()
                    != 1
            })
        {
            return Err(Error::InvalidInput(
                "history layout must contain every round binding field exactly once",
            ));
        }
        if placements.iter().any(|item| item.slot > base_length) {
            return Err(Error::InvalidInput("placement slot exceeds base length"));
        }
        if placements
            .windows(2)
            .any(|pair| (pair[0].slot, pair[0].field) > (pair[1].slot, pair[1].field))
        {
            return Err(Error::InvalidInput(
                "placements must use canonical slot/type order",
            ));
        }
        Ok(Self {
            round_index,
            base_length,
            placements,
        })
    }
    pub fn kind(&self) -> LayoutKind {
        LayoutKind::Round
    }
    pub fn round_index(&self) -> u64 {
        self.round_index
    }
    pub fn base_length(&self) -> u64 {
        self.base_length
    }
    pub fn placements(&self) -> &[HistoryLayoutPlacement] {
        &self.placements
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        let encoded = self
            .placements
            .iter()
            .map(HistoryLayoutPlacement::to_bytes)
            .collect::<Result<Vec<_>>>()?;
        let fields: Vec<_> = encoded
            .iter()
            .enumerate()
            .map(|(index, bytes)| (index as u16 + 1, bytes.as_slice()))
            .collect();
        encode_record(
            b"SIG3HPLN",
            &[
                (1, &self.round_index.to_be_bytes()),
                (2, &self.base_length.to_be_bytes()),
                (3, &encode_tlv(&fields)?),
                (4, &u16::from(LayoutKind::Round).to_be_bytes()),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIG3HPLN", &[1, 2, 3, 4], None)?;
        let encoded = decode_tlv(fields[&3], &[1, 2, 3, 4, 5])?;
        if encoded.len() != 5 || !(1..=5).all(|tag| encoded.contains_key(&tag)) {
            return Err(Error::Decode("missing history layout placement"));
        }
        if decode_uint(fields[&4], 2)? != u64::from(u16::from(LayoutKind::Round)) {
            return Err(Error::Decode("history layout must be ROUND"));
        }
        let placements = (1..=5)
            .map(|tag| HistoryLayoutPlacement::from_bytes(encoded[&tag]))
            .collect::<Result<Vec<_>>>()?;
        Self::new(
            decode_uint(fields[&1], 8)?,
            decode_uint(fields[&2], 8)?,
            placements,
        )
        .map_err(|_| Error::Decode("invalid history layout plan"))
    }
}

pub(crate) fn validate_round_binding(context: &Context, binding: &RoundBinding) -> Result<()> {
    if context.fields().trajectory_profile != TrajectoryProfileId::HistoryFeedback {
        return Err(Error::InvalidInput("context does not use history feedback"));
    }
    if binding.persistent().anchor().suite_id() != context.fields().suite_id {
        return Err(Error::InvalidInput(
            "round binding and context suites differ",
        ));
    }
    if *binding.persistent().length_signature()
        != derive_length_signature(context, binding.persistent().cardinality())?
    {
        return Err(Error::InvalidInput(
            "round binding length signature does not match context",
        ));
    }
    Ok(())
}

pub fn derive_history_layout(
    context: &Context,
    binding: &RoundBinding,
    round_index: u64,
    base_length: u64,
) -> Result<HistoryLayoutPlan> {
    let _phase = phase(Phase::Layout);
    validate_round_binding(context, binding)?;
    if binding.history().round_index() != round_index {
        return Err(Error::InvalidInput(
            "history and layout round indices differ",
        ));
    }
    let seed = encode_transcript(
        DomainId::HistoryLayoutRound,
        [
            (1, context.to_bytes()?.as_slice()),
            (
                2,
                binding
                    .persistent()
                    .length_signature()
                    .to_bytes()?
                    .as_slice(),
            ),
            (3, binding.history().to_bytes()?.as_slice()),
            (4, u16::from(LayoutKind::Round).to_be_bytes().as_slice()),
            (5, round_index.to_be_bytes().as_slice()),
            (6, base_length.to_be_bytes().as_slice()),
        ],
    )?;
    let mut reader = ShakeReader::new(DomainId::HistoryLayoutRound, &seed)?;
    let mut placements = ROUND_BINDING_FIELDS
        .iter()
        .map(|field| {
            Ok(HistoryLayoutPlacement::new(
                *field,
                sample_uniform(&mut reader, 0, base_length)?,
            ))
        })
        .collect::<Result<Vec<_>>>()?;
    placements.sort_by_key(|item| (item.slot(), item.field()));
    HistoryLayoutPlan::new(round_index, base_length, placements)
}

fn encoding(binding: &RoundBinding, plan: &HistoryLayoutPlan) -> Result<PlacementEncoding> {
    let persistent = binding.persistent();
    let values = vec![
        (0x301, persistent.anchor().to_bytes()?),
        (0x302, persistent.cardinality().to_bytes()?),
        (0x303, persistent.length_signature().to_bytes()?),
        (0x304, persistent.joint_signature().to_bytes()?),
        (0x305, binding.history().to_bytes()?),
    ];
    PlacementEncoding::new(
        b"SIG3HPS0",
        b"SIG3HFLD",
        DomainId::HistoryBindingField,
        plan.to_bytes()?,
        plan.base_length(),
        values,
        plan.placements()
            .iter()
            .map(|item| (u16::from(item.field()), item.slot())),
    )
}

pub fn history_placed_length(binding: &RoundBinding, plan: &HistoryLayoutPlan) -> Result<u64> {
    Ok(encoding(binding, plan)?.total_length)
}

pub fn iter_placed_round_binding<'a>(
    base_chunks: SourceChunks<'a>,
    binding: &RoundBinding,
    plan: &HistoryLayoutPlan,
) -> Result<PlacedChunks<'a>> {
    if binding.history().round_index() != plan.round_index() {
        return Err(Error::InvalidInput("history and plan round indices differ"));
    }
    Ok(PlacedChunks::new(
        base_chunks,
        encoding(binding, plan)?,
        true,
    ))
}

pub fn place_round_binding(
    base: &[u8],
    binding: &RoundBinding,
    plan: &HistoryLayoutPlan,
) -> Result<Vec<u8>> {
    if base.len() > MAX_MATERIALIZED_PLACEMENT {
        return Err(Error::LimitExceeded("base is too large to materialize"));
    }
    let chunks: SourceChunks<'_> = if base.is_empty() {
        Box::new(std::iter::empty())
    } else {
        Box::new(std::iter::once(Ok(Cow::Borrowed(base))))
    };
    materialize(iter_placed_round_binding(chunks, binding, plan)?)
}
