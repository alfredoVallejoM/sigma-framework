use super::{Arguments, Response, owned, word};
use crate::status::{self, ARGUMENT, FfiResult};
use sigma_core::{
    Context, ContextFields, Result,
    binding::{
        PreparedBinding,
        history::{HistoryCommitment, RoundBinding},
        types::{
            Anchor, CardinalityDescriptor, JointSignature, LengthSignature, PersistentBinding,
            PublicTrajectoryHeader, TrajectoryParameters, TrajectoryWindow,
        },
    },
    layout::{
        LayoutPlacement, LayoutPlan,
        history::{HistoryLayoutPlacement, HistoryLayoutPlan},
    },
    outputs::{Digest, ExplicitAuditEvidence},
    spec::{
        encoding::{decode_u16_sequence, encode_u16_sequence},
        ids::*,
    },
};

pub(super) trait Project {
    fn project(&self) -> Result<Response>;
}

fn packed(wire: Vec<u8>, scalars: Vec<u64>, children: Vec<Vec<u8>>) -> Response {
    let mut blobs = Vec::with_capacity(children.len() + 1);
    blobs.push(wire);
    blobs.extend(children);
    Response::new(scalars, blobs)
}
fn algorithms(values: &[AlgorithmId]) -> Vec<u64> {
    values
        .iter()
        .map(|value| u64::from(u16::from(*value)))
        .collect()
}
fn number(value: impl Into<u16>) -> u64 {
    u64::from(value.into())
}
fn algorithm_wire(values: &[AlgorithmId]) -> Result<Vec<u8>> {
    encode_u16_sequence(
        &values
            .iter()
            .map(|value| u16::from(*value))
            .collect::<Vec<_>>(),
    )
}

impl Project for Context {
    fn project(&self) -> Result<Response> {
        let f = self.fields();
        Ok(packed(
            self.to_bytes()?,
            vec![
                number(f.suite_id),
                number(f.input_profile),
                number(f.anchor_profile),
                number(f.round_profile),
                number(f.output_profile),
                number(f.cardinality_profile),
                number(f.joint_profile),
                number(f.layout_profile),
                number(f.trajectory_profile),
                number(f.length_algorithm),
                number(f.state_algorithm),
                f.branch_count.into(),
                f.chunk_size.into(),
                f.state_size.into(),
                f.t_min.into(),
                f.t_max.into(),
                f.k_min.into(),
                f.k_max.into(),
            ],
            vec![
                algorithm_wire(&f.anchor_algorithms)?,
                algorithm_wire(&f.joint_algorithms)?,
                f.salt.clone(),
                f.challenge.clone(),
                f.application_context.clone(),
            ],
        ))
    }
}
impl Project for CardinalityDescriptor {
    fn project(&self) -> Result<Response> {
        Ok(packed(self.to_bytes()?, vec![self.byte_length()], vec![]))
    }
}
impl Project for Anchor {
    fn project(&self) -> Result<Response> {
        let mut scalars = vec![number(self.suite_id()), self.message_length()];
        scalars.extend(algorithms(self.algorithms()));
        Ok(packed(
            self.to_bytes()?,
            scalars,
            self.components().to_vec(),
        ))
    }
}
impl Project for JointSignature {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            algorithms(self.algorithms()),
            self.components().to_vec(),
        ))
    }
}
impl Project for LengthSignature {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![],
            vec![self.descriptor().to_bytes()?, self.digest().to_vec()],
        ))
    }
}
impl Project for PersistentBinding {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![],
            vec![
                self.anchor().to_bytes()?,
                self.cardinality().to_bytes()?,
                self.length_signature().to_bytes()?,
                self.joint_signature().to_bytes()?,
            ],
        ))
    }
}
impl Project for TrajectoryParameters {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![self.target_round(), self.state_count()],
            vec![],
        ))
    }
}
impl Project for PublicTrajectoryHeader {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![],
            vec![
                self.cardinality().to_bytes()?,
                self.anchor().to_bytes()?,
                self.length_signature().to_bytes()?,
                self.parameters().to_bytes()?,
            ],
        ))
    }
}
impl Project for TrajectoryWindow {
    fn project(&self) -> Result<Response> {
        let mut children = vec![self.parameters().to_bytes()?];
        children.extend(self.states().iter().cloned());
        Ok(packed(self.to_bytes()?, vec![], children))
    }
}
impl Project for HistoryCommitment {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![self.round_index()],
            vec![self.digest().to_vec()],
        ))
    }
}
impl Project for RoundBinding {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![],
            vec![self.persistent().to_bytes()?, self.history().to_bytes()?],
        ))
    }
}
impl Project for LayoutPlacement {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![number(self.field()), self.slot()],
            vec![],
        ))
    }
}
impl Project for LayoutPlan {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![number(self.kind()), self.round_index(), self.base_length()],
            self.placements()
                .iter()
                .map(|value| value.to_bytes())
                .collect::<Result<_>>()?,
        ))
    }
}
impl Project for HistoryLayoutPlacement {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![number(self.field()), self.slot()],
            vec![],
        ))
    }
}
impl Project for HistoryLayoutPlan {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![self.round_index(), self.base_length()],
            self.placements()
                .iter()
                .map(|value| value.to_bytes())
                .collect::<Result<_>>()?,
        ))
    }
}
impl Project for Digest {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![],
            vec![
                self.context().to_bytes()?,
                self.header().to_bytes()?,
                self.window().to_bytes()?,
            ],
        ))
    }
}
impl Project for ExplicitAuditEvidence {
    fn project(&self) -> Result<Response> {
        Ok(packed(
            self.to_bytes()?,
            vec![],
            vec![
                self.digest().to_bytes()?,
                self.binding().to_bytes()?,
                self.digest().context().to_bytes()?,
                self.digest().header().to_bytes()?,
                self.digest().window().to_bytes()?,
            ],
        ))
    }
}
impl Project for PreparedBinding {
    fn project(&self) -> Result<Response> {
        Ok(Response::new(
            vec![],
            vec![self.binding().to_bytes()?, self.source_sha256().to_vec()],
        ))
    }
}

