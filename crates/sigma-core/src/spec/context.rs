//! Immutable validated pre-input context, with the original 23-field wire order.

use super::{
    codec::{decode_record, encode_record},
    encoding::{decode_u16_sequence, decode_uint, encode_u16_sequence},
    ids::*,
};
use crate::{Error, Result, suites::get_suite};

pub const CONTEXT_MAGIC: &[u8; 8] = b"SIGMACT3";
pub const MAX_CONTEXT_COMPONENT_BYTES: usize = 4096;
pub const MAX_STATE_SIZE: u16 = 4096;
pub const MAX_TARGET_ROUND: u32 = 1_000_000;
pub const MAX_STATE_COUNT: u16 = 64;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u16)]
pub enum ContextFieldId {
    Suite = 1,
    InputProfile = 2,
    AnchorProfile = 3,
    RoundProfile = 4,
    OutputProfile = 5,
    CardinalityProfile = 6,
    JointProfile = 7,
    LayoutProfile = 8,
    TrajectoryProfile = 9,
    AnchorAlgorithms = 10,
    JointAlgorithms = 11,
    StateAlgorithm = 12,
    BranchCount = 13,
    ChunkSize = 14,
    StateSize = 15,
    TMin = 16,
    TMax = 17,
    KMin = 18,
    KMax = 19,
    Salt = 20,
    Challenge = 21,
    ApplicationContext = 22,
    LengthAlgorithm = 23,
}

