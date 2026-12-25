//! Canonical IMPLICIT_J evidence; construction validates all cross-field constraints.

use crate::binding::{PublicTrajectoryHeader, TrajectoryWindow, derive_length_signature};
use crate::crypto::primitives::domain_tag;
use crate::rounds::trajectory::Evaluation;
use crate::spec::codec::{decode_record, encode_record, validate_record_prefix};
use crate::spec::ids::{DomainId, OutputProfileId};
use crate::{Context, Error, Result};

const MAGIC: &[u8; 8] = b"SIGMA3DG";

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Digest {
    context: Context,
    header: PublicTrajectoryHeader,
    window: TrajectoryWindow,
}

impl Digest {
    pub fn new(
        context: Context,
        header: PublicTrajectoryHeader,
        window: TrajectoryWindow,
    ) -> Result<Self> {
        if context.fields().output_profile != OutputProfileId::ImplicitJ {
            return Err(Error::InvalidInput("digest requires IMPLICIT_J context"));
        }
        if header.anchor().suite_id() != context.fields().suite_id {
            return Err(Error::InvalidInput("header and context suites differ"));
        }
        if header.length_signature() != &derive_length_signature(&context, header.cardinality())? {
            return Err(Error::InvalidInput(
                "header length signature does not match context",
            ));
        }
        if header.parameters() != window.parameters() {
            return Err(Error::InvalidInput("header and window parameters differ"));
        }
        if window
            .states()
            .iter()
            .any(|state| state.len() != usize::from(context.fields().state_size))
        {
            return Err(Error::InvalidInput(
                "window state size does not match context",
            ));
        }
        Ok(Self {
            context,
            header,
            window,
        })
    }

    pub fn context(&self) -> &Context {
        &self.context
    }
    pub fn header(&self) -> &PublicTrajectoryHeader {
        &self.header
    }
    pub fn window(&self) -> &TrajectoryWindow {
        &self.window
    }

    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        let _phase = crate::instrumentation::phase(crate::instrumentation::Phase::Serialization);
        encode_record(
            MAGIC,
            &[
                (1, &u16::from(OutputProfileId::ImplicitJ).to_be_bytes()),
                (2, &domain_tag(DomainId::Evidence)),
                (3, &self.context.to_bytes()?),
                (4, &self.header.to_bytes()?),
                (5, &self.window.to_bytes()?),
            ],
        )
    }

    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        validate_record_prefix(
            data,
            MAGIC,
            &[
                (1, &u16::from(OutputProfileId::ImplicitJ).to_be_bytes()),
                (2, &domain_tag(DomainId::Evidence)),
            ],
        )?;
        let fields = decode_record(data, MAGIC, &[1, 2, 3, 4, 5], None)?;
        Self::new(
            Context::from_bytes(fields[&3])?,
            PublicTrajectoryHeader::from_bytes(fields[&4])?,
            TrajectoryWindow::from_bytes(fields[&5])?,
        )
        .map_err(|error| match error {
            Error::InvalidInput(_) => Error::Decode("invalid Sigma digest"),
            other => other,
        })
    }
}

pub fn digest_from_evaluation(evaluation: &Evaluation) -> Result<Digest> {
    Digest::new(
        evaluation.context().clone(),
        evaluation.header().clone(),
        evaluation.window().clone(),
    )
}
