//! Persistent-binding layout derivation and placement.

use super::{
    placement::{PlacedChunks, PlacementEncoding, materialize},
    types::{BINDING_FIELDS, LayoutPlacement, LayoutPlan},
};
use crate::{
    Context, Error, Result,
    binding::{
        parameters::sample_uniform, prepare::derive_length_signature, types::PersistentBinding,
    },
    crypto::ShakeReader,
    instrumentation::{Phase, phase},
    sources::SourceChunks,
    spec::{
        ids::{DomainId, LayoutKind},
        transcript::encode_transcript,
    },
};
use std::borrow::Cow;

pub const PLACED_STREAM_MAGIC: &[u8; 8] = b"SIGMA3PS";
pub const PLACED_STREAM_VERSION: u16 = 3;
pub const MAX_MATERIALIZED_PLACEMENT: usize = 1 << 20;

pub(crate) fn validate_persistent_binding(
    context: &Context,
    binding: &PersistentBinding,
) -> Result<()> {
    if binding.anchor().suite_id() != context.fields().suite_id {
        return Err(Error::InvalidInput("binding and context suites differ"));
    }
    if *binding.length_signature() != derive_length_signature(context, binding.cardinality())? {
        return Err(Error::InvalidInput(
            "binding length signature does not match context",
        ));
    }
    Ok(())
}

pub fn derive_layout(
    context: &Context,
    binding: &PersistentBinding,
    kind: LayoutKind,
    round_index: u64,
    base_length: u64,
) -> Result<LayoutPlan> {
    let _phase = phase(Phase::Layout);
    validate_persistent_binding(context, binding)?;
    if kind == LayoutKind::Init && round_index != 0 {
        return Err(Error::InvalidInput(
            "initial layout round_index must be zero",
        ));
    }
    let domain = match kind {
        LayoutKind::Init => DomainId::LayoutInit,
        LayoutKind::Round => DomainId::LayoutRound,
    };
    let seed = encode_transcript(
        domain,
        [
            (1, context.to_bytes()?.as_slice()),
            (2, binding.length_signature().to_bytes()?.as_slice()),
            (3, u16::from(kind).to_be_bytes().as_slice()),
            (4, round_index.to_be_bytes().as_slice()),
            (5, base_length.to_be_bytes().as_slice()),
        ],
    )?;
    let mut reader = ShakeReader::new(domain, &seed)?;
    let mut placements = BINDING_FIELDS
        .iter()
        .map(|field| {
            Ok(LayoutPlacement::new(
                *field,
                sample_uniform(&mut reader, 0, base_length)?,
            ))
        })
        .collect::<Result<Vec<_>>>()?;
    placements.sort_by_key(|item| (item.slot(), item.field()));
    LayoutPlan::new(kind, round_index, base_length, placements)
}

fn encoding(binding: &PersistentBinding, plan: &LayoutPlan) -> Result<PlacementEncoding> {
    let values = vec![
        (0x301, binding.anchor().to_bytes()?),
        (0x302, binding.cardinality().to_bytes()?),
        (0x303, binding.length_signature().to_bytes()?),
        (0x304, binding.joint_signature().to_bytes()?),
    ];
    PlacementEncoding::new(
        PLACED_STREAM_MAGIC,
        b"SIGMA3BF",
        DomainId::BindingField,
        plan.to_bytes()?,
        plan.base_length(),
        values,
        plan.placements()
            .iter()
            .map(|item| (u16::from(item.field()), item.slot())),
    )
}

pub fn placed_binding_length(binding: &PersistentBinding, plan: &LayoutPlan) -> Result<u64> {
    Ok(encoding(binding, plan)?.total_length)
}

pub fn iter_placed_binding<'a>(
    base_chunks: SourceChunks<'a>,
    binding: &PersistentBinding,
    plan: &LayoutPlan,
) -> Result<PlacedChunks<'a>> {
    Ok(PlacedChunks::new(
        base_chunks,
        encoding(binding, plan)?,
        false,
    ))
}

pub fn place_binding(
    base: &[u8],
    binding: &PersistentBinding,
    plan: &LayoutPlan,
) -> Result<Vec<u8>> {
    if base.len() > MAX_MATERIALIZED_PLACEMENT {
        return Err(Error::LimitExceeded("base is too large to materialize"));
    }
    let chunks: SourceChunks<'_> = if base.is_empty() {
        Box::new(std::iter::empty())
    } else {
        Box::new(std::iter::once(Ok(Cow::Borrowed(base))))
    };
    materialize(iter_placed_binding(chunks, binding, plan)?)
}