const FIELDS: [u16; 23] = [
    1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23,
];

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ContextFields {
    pub suite_id: Suite,
    pub input_profile: InputProfileId,
    pub anchor_profile: AnchorProfileId,
    pub round_profile: RoundProfileId,
    pub output_profile: OutputProfileId,
    pub cardinality_profile: CardinalityProfileId,
    pub joint_profile: JointProfileId,
    pub layout_profile: LayoutProfileId,
    pub trajectory_profile: TrajectoryProfileId,
    pub anchor_algorithms: Vec<AlgorithmId>,
    pub joint_algorithms: Vec<AlgorithmId>,
    pub length_algorithm: AlgorithmId,
    pub state_algorithm: AlgorithmId,
    pub branch_count: u16,
    pub chunk_size: u32,
    pub state_size: u16,
    pub t_min: u32,
    pub t_max: u32,
    pub k_min: u16,
    pub k_max: u16,
    pub salt: Vec<u8>,
    pub challenge: Vec<u8>,
    pub application_context: Vec<u8>,
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Context {
    fields: ContextFields,
}

impl Context {
    pub fn for_suite(
        suite: Suite,
        salt: &[u8],
        challenge: &[u8],
        application_context: &[u8],
    ) -> Result<Self> {
        for value in [salt, challenge, application_context] {
            if value.len() > MAX_CONTEXT_COMPONENT_BYTES {
                return Err(Error::InvalidInput("context component is too large"));
            }
        }
        let descriptor = get_suite(suite);
        Self::from_fields(ContextFields {
            suite_id: suite,
            input_profile: descriptor.input_profile,
            anchor_profile: descriptor.anchor_profile,
            round_profile: descriptor.round_profile,
            output_profile: descriptor.output_profile,
            cardinality_profile: descriptor.cardinality_profile,
            joint_profile: descriptor.joint_profile,
            layout_profile: descriptor.layout_profile,
            trajectory_profile: descriptor.trajectory_profile,
            anchor_algorithms: descriptor.anchor_algorithms.to_vec(),
            joint_algorithms: descriptor.joint_algorithms.to_vec(),
            length_algorithm: descriptor.length_algorithm,
            state_algorithm: descriptor.state_algorithm,
            branch_count: descriptor.anchor_algorithms.len() as u16,
            chunk_size: descriptor.chunk_size,
            state_size: descriptor.state_size,
            t_min: descriptor.t_min,
            t_max: descriptor.t_max,
            k_min: descriptor.k_min,
            k_max: descriptor.k_max,
            salt: salt.to_vec(),
            challenge: challenge.to_vec(),
            application_context: application_context.to_vec(),
        })
    }

    pub fn from_fields(fields: ContextFields) -> Result<Self> {
        for algorithms in [&fields.anchor_algorithms, &fields.joint_algorithms] {
            if algorithms.is_empty()
                || algorithms
                    .iter()
                    .enumerate()
                    .any(|(index, item)| algorithms[..index].contains(item))
            {
                return Err(Error::InvalidInput(
                    "algorithms must be nonempty and unique",
                ));
            }
        }
        if !(1..=64).contains(&fields.branch_count)
            || fields.branch_count as usize != fields.anchor_algorithms.len()
            || fields.chunk_size > 1 << 30
            || !(1..=MAX_STATE_SIZE).contains(&fields.state_size)
            || fields.t_min > fields.t_max
            || fields.t_max > MAX_TARGET_ROUND
            || !(1..=MAX_STATE_COUNT).contains(&fields.k_min)
            || !(fields.k_min..=MAX_STATE_COUNT).contains(&fields.k_max)
        {
            return Err(Error::InvalidInput("context bounds or trajectory range"));
        }
        for value in [&fields.salt, &fields.challenge, &fields.application_context] {
            if value.len() > MAX_CONTEXT_COMPONENT_BYTES {
                return Err(Error::InvalidInput("context component is too large"));
            }
        }
        let descriptor = get_suite(fields.suite_id);
        if fields.input_profile != descriptor.input_profile
            || fields.anchor_profile != descriptor.anchor_profile
            || fields.round_profile != descriptor.round_profile
            || fields.output_profile != descriptor.output_profile
            || fields.cardinality_profile != descriptor.cardinality_profile
            || fields.joint_profile != descriptor.joint_profile
            || fields.layout_profile != descriptor.layout_profile
            || fields.trajectory_profile != descriptor.trajectory_profile
            || fields.anchor_algorithms != descriptor.anchor_algorithms
            || fields.joint_algorithms != descriptor.joint_algorithms
            || fields.length_algorithm != descriptor.length_algorithm
            || fields.state_algorithm != descriptor.state_algorithm
            || fields.branch_count as usize != descriptor.anchor_algorithms.len()
            || fields.chunk_size != descriptor.chunk_size
            || fields.state_size != descriptor.state_size
            || fields.t_min != descriptor.t_min
            || fields.t_max != descriptor.t_max
            || fields.k_min != descriptor.k_min
            || fields.k_max != descriptor.k_max
        {
            return Err(Error::InvalidInput(
                "context does not match its registered suite",
            ));
        }
        Ok(Self { fields })
    }

    pub fn fields(&self) -> &ContextFields {
        &self.fields
    }

    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        let f = &self.fields;
        let anchor_algorithms = encode_u16_sequence(
            &f.anchor_algorithms
                .iter()
                .map(|value| u16::from(*value))
                .collect::<Vec<_>>(),
        )?;
        let joint_algorithms = encode_u16_sequence(
            &f.joint_algorithms
                .iter()
                .map(|value| u16::from(*value))
                .collect::<Vec<_>>(),
        )?;
        let fields: [(u16, Vec<u8>); 23] = [
            (1, u16::from(f.suite_id).to_be_bytes().to_vec()),
            (2, u16::from(f.input_profile).to_be_bytes().to_vec()),
            (3, u16::from(f.anchor_profile).to_be_bytes().to_vec()),
            (4, u16::from(f.round_profile).to_be_bytes().to_vec()),
            (5, u16::from(f.output_profile).to_be_bytes().to_vec()),
            (6, u16::from(f.cardinality_profile).to_be_bytes().to_vec()),
            (7, u16::from(f.joint_profile).to_be_bytes().to_vec()),
            (8, u16::from(f.layout_profile).to_be_bytes().to_vec()),
            (9, u16::from(f.trajectory_profile).to_be_bytes().to_vec()),
            (10, anchor_algorithms),
            (11, joint_algorithms),
            (12, u16::from(f.state_algorithm).to_be_bytes().to_vec()),
            (13, f.branch_count.to_be_bytes().to_vec()),
            (14, f.chunk_size.to_be_bytes().to_vec()),
            (15, f.state_size.to_be_bytes().to_vec()),
            (16, f.t_min.to_be_bytes().to_vec()),
            (17, f.t_max.to_be_bytes().to_vec()),
            (18, f.k_min.to_be_bytes().to_vec()),
            (19, f.k_max.to_be_bytes().to_vec()),
            (20, f.salt.clone()),
            (21, f.challenge.clone()),
            (22, f.application_context.clone()),
            (23, u16::from(f.length_algorithm).to_be_bytes().to_vec()),
        ];
        let borrowed: Vec<_> = fields
            .iter()
            .map(|(tag, value)| (*tag, value.as_slice()))
            .collect();
        encode_record(CONTEXT_MAGIC, &borrowed)
    }

    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, CONTEXT_MAGIC, &FIELDS, None)?;
        let word = |tag: u16| -> Result<u16> { Ok(decode_uint(fields[&tag], 2)? as u16) };
        let number = |tag: u16| -> Result<u32> { Ok(decode_uint(fields[&tag], 4)? as u32) };
        for tag in [20, 21, 22] {
            if fields[&tag].len() > MAX_CONTEXT_COMPONENT_BYTES {
                return Err(Error::Decode("context component is too large"));
            }
        }
        fn algorithms(data: &[u8]) -> Result<Vec<AlgorithmId>> {
            let count = decode_uint(
                data.get(..2)
                    .ok_or(Error::Decode("truncated sequence count"))?,
                2,
            )?;
            if count == 0 || count > 4 {
                return Err(Error::Decode("invalid context algorithm count"));
            }
            decode_u16_sequence(data)?
                .into_iter()
                .map(AlgorithmId::try_from)
                .collect()
        }
        Self::from_fields(ContextFields {
            suite_id: Suite::try_from(word(1)?).map_err(|_| Error::Decode("unknown suite"))?,
            input_profile: InputProfileId::try_from(word(2)?)?,
            anchor_profile: AnchorProfileId::try_from(word(3)?)?,
            round_profile: RoundProfileId::try_from(word(4)?)?,
            output_profile: OutputProfileId::try_from(word(5)?)?,
            cardinality_profile: CardinalityProfileId::try_from(word(6)?)?,
            joint_profile: JointProfileId::try_from(word(7)?)?,
            layout_profile: LayoutProfileId::try_from(word(8)?)?,
            trajectory_profile: TrajectoryProfileId::try_from(word(9)?)?,
            anchor_algorithms: algorithms(fields[&10])?,
            joint_algorithms: algorithms(fields[&11])?,
            state_algorithm: AlgorithmId::try_from(word(12)?)?,
            branch_count: word(13)?,
            chunk_size: number(14)?,
            state_size: word(15)?,
            t_min: number(16)?,
            t_max: number(17)?,
            k_min: word(18)?,
            k_max: word(19)?,
            salt: fields[&20].to_vec(),
            challenge: fields[&21].to_vec(),
            application_context: fields[&22].to_vec(),
            length_algorithm: AlgorithmId::try_from(word(23)?)?,
        })
        .map_err(|_| Error::Decode("invalid Sigma context"))
    }
}
