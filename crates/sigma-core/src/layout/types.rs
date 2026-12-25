//! Validated, serializable layout plans for persistent binding placement.

use crate::{
    Error, Result,
    spec::{
        codec::{decode_record, encode_record},
        encoding::{decode_tlv, decode_uint, encode_tlv},
        ids::{BindingFieldId, LayoutKind},
    },
};

pub const BINDING_FIELDS: [BindingFieldId; 4] = [
    BindingFieldId::Anchor,
    BindingFieldId::Cardinality,
    BindingFieldId::LengthSignature,
    BindingFieldId::JointSignature,
];

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct LayoutPlacement {
    field: BindingFieldId,
    slot: u64,
}

impl LayoutPlacement {
    pub fn new(field: BindingFieldId, slot: u64) -> Self {
        Self { field, slot }
    }
    pub fn field(&self) -> BindingFieldId {
        self.field
    }
    pub fn slot(&self) -> u64 {
        self.slot
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        encode_record(
            b"SIGMA3LP",
            &[
                (1, &u16::from(self.field).to_be_bytes()),
                (2, &self.slot.to_be_bytes()),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIGMA3LP", &[1, 2], None)?;
        Ok(Self::new(
            BindingFieldId::try_from(decode_uint(fields[&1], 2)? as u16)?,
            decode_uint(fields[&2], 8)?,
        ))
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct LayoutPlan {
    kind: LayoutKind,
    round_index: u64,
    base_length: u64,
    placements: Vec<LayoutPlacement>,
}

impl LayoutPlan {
    pub fn new(
        kind: LayoutKind,
        round_index: u64,
        base_length: u64,
        placements: Vec<LayoutPlacement>,
    ) -> Result<Self> {
        if kind == LayoutKind::Init && round_index != 0 {
            return Err(Error::InvalidInput(
                "initial layout must use round_index zero",
            ));
        }
        if placements.len() != BINDING_FIELDS.len()
            || BINDING_FIELDS.iter().any(|field| {
                placements
                    .iter()
                    .filter(|item| item.field == *field)
                    .count()
                    != 1
            })
        {
            return Err(Error::InvalidInput(
                "placements must contain every binding field exactly once",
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
            kind,
            round_index,
            base_length,
            placements,
        })
    }
    pub fn kind(&self) -> LayoutKind {
        self.kind
    }
    pub fn round_index(&self) -> u64 {
        self.round_index
    }
    pub fn base_length(&self) -> u64 {
        self.base_length
    }
    pub fn placements(&self) -> &[LayoutPlacement] {
        &self.placements
    }
    pub fn to_bytes(&self) -> Result<Vec<u8>> {
        let encoded = self
            .placements
            .iter()
            .map(LayoutPlacement::to_bytes)
            .collect::<Result<Vec<_>>>()?;
        let fields: Vec<_> = encoded
            .iter()
            .enumerate()
            .map(|(index, bytes)| (index as u16 + 1, bytes.as_slice()))
            .collect();
        encode_record(
            b"SIGMA3PL",
            &[
                (1, &self.round_index.to_be_bytes()),
                (2, &self.base_length.to_be_bytes()),
                (3, &encode_tlv(&fields)?),
                (4, &u16::from(self.kind).to_be_bytes()),
            ],
        )
    }
    pub fn from_bytes(data: &[u8]) -> Result<Self> {
        let fields = decode_record(data, b"SIGMA3PL", &[1, 2, 3, 4], None)?;
        let encoded = decode_tlv(fields[&3], &[1, 2, 3, 4])?;
        if encoded.len() != 4 || !(1..=4).all(|tag| encoded.contains_key(&tag)) {
            return Err(Error::Decode("missing layout placement"));
        }
        let placements = (1..=4)
            .map(|tag| LayoutPlacement::from_bytes(encoded[&tag]))
            .collect::<Result<Vec<_>>>()?;
        Self::new(
            LayoutKind::try_from(decode_uint(fields[&4], 2)? as u16)?,
            decode_uint(fields[&1], 8)?,
            decode_uint(fields[&2], 8)?,
            placements,
        )
        .map_err(|_| Error::Decode("invalid layout plan"))
    }
}
