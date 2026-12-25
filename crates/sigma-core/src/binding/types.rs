//! Validated immutable binding records. Generic limits stay below suite constraints.

use crate::{
    Error, Result,
    spec::{
        codec::{decode_bytes_sequence, decode_record, encode_bytes_sequence, encode_record},
        encoding::{decode_u16_sequence, decode_uint, encode_u16_sequence},
        ids::{AlgorithmId, Suite},
    },
    suites::get_suite,
};

pub const MAX_U64: u64 = u64::MAX;
pub const MAX_STATE_SIZE: usize = 4096;

fn record(magic: &[u8], fields: &[(u16, Vec<u8>)]) -> Result<Vec<u8>> {
    let fields: Vec<_> = fields
        .iter()
        .map(|(tag, value)| (*tag, value.as_slice()))
        .collect();
    encode_record(magic, &fields)
}

fn algorithm_bytes(algorithms: &[AlgorithmId]) -> Result<Vec<u8>> {
    encode_u16_sequence(
        &algorithms
            .iter()
            .map(|value| u16::from(*value))
            .collect::<Vec<_>>(),
    )
}

fn components_bytes(components: &[Vec<u8>]) -> Result<Vec<u8>> {
    encode_bytes_sequence(&components.iter().map(Vec::as_slice).collect::<Vec<_>>())
}

fn decode_algorithms(data: &[u8]) -> Result<Vec<AlgorithmId>> {
    let count = decode_uint(
        data.get(..2)
            .ok_or(Error::Decode("truncated algorithm count"))?,
        2,
    )?;
    if count == 0 || count > 4 {
        return Err(Error::Decode("invalid algorithm count"));
    }
    let values = decode_u16_sequence(data)?;
    values.into_iter().map(AlgorithmId::try_from).collect()
}

fn decode_components(data: &[u8]) -> Result<Vec<Vec<u8>>> {
    let components = decode_bytes_sequence(data)?;
    if components.len() > 4 || components.iter().any(|value| value.len() != 64) {
        return Err(Error::Decode("components must match algorithm output size"));
    }
    Ok(components.into_iter().map(<[u8]>::to_vec).collect())
}

