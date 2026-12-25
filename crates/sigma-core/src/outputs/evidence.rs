//! Explicit binding envelopes have a separate discriminator and validation path.

use super::digest::Digest;
use crate::binding::{PersistentBinding, derive_trajectory_parameters};
use crate::crypto::primitives::domain_tag;
use crate::spec::codec::{decode_record, encode_record, validate_record_prefix};
use crate::spec::ids::{DomainId, EvidenceId, OutputProfileId};
use crate::{Error, Result};

const MAGIC: &[u8; 8] = b"SIGMA3EA";

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct ExplicitAuditEvidence {
    digest: Digest,
    binding: PersistentBinding,
}

impl ExplicitAuditEvidence {
    pub fn new(digest: Digest, binding: PersistentBinding) -> Result<Self> {
        let header = digest.header();
        if header.anchor() != binding.anchor()
            || header.cardinality() != binding.cardinality()
            || header.length_signature() != binding.length_signature()
        {
            return Err(Error::InvalidInput(
                "explicit binding does not match public header",
            ));
        }
        if &derive_trajectory_parameters(digest.context(), &binding)? != header.parameters() {
            return Err(Error::InvalidInput(
                "explicit binding derives different trajectory parameters",
            ));
        }
        Ok(Self { digest, binding })
    }

    pub fn digest(&self) -> &Digest {
        &self.digest
    }
    pub fn binding(&self) -> &PersistentBinding {
        &self.binding
    }

    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_record(
            MAGIC,
            &[
                (1, &u16::from(EvidenceId::ExplicitAudit).to_be_bytes()),
                (
                    2,
                    &u16::from(OutputProfileId::ExplicitBinding).to_be_bytes(),
                ),
                (3, &domain_tag(DomainId::ExplicitEvidence)),
                (4, &self.digest.to_bytes()?),
                (5, &self.binding.to_bytes()?),
            ],
        )
    }

    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        validate_record_prefix(
            data,
            MAGIC,
            &[
                (1, &u16::from(EvidenceId::ExplicitAudit).to_be_bytes()),
                (
                    2,
                    &u16::from(OutputProfileId::ExplicitBinding).to_be_bytes(),
                ),
                (3, &domain_tag(DomainId::ExplicitEvidence)),
            ],
        )?;
        let fields = decode_record(data, MAGIC, &[1, 2, 3, 4, 5], None)?;
        Self::new(
            Digest::from_bytes(fields[&4])?,
            PersistentBinding::from_bytes(fields[&5])?,
        )
        .map_err(|error| match error {
            Error::InvalidInput(_) => Error::Decode("invalid explicit audit evidence"),
            other => other,
        })
    }
}