fn project_wire(kind: u64, wire: &[u8]) -> FfiResult<Response> {
    macro_rules! parse {
        ($type:ty) => {
            <$type>::from_bytes(wire)
                .and_then(|value| value.project())
                .map_err(status::core)
        };
    }
    match kind {
        1 => parse!(Context),
        2 => parse!(CardinalityDescriptor),
        3 => parse!(Anchor),
        4 => parse!(JointSignature),
        5 => parse!(LengthSignature),
        6 => parse!(PersistentBinding),
        7 => parse!(TrajectoryParameters),
        8 => parse!(PublicTrajectoryHeader),
        9 => parse!(TrajectoryWindow),
        10 => parse!(HistoryCommitment),
        11 => parse!(RoundBinding),
        12 => parse!(LayoutPlacement),
        13 => parse!(LayoutPlan),
        14 => parse!(HistoryLayoutPlacement),
        15 => parse!(HistoryLayoutPlan),
        16 => parse!(Digest),
        17 => parse!(ExplicitAuditEvidence),
        _ => Err(ARGUMENT),
    }
}

fn finish<T: Project>(value: Result<T>) -> FfiResult<Response> {
    value
        .and_then(|value| value.project())
        .map_err(status::core)
}
fn ids(values: &[u64]) -> FfiResult<Vec<AlgorithmId>> {
    values
        .iter()
        .map(|value| AlgorithmId::try_from(word(*value)?).map_err(|_| ARGUMENT))
        .collect()
}
fn encoded_ids(value: &[u8]) -> FfiResult<Vec<AlgorithmId>> {
    let values = decode_u16_sequence(value).map_err(status::core)?;
    if values.len() > 4 {
        return Err(ARGUMENT);
    }
    values
        .into_iter()
        .map(|value| AlgorithmId::try_from(value).map_err(|_| ARGUMENT))
        .collect()
}
fn components(values: &[&[u8]]) -> FfiResult<Vec<Vec<u8>>> {
    if values.len() > 4 || values.iter().any(|value| value.len() != 64) {
        return Err(ARGUMENT);
    }
    values.iter().map(|value| owned(value)).collect()
}

