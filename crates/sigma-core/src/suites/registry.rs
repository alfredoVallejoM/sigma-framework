//! Closed active descriptors; generic descriptor validation remains a separate layer.

use crate::{Error, Result, spec::ids::*};

pub const REFERENCE_ALGORITHMS: [AlgorithmId; 4] = [
    AlgorithmId::Sha512,
    AlgorithmId::Sha3_512,
    AlgorithmId::Blake2b512,
    AlgorithmId::Shake256_512,
];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct SuiteDescriptor {
    pub suite_id: Suite,
    pub input_profile: InputProfileId,
    pub anchor_profile: AnchorProfileId,
    pub round_profile: RoundProfileId,
    pub output_profile: OutputProfileId,
    pub cardinality_profile: CardinalityProfileId,
    pub joint_profile: JointProfileId,
    pub layout_profile: LayoutProfileId,
    pub trajectory_profile: TrajectoryProfileId,
    pub anchor_algorithms: &'static [AlgorithmId],
    pub joint_algorithms: &'static [AlgorithmId],
    pub length_algorithm: AlgorithmId,
    pub state_algorithm: AlgorithmId,
    pub chunk_size: u32,
    pub state_size: u16,
    pub t_min: u32,
    pub t_max: u32,
    pub k_min: u16,
    pub k_max: u16,
}

impl SuiteDescriptor {
    pub fn validate(&self) -> Result<()> {
        for algorithms in [self.anchor_algorithms, self.joint_algorithms] {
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
        if !(1..=1 << 30).contains(&self.chunk_size)
            || !(1..=4096).contains(&self.state_size)
            || self.t_min > self.t_max
            || self.t_max > 1_000_000
            || !(1..=64).contains(&self.k_min)
            || !(self.k_min..=64).contains(&self.k_max)
        {
            return Err(Error::InvalidInput("suite descriptor bounds"));
        }
        Ok(())
    }
}

pub const WIDE: SuiteDescriptor = SuiteDescriptor {
    suite_id: Suite::Wide,
    input_profile: InputProfileId::CanonicalBytes,
    anchor_profile: AnchorProfileId::StreamWide,
    round_profile: RoundProfileId::WideOnce,
    output_profile: OutputProfileId::ImplicitJ,
    cardinality_profile: CardinalityProfileId::ByteLength,
    joint_profile: JointProfileId::Vector,
    layout_profile: LayoutProfileId::Shake256HistoryRejection,
    trajectory_profile: TrajectoryProfileId::HistoryFeedback,
    anchor_algorithms: &REFERENCE_ALGORITHMS,
    joint_algorithms: &REFERENCE_ALGORITHMS,
    length_algorithm: AlgorithmId::Sha3_512,
    state_algorithm: AlgorithmId::Sha512,
    chunk_size: 1 << 20,
    state_size: 64,
    t_min: 2,
    t_max: 32,
    k_min: 2,
    k_max: 4,
};

pub const DEEP: SuiteDescriptor = SuiteDescriptor {
    suite_id: Suite::Deep,
    round_profile: RoundProfileId::Deep,
    ..WIDE
};

pub const DEEP_VECTOR: SuiteDescriptor = SuiteDescriptor {
    suite_id: Suite::DeepVector,
    round_profile: RoundProfileId::DeepVector,
    state_size: 256,
    ..WIDE
};

pub fn get_suite(suite: Suite) -> &'static SuiteDescriptor {
    match suite {
        Suite::Wide => &WIDE,
        Suite::Deep => &DEEP,
        Suite::DeepVector => &DEEP_VECTOR,
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct EvidenceEnvelopeDescriptor {
    pub suite_id: EvidenceId,
    pub output_profile: OutputProfileId,
    pub domain: DomainId,
    pub inner_output_profile: OutputProfileId,
}

pub const EXPLICIT_AUDIT_ENVELOPE: EvidenceEnvelopeDescriptor = EvidenceEnvelopeDescriptor {
    suite_id: EvidenceId::ExplicitAudit,
    output_profile: OutputProfileId::ExplicitBinding,
    domain: DomainId::ExplicitEvidence,
    inner_output_profile: OutputProfileId::ImplicitJ,
};

pub fn get_evidence_envelope(evidence: EvidenceId) -> &'static EvidenceEnvelopeDescriptor {
    match evidence {
        EvidenceId::ExplicitAudit => &EXPLICIT_AUDIT_ENVELOPE,
    }
}
