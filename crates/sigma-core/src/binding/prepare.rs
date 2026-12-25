//! Two source replays with operational SHA-256 identity, never included in the wire.

use sha2::{Digest, Sha256};

use super::types::{
    Anchor, CardinalityDescriptor, JointSignature, LengthSignature, PersistentBinding,
};
use crate::{
    Context, Error, Result,
    crypto::primitives::{HashAccumulator, hash_bytes},
    instrumentation::{Phase, phase},
    rounds::control::{CancellableSource, CancellationToken},
    sources::CanonicalSource,
    spec::{
        ids::DomainId,
        transcript::{TranscriptSink, TranscriptWriter, encode_transcript},
    },
};

pub use crate::spec::transcript::TranscriptSink as MessageSink;

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PreparedBinding {
    binding: PersistentBinding,
    source_sha256: [u8; 32],
}

impl PreparedBinding {
    pub fn new(binding: PersistentBinding, source_sha256: [u8; 32]) -> Self {
        Self {
            binding,
            source_sha256,
        }
    }
    pub fn binding(&self) -> &PersistentBinding {
        &self.binding
    }
    pub fn source_sha256(&self) -> &[u8; 32] {
        &self.source_sha256
    }
}

struct Fanout(Vec<HashAccumulator>);

impl TranscriptSink for Fanout {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        for hash in &mut self.0 {
            hash.update(data)?;
        }
        Ok(())
    }
}

pub fn derive_length_signature(
    context: &Context,
    cardinality: &CardinalityDescriptor,
) -> Result<LengthSignature> {
    let context_bytes = context.to_bytes()?;
    let cardinality_bytes = cardinality.to_bytes()?;
    let transcript = encode_transcript(
        DomainId::LengthSignature,
        [
            (1, context_bytes.as_slice()),
            (2, cardinality_bytes.as_slice()),
        ],
    )?;
    LengthSignature::new(
        *cardinality,
        hash_bytes(
            context.fields().length_algorithm,
            DomainId::LengthSignature,
            &transcript,
        )?
        .to_vec(),
    )
}

#[doc(hidden)]
pub fn write_message_transcript<S: TranscriptSink>(
    source: &dyn CanonicalSource,
    writer: &mut TranscriptWriter<S>,
    tag: u16,
    expected: u64,
    chunk_size: usize,
    mut observer: Option<&mut dyn MessageSink>,
    cancel: &CancellationToken,
) -> Result<[u8; 32]> {
    let mut total = 0u64;
    let mut identity = Sha256::new();
    let mut chunks = None;
    let validated = std::iter::from_fn(|| {
        if let Err(error) = cancel.raise_if_cancelled() {
            return Some(Err(error));
        }
        if chunks.is_none() {
            match source.iter_chunks(chunk_size) {
                Ok(iterator) => chunks = Some(iterator),
                Err(error) => return Some(Err(error)),
            }
        }
        let chunk = match chunks.as_mut().expect("initialized source replay").next() {
            Some(Ok(chunk)) => chunk,
            Some(Err(error)) => return Some(Err(error)),
            None => {
                return (total != expected).then_some(Err(Error::SourceChanged(
                    "source does not match declared cardinality",
                )));
            }
        };
        if let Err(error) = cancel.raise_if_cancelled() {
            return Some(Err(error));
        }
        let next = total.checked_add(chunk.len() as u64);
        if chunk.is_empty() {
            return Some(Err(Error::SourceChanged(
                "canonical source yielded an empty chunk",
            )));
        }
        if chunk.len() > chunk_size {
            return Some(Err(Error::SourceChanged(
                "source chunk exceeds requested chunk_size",
            )));
        }
        if next.is_none_or(|value| value > expected) {
            return Some(Err(Error::SourceChanged(
                "source exceeds declared cardinality",
            )));
        }
        total = next.expect("validated source length");
        identity.update(chunk.as_ref());
        if let Some(sink) = observer.as_mut()
            && let Err(error) = sink.update(chunk.as_ref())
        {
            return Some(Err(error));
        }
        if let Err(error) = cancel.raise_if_cancelled() {
            return Some(Err(error));
        }
        Some(Ok(chunk))
    });
    writer.write_field(tag, expected, validated)?;
    cancel.raise_if_cancelled()?;
    Ok(identity.finalize().into())
}