pub(super) fn metadata(operation: u32, a: &Arguments<'_>) -> FfiResult<Response> {
    a.exact(1, 0)?;
    match operation {
        300 => {
            let suite = Suite::try_from(word(a.scalars[0])?).map_err(|_| ARGUMENT)?;
            let f = sigma_core::suites::get_suite(suite);
            Ok(Response::new(
                vec![
                    number(f.suite_id),
                    number(f.input_profile),
                    number(f.anchor_profile),
                    number(f.round_profile),
                    number(f.output_profile),
                    number(f.cardinality_profile),
                    number(f.joint_profile),
                    number(f.layout_profile),
                    number(f.trajectory_profile),
                    number(f.length_algorithm),
                    number(f.state_algorithm),
                    f.chunk_size.into(),
                    f.state_size.into(),
                    f.t_min.into(),
                    f.t_max.into(),
                    f.k_min.into(),
                    f.k_max.into(),
                ],
                vec![
                    algorithm_wire(f.anchor_algorithms).map_err(status::core)?,
                    algorithm_wire(f.joint_algorithms).map_err(status::core)?,
                ],
            ))
        }
        301 => {
            let evidence = EvidenceId::try_from(word(a.scalars[0])?).map_err(|_| ARGUMENT)?;
            let f = sigma_core::suites::registry::get_evidence_envelope(evidence);
            Ok(Response::new(
                vec![
                    number(f.suite_id),
                    number(f.output_profile),
                    number(f.domain),
                    number(f.inner_output_profile),
                ],
                vec![],
            ))
        }
        _ => Err(ARGUMENT),
    }
}

