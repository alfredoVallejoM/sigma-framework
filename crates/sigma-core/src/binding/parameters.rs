use super::types::{PersistentBinding, TrajectoryParameters};
mod wide;
use crate::{
    Context, Error, Result,
    crypto::primitives::ShakeReader,
    instrumentation::{Phase, phase},
    spec::{ids::DomainId, transcript::encode_transcript},
    suites::get_suite,
};
pub use wide::sample_uniform_wide;

pub trait ByteReader {
    fn read(&mut self, length: usize) -> Result<Vec<u8>>;
}

impl ByteReader for ShakeReader {
    fn read(&mut self, length: usize) -> Result<Vec<u8>> {
        self.read(length)
    }
}

/// Same rejection threshold and cursor consumption as the frozen Python sampler.
pub fn sample_uniform(reader: &mut dyn ByteReader, minimum: u64, maximum: u64) -> Result<u64> {
    if maximum < minimum {
        return Err(Error::InvalidInput("sample range is inverted"));
    }
    let width = u128::from(maximum) - u128::from(minimum) + 1;
    let byte_count = ((128 - (width - 1).leading_zeros()) as usize)
        .div_ceil(8)
        .max(1);
    let sample_space = 1u128 << (8 * byte_count);
    let acceptance_limit = sample_space - sample_space % width;
    loop {
        let raw = reader.read(byte_count)?;
        if raw.len() != byte_count {
            return Err(Error::InvalidInput(
                "reader returned unexpected number of bytes",
            ));
        }
        let candidate = raw
            .iter()
            .fold(0u128, |value, byte| (value << 8) | u128::from(*byte));
        if candidate < acceptance_limit {
            return Ok(minimum + (candidate % width) as u64);
        }
    }
}

pub fn derive_trajectory_parameters(
    context: &Context,
    binding: &PersistentBinding,
) -> Result<TrajectoryParameters> {
    let _phase = phase(Phase::Parameters);
    if binding.anchor().suite_id() != context.fields().suite_id {
        return Err(Error::InvalidInput(
            "binding and context suites do not match",
        ));
    }
    let context_bytes = context.to_bytes()?;
    let binding_bytes = binding.to_bytes()?;
    let seed = encode_transcript(
        DomainId::ParameterDerivation,
        [(1, context_bytes.as_slice()), (2, binding_bytes.as_slice())],
    )?;
    let mut reader = ShakeReader::new(DomainId::ParameterDerivation, &seed)?;
    let suite = get_suite(context.fields().suite_id);
    let target_round = sample_uniform(&mut reader, u64::from(suite.t_min), u64::from(suite.t_max))?;
    let state_count = sample_uniform(&mut reader, u64::from(suite.k_min), u64::from(suite.k_max))?;
    TrajectoryParameters::new(target_round, state_count)
}