fn anchor_pass(
    context: &Context,
    source: &dyn CanonicalSource,
    cancel: &CancellationToken,
) -> Result<(Anchor, [u8; 32])> {
    let _phase = phase(Phase::Anchor);
    cancel.raise_if_cancelled()?;
    let cardinality = CardinalityDescriptor::new(source.byte_length()?);
    let context_bytes = context.to_bytes()?;
    let cardinality_bytes = cardinality.to_bytes()?;
    let algorithms = &context.fields().anchor_algorithms;
    let hashes = algorithms
        .iter()
        .map(|algorithm| HashAccumulator::new(*algorithm, DomainId::AnchorBranch))
        .collect::<Result<Vec<_>>>()?;
    let mut writer = TranscriptWriter::new(Fanout(hashes), DomainId::AnchorBranch)?;
    writer.write_bytes(1, &context_bytes)?;
    writer.write_bytes(2, &cardinality_bytes)?;
    let identity = write_message_transcript(
        source,
        &mut writer,
        3,
        cardinality.byte_length(),
        context.fields().chunk_size as usize,
        None,
        cancel,
    )?;
    writer.finish()?;
    let mut fanout = writer.into_inner()?;
    let components = fanout
        .0
        .iter_mut()
        .map(|hash| hash.digest().map(|value| value.to_vec()))
        .collect::<Result<Vec<_>>>()?;
    Ok((
        Anchor::new(
            context.fields().suite_id,
            cardinality.byte_length(),
            algorithms.clone(),
            components,
        )?,
        identity,
    ))
}

pub fn prepare_anchor(
    context: &Context,
    source: &dyn CanonicalSource,
    cancel: &CancellationToken,
) -> Result<(Anchor, [u8; 32])> {
    anchor_pass(context, &CancellableSource::new(source, cancel), cancel)
}

pub fn prepare_input(
    context: &Context,
    source: &dyn CanonicalSource,
    second_pass_sink: Option<&mut dyn MessageSink>,
    cancel: &CancellationToken,
) -> Result<PreparedBinding> {
    let source = CancellableSource::new(source, cancel);
    let (anchor, identity) = anchor_pass(context, &source, cancel)?;
    let _phase = phase(Phase::JointAndLength);
    let cardinality = CardinalityDescriptor::new(anchor.message_length());
    let context_bytes = context.to_bytes()?;
    let cardinality_bytes = cardinality.to_bytes()?;
    let length_signature = derive_length_signature(context, &cardinality)?;
    let algorithms = &context.fields().joint_algorithms;
    let hashes = algorithms
        .iter()
        .map(|algorithm| HashAccumulator::new(*algorithm, DomainId::JointSignature))
        .collect::<Result<Vec<_>>>()?;
    let mut writer = TranscriptWriter::new(Fanout(hashes), DomainId::JointSignature)?;
    writer.write_bytes(1, &context_bytes)?;
    writer.write_bytes(2, &cardinality_bytes)?;
    let second_identity = write_message_transcript(
        &source,
        &mut writer,
        3,
        cardinality.byte_length(),
        context.fields().chunk_size as usize,
        second_pass_sink,
        cancel,
    )?;
    if second_identity != identity {
        return Err(Error::SourceChanged(
            "source content changed between replays",
        ));
    }
    writer.write_bytes(4, &anchor.to_bytes()?)?;
    writer.write_bytes(5, &length_signature.to_bytes()?)?;
    writer.finish()?;
    let mut fanout = writer.into_inner()?;
    let components = fanout
        .0
        .iter_mut()
        .map(|hash| hash.digest().map(|value| value.to_vec()))
        .collect::<Result<Vec<_>>>()?;
    let joint = JointSignature::new(algorithms.clone(), components)?;
    cancel.raise_if_cancelled()?;
    Ok(PreparedBinding::new(
        PersistentBinding::new(anchor, cardinality, length_signature, joint)?,
        identity,
    ))
}

pub fn prepare_binding(
    context: &Context,
    source: &dyn CanonicalSource,
    second_pass_sink: Option<&mut dyn MessageSink>,
    cancel: &CancellationToken,
) -> Result<PersistentBinding> {
    Ok(prepare_input(context, source, second_pass_sink, cancel)?.binding)
}