pub(super) fn execute(operation: u32, a: &Arguments<'_>) -> FfiResult<Response> {
    let Some((&kind, s)) = a.scalars.split_first() else {
        return Err(ARGUMENT);
    };
    if operation == 100 {
        a.exact(1, 1)?;
        return project_wire(kind, a.blobs[0]);
    }
    macro_rules! parse {
        ($type:ty, $index:expr) => {
            <$type>::from_bytes(a.blobs[$index]).map_err(status::core)?
        };
    }
    macro_rules! id {
        ($type:ty, $index:expr) => {
            <$type>::try_from(word(s[$index])?).map_err(|_| ARGUMENT)?
        };
    }
    match kind {
        1 => {
            a.exact(19, 5)?;
            if a.blobs[2..].iter().any(|value| value.len() > 4096) {
                return Err(ARGUMENT);
            }
            finish(Context::from_fields(ContextFields {
                suite_id: id!(Suite, 0),
                input_profile: id!(InputProfileId, 1),
                anchor_profile: id!(AnchorProfileId, 2),
                round_profile: id!(RoundProfileId, 3),
                output_profile: id!(OutputProfileId, 4),
                cardinality_profile: id!(CardinalityProfileId, 5),
                joint_profile: id!(JointProfileId, 6),
                layout_profile: id!(LayoutProfileId, 7),
                trajectory_profile: id!(TrajectoryProfileId, 8),
                anchor_algorithms: encoded_ids(a.blobs[0])?,
                joint_algorithms: encoded_ids(a.blobs[1])?,
                length_algorithm: id!(AlgorithmId, 9),
                state_algorithm: id!(AlgorithmId, 10),
                branch_count: word(s[11])?,
                chunk_size: u32::try_from(s[12]).map_err(|_| crate::status::RANGE)?,
                state_size: word(s[13])?,
                t_min: u32::try_from(s[14]).map_err(|_| crate::status::RANGE)?,
                t_max: u32::try_from(s[15]).map_err(|_| crate::status::RANGE)?,
                k_min: word(s[16])?,
                k_max: word(s[17])?,
                salt: owned(a.blobs[2])?,
                challenge: owned(a.blobs[3])?,
                application_context: owned(a.blobs[4])?,
            }))
        }
        2 => {
            a.exact(2, 0)?;
            finish(Ok(CardinalityDescriptor::new(s[0])))
        }
        3 => {
            if s.len() < 2 {
                return Err(ARGUMENT);
            }
            finish(Anchor::new(
                id!(Suite, 0),
                s[1],
                ids(&s[2..])?,
                components(&a.blobs)?,
            ))
        }
        4 => finish(JointSignature::new(ids(s)?, components(&a.blobs)?)),
        5 => {
            a.exact(1, 2)?;
            if a.blobs[1].len() != 64 {
                return Err(ARGUMENT);
            }
            finish(LengthSignature::new(
                parse!(CardinalityDescriptor, 0),
                owned(a.blobs[1])?,
            ))
        }
        6 => {
            a.exact(1, 4)?;
            finish(PersistentBinding::new(
                parse!(Anchor, 0),
                parse!(CardinalityDescriptor, 1),
                parse!(LengthSignature, 2),
                parse!(JointSignature, 3),
            ))
        }
        7 => {
            a.exact(3, 0)?;
            finish(TrajectoryParameters::new(s[0], s[1]))
        }
        8 => {
            a.exact(1, 4)?;
            finish(PublicTrajectoryHeader::new(
                parse!(CardinalityDescriptor, 0),
                parse!(Anchor, 1),
                parse!(LengthSignature, 2),
                parse!(TrajectoryParameters, 3),
            ))
        }
        9 => {
            if !s.is_empty()
                || a.blobs.is_empty()
                || a.blobs.len() > 65
                || a.blobs[1..]
                    .iter()
                    .any(|value| value.is_empty() || value.len() > 4096)
            {
                return Err(ARGUMENT);
            }
            finish(TrajectoryWindow::new(
                parse!(TrajectoryParameters, 0),
                a.blobs[1..]
                    .iter()
                    .map(|value| owned(value))
                    .collect::<FfiResult<_>>()?,
            ))
        }
        10 => {
            a.exact(2, 1)?;
            finish(HistoryCommitment::new(s[0], a.blobs[0]))
        }
        11 => {
            a.exact(1, 2)?;
            finish(Ok(RoundBinding::new(
                parse!(PersistentBinding, 0),
                parse!(HistoryCommitment, 1),
            )))
        }
        12 => {
            a.exact(3, 0)?;
            finish(Ok(LayoutPlacement::new(id!(BindingFieldId, 0), s[1])))
        }
        13 => {
            if s.len() != 3 || a.blobs.len() > 4 {
                return Err(ARGUMENT);
            }
            finish(LayoutPlan::new(
                id!(LayoutKind, 0),
                s[1],
                s[2],
                a.blobs
                    .iter()
                    .map(|value| LayoutPlacement::from_bytes(value))
                    .collect::<Result<_>>()
                    .map_err(status::core)?,
            ))
        }
        14 => {
            a.exact(3, 0)?;
            finish(Ok(HistoryLayoutPlacement::new(
                id!(RoundBindingFieldId, 0),
                s[1],
            )))
        }
        15 => {
            if s.len() != 2 || a.blobs.len() > 5 {
                return Err(ARGUMENT);
            }
            finish(HistoryLayoutPlan::new(
                s[0],
                s[1],
                a.blobs
                    .iter()
                    .map(|value| HistoryLayoutPlacement::from_bytes(value))
                    .collect::<Result<_>>()
                    .map_err(status::core)?,
            ))
        }
        16 => {
            a.exact(1, 3)?;
            finish(Digest::new(
                parse!(Context, 0),
                parse!(PublicTrajectoryHeader, 1),
                parse!(TrajectoryWindow, 2),
            ))
        }
        17 => {
            a.exact(1, 2)?;
            finish(ExplicitAuditEvidence::new(
                sigma_core::instrumentation::without_compatibility(|| {
                    Digest::from_bytes(a.blobs[0])
                })
                .map_err(status::core)?,
                parse!(PersistentBinding, 1),
            ))
        }
        18 => {
            a.exact(1, 2)?;
            let identity = a.blobs[1].try_into().map_err(|_| ARGUMENT)?;
            finish(Ok(PreparedBinding::new(
                parse!(PersistentBinding, 0),
                identity,
            )))
        }
        _ => Err(ARGUMENT),
    }
}