fn validate_components(algorithms: &[AlgorithmId], components: &[Vec<u8>]) -> Result<()> {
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
    if components.len() != algorithms.len() || components.iter().any(|value| value.len() != 64) {
        return Err(Error::InvalidInput(
            "components must match algorithms and output size",
        ));
    }
    Ok(())
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct CardinalityDescriptor {
    byte_length: u64,
}

impl CardinalityDescriptor {
    pub fn new(byte_length: u64) -> Self {
        Self { byte_length }
    }
    pub fn byte_length(&self) -> u64 {
        self.byte_length
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(b"SIGMA3CD", &[(1, self.byte_length.to_be_bytes().to_vec())])
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIGMA3CD", &[1], None)?;
        Ok(Self::new(decode_uint(fields[&1], 8)?))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Anchor {
    suite_id: Suite,
    message_length: u64,
    algorithms: Vec<AlgorithmId>,
    components: Vec<Vec<u8>>,
}

impl Anchor {
    pub fn new(
        suite_id: Suite,
        message_length: u64,
        algorithms: Vec<AlgorithmId>,
        components: Vec<Vec<u8>>,
    ) -> Result<Self> {
        validate_components(&algorithms, &components)?;
        if algorithms != get_suite(suite_id).anchor_algorithms {
            return Err(Error::InvalidInput("anchor algorithms do not match suite"));
        }
        Ok(Self {
            suite_id,
            message_length,
            algorithms,
            components,
        })
    }
    pub fn suite_id(&self) -> Suite {
        self.suite_id
    }
    pub fn message_length(&self) -> u64 {
        self.message_length
    }
    pub fn algorithms(&self) -> &[AlgorithmId] {
        &self.algorithms
    }
    pub fn components(&self) -> &[Vec<u8>] {
        &self.components
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3AN",
            &[
                (1, u16::from(self.suite_id).to_be_bytes().to_vec()),
                (2, self.message_length.to_be_bytes().to_vec()),
                (3, algorithm_bytes(&self.algorithms)?),
                (4, components_bytes(&self.components)?),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3AN", &[1, 2, 3, 4], None)?;
        Self::new(
            Suite::try_from(decode_uint(f[&1], 2)? as u16)?,
            decode_uint(f[&2], 8)?,
            decode_algorithms(f[&3])?,
            decode_components(f[&4])?,
        )
        .map_err(|_| Error::Decode("invalid anchor"))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct LengthSignature {
    descriptor: CardinalityDescriptor,
    digest: Vec<u8>,
}

impl LengthSignature {
    pub fn new(descriptor: CardinalityDescriptor, digest: Vec<u8>) -> Result<Self> {
        if digest.len() != 64 {
            return Err(Error::InvalidInput(
                "length signature must match algorithm output size",
            ));
        }
        Ok(Self { descriptor, digest })
    }
    pub fn descriptor(&self) -> &CardinalityDescriptor {
        &self.descriptor
    }
    pub fn digest(&self) -> &[u8] {
        &self.digest
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3LS",
            &[(1, self.descriptor.to_bytes()?), (2, self.digest.clone())],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3LS", &[1, 2], None)?;
        if f[&2].len() != 64 {
            return Err(Error::Decode("invalid length signature size"));
        }
        Self::new(CardinalityDescriptor::from_bytes(f[&1])?, f[&2].to_vec())
            .map_err(|_| Error::Decode("invalid length signature"))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct JointSignature {
    algorithms: Vec<AlgorithmId>,
    components: Vec<Vec<u8>>,
}

impl JointSignature {
    pub fn new(algorithms: Vec<AlgorithmId>, components: Vec<Vec<u8>>) -> Result<Self> {
        validate_components(&algorithms, &components)?;
        Ok(Self {
            algorithms,
            components,
        })
    }
    pub fn algorithms(&self) -> &[AlgorithmId] {
        &self.algorithms
    }
    pub fn components(&self) -> &[Vec<u8>] {
        &self.components
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3JS",
            &[
                (1, algorithm_bytes(&self.algorithms)?),
                (2, components_bytes(&self.components)?),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3JS", &[1, 2], None)?;
        Self::new(decode_algorithms(f[&1])?, decode_components(f[&2])?)
            .map_err(|_| Error::Decode("invalid joint signature"))
    }
}

fn validate_identity(
    anchor: &Anchor,
    cardinality: &CardinalityDescriptor,
    length: &LengthSignature,
) -> Result<()> {
    if anchor.message_length != cardinality.byte_length || length.descriptor != *cardinality {
        return Err(Error::InvalidInput("binding cardinalities do not match"));
    }
    Ok(())
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PersistentBinding {
    anchor: Anchor,
    cardinality: CardinalityDescriptor,
    length_signature: LengthSignature,
    joint_signature: JointSignature,
}

impl PersistentBinding {
    pub fn new(
        anchor: Anchor,
        cardinality: CardinalityDescriptor,
        length_signature: LengthSignature,
        joint_signature: JointSignature,
    ) -> Result<Self> {
        validate_identity(&anchor, &cardinality, &length_signature)?;
        if joint_signature.algorithms != get_suite(anchor.suite_id).joint_algorithms {
            return Err(Error::InvalidInput("joint algorithms do not match suite"));
        }
        Ok(Self {
            anchor,
            cardinality,
            length_signature,
            joint_signature,
        })
    }
    pub fn anchor(&self) -> &Anchor {
        &self.anchor
    }
    pub fn cardinality(&self) -> &CardinalityDescriptor {
        &self.cardinality
    }
    pub fn length_signature(&self) -> &LengthSignature {
        &self.length_signature
    }
    pub fn joint_signature(&self) -> &JointSignature {
        &self.joint_signature
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3BI",
            &[
                (1, self.anchor.to_bytes()?),
                (2, self.cardinality.to_bytes()?),
                (3, self.length_signature.to_bytes()?),
                (4, self.joint_signature.to_bytes()?),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3BI", &[1, 2, 3, 4], None)?;
        Self::new(
            Anchor::from_bytes(f[&1])?,
            CardinalityDescriptor::from_bytes(f[&2])?,
            LengthSignature::from_bytes(f[&3])?,
            JointSignature::from_bytes(f[&4])?,
        )
        .map_err(|_| Error::Decode("invalid persistent binding"))
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct TrajectoryParameters {
    target_round: u64,
    state_count: u64,
}

impl TrajectoryParameters {
    pub fn new(target_round: u64, state_count: u64) -> Result<Self> {
        if target_round > 1_000_000 || !(1..=64).contains(&state_count) {
            return Err(Error::InvalidInput("trajectory parameters out of range"));
        }
        Ok(Self {
            target_round,
            state_count,
        })
    }
    pub fn target_round(&self) -> u64 {
        self.target_round
    }
    pub fn state_count(&self) -> u64 {
        self.state_count
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3TP",
            &[
                (1, self.target_round.to_be_bytes().to_vec()),
                (2, self.state_count.to_be_bytes().to_vec()),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3TP", &[1, 2], None)?;
        Self::new(decode_uint(f[&1], 8)?, decode_uint(f[&2], 8)?)
            .map_err(|_| Error::Decode("invalid trajectory parameters"))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct PublicTrajectoryHeader {
    cardinality: CardinalityDescriptor,
    anchor: Anchor,
    length_signature: LengthSignature,
    parameters: TrajectoryParameters,
}

impl PublicTrajectoryHeader {
    pub fn new(
        cardinality: CardinalityDescriptor,
        anchor: Anchor,
        length_signature: LengthSignature,
        parameters: TrajectoryParameters,
    ) -> Result<Self> {
        validate_identity(&anchor, &cardinality, &length_signature)?;
        let suite = get_suite(anchor.suite_id);
        if !(u64::from(suite.t_min)..=u64::from(suite.t_max)).contains(&parameters.target_round)
            || !(u64::from(suite.k_min)..=u64::from(suite.k_max)).contains(&parameters.state_count)
        {
            return Err(Error::InvalidInput(
                "trajectory parameters do not match registered suite",
            ));
        }
        Ok(Self {
            cardinality,
            anchor,
            length_signature,
            parameters,
        })
    }
    pub fn cardinality(&self) -> &CardinalityDescriptor {
        &self.cardinality
    }
    pub fn anchor(&self) -> &Anchor {
        &self.anchor
    }
    pub fn length_signature(&self) -> &LengthSignature {
        &self.length_signature
    }
    pub fn parameters(&self) -> &TrajectoryParameters {
        &self.parameters
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3PH",
            &[
                (1, self.cardinality.to_bytes()?),
                (2, self.anchor.to_bytes()?),
                (3, self.length_signature.to_bytes()?),
                (4, self.parameters.to_bytes()?),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3PH", &[1, 2, 3, 4], None)?;
        Self::new(
            CardinalityDescriptor::from_bytes(f[&1])?,
            Anchor::from_bytes(f[&2])?,
            LengthSignature::from_bytes(f[&3])?,
            TrajectoryParameters::from_bytes(f[&4])?,
        )
        .map_err(|_| Error::Decode("invalid public trajectory header"))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct TrajectoryWindow {
    parameters: TrajectoryParameters,
    states: Vec<Vec<u8>>,
}

impl TrajectoryWindow {
    pub fn new(parameters: TrajectoryParameters, states: Vec<Vec<u8>>) -> Result<Self> {
        if states.len() != parameters.state_count as usize
            || states
                .iter()
                .any(|value| value.is_empty() || value.len() > MAX_STATE_SIZE)
            || states.iter().any(|value| value.len() != states[0].len())
        {
            return Err(Error::InvalidInput(
                "states must match count and have uniform bounded width",
            ));
        }
        Ok(Self { parameters, states })
    }
    pub fn parameters(&self) -> &TrajectoryParameters {
        &self.parameters
    }
    pub fn states(&self) -> &[Vec<u8>] {
        &self.states
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        record(
            b"SIGMA3TW",
            &[
                (1, self.parameters.to_bytes()?),
                (2, components_bytes(&self.states)?),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let f = decode_record(data, b"SIGMA3TW", &[1, 2], None)?;
        let parameters = TrajectoryParameters::from_bytes(f[&1])?;
        let states = decode_bytes_sequence(f[&2])?;
        if states.len() != parameters.state_count as usize
            || states
                .iter()
                .any(|value| value.len() > MAX_STATE_SIZE || value.len() != states[0].len())
        {
            return Err(Error::Decode("invalid window state size or count"));
        }
        Self::new(parameters, states.into_iter().map(<[u8]>::to_vec).collect())
            .map_err(|_| Error::Decode("invalid trajectory window"))
    }
}
