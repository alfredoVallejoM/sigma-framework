//! Canonical integers and the historical small-field TLV format.

use std::collections::BTreeMap;

use crate::{Error, Result};

pub const MAX_FIELD_LENGTH: usize = 1 << 20;

pub fn encode_uint(value: u64, width: usize) -> Result<Vec<u8>> {
    if !matches!(width, 1 | 2 | 4 | 8) {
        return Err(Error::InvalidInput(
            "integer width must be 1, 2, 4, or 8 bytes",
        ));
    }
    if width < 8 && value >= 1u64 << (width * 8) {
        return Err(Error::InvalidInput("integer does not fit its width"));
    }
    Ok(value.to_be_bytes()[8 - width..].to_vec())
}

pub fn decode_uint(data: &[u8], width: usize) -> Result<u64> {
    if !matches!(width, 1 | 2 | 4 | 8) {
        return Err(Error::InvalidInput(
            "integer width must be 1, 2, 4, or 8 bytes",
        ));
    }
    if data.len() != width {
        return Err(Error::Decode("integer has the wrong width"));
    }
    Ok(data
        .iter()
        .fold(0, |value, byte| (value << 8) | u64::from(*byte)))
}

pub(crate) fn buffer(length: usize) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    output
        .try_reserve_exact(length)
        .map_err(|_| Error::LimitExceeded("encoding allocation"))?;
    Ok(output)
}

pub(crate) fn tlv_length(fields: &[(u16, &[u8])]) -> Result<usize> {
    let mut previous = 0;
    let mut length: usize = 0;
    for (tag, value) in fields {
        if *tag == 0 || *tag <= previous {
            return Err(Error::InvalidInput(
                "TLV tags must be positive, unique and strictly increasing",
            ));
        }
        if value.len() > MAX_FIELD_LENGTH {
            return Err(Error::LimitExceeded("TLV field"));
        }
        length = length
            .checked_add(6)
            .and_then(|size| size.checked_add(value.len()))
            .ok_or(Error::LimitExceeded("TLV encoded length"))?;
        previous = *tag;
    }
    Ok(length)
}

pub(crate) fn append_tlv(output: &mut Vec<u8>, fields: &[(u16, &[u8])]) {
    for (tag, value) in fields {
        output.extend_from_slice(&tag.to_be_bytes());
        output.extend_from_slice(&(value.len() as u32).to_be_bytes());
        output.extend_from_slice(value);
    }
}

pub fn encode_tlv_field(tag: u16, value: &[u8]) -> Result<Vec<u8>> {
    encode_tlv(&[(tag, value)])
}

pub fn encode_tlv(fields: &[(u16, &[u8])]) -> Result<Vec<u8>> {
    let mut output = buffer(tlv_length(fields)?)?;
    append_tlv(&mut output, fields);
    Ok(output)
}

/// Decoded payloads borrow the input, so announced lengths never allocate payloads.
pub fn decode_tlv<'a>(data: &'a [u8], allowed_tags: &[u16]) -> Result<BTreeMap<u16, &'a [u8]>> {
    let mut cursor = Cursor::new(data);
    let mut previous = None;
    let mut fields = BTreeMap::new();
    while cursor.remaining() != 0 {
        if cursor.remaining() < 6 {
            return Err(Error::Decode("truncated TLV header"));
        }
        let tag = cursor.read_uint(2)? as u16;
        let length = cursor.read_uint(4)? as usize;
        if !allowed_tags.contains(&tag) {
            return Err(Error::Decode("unknown TLV tag"));
        }
        if previous.is_some_and(|last| tag <= last) {
            return Err(Error::Decode("TLV tags are duplicated or out of order"));
        }
        if length > MAX_FIELD_LENGTH {
            return Err(Error::Decode("TLV field exceeds the configured limit"));
        }
        fields.insert(tag, cursor.take(length)?);
        previous = Some(tag);
    }
    Ok(fields)
}

pub fn encode_u16_sequence(values: &[u16]) -> Result<Vec<u8>> {
    if values.len() > u16::MAX as usize {
        return Err(Error::LimitExceeded("too many sequence items"));
    }
    let mut output = buffer(2 + values.len() * 2)?;
    output.extend_from_slice(&(values.len() as u16).to_be_bytes());
    for value in values {
        output.extend_from_slice(&value.to_be_bytes());
    }
    Ok(output)
}

pub fn decode_u16_sequence(data: &[u8]) -> Result<Vec<u16>> {
    let mut cursor = Cursor::new(data);
    let count = cursor.read_uint(2)? as usize;
    if cursor.remaining() != count * 2 {
        return Err(Error::Decode("sequence length does not match its count"));
    }
    let mut values = Vec::new();
    values
        .try_reserve_exact(count)
        .map_err(|_| Error::LimitExceeded("sequence allocation"))?;
    for _ in 0..count {
        values.push(cursor.read_uint(2)? as u16);
    }
    Ok(values)
}

/// Historical helper: active primitive separation uses `crypto::primitives` instead.
pub fn domain_tag(domain_id: u16) -> Vec<u8> {
    let mut output = b"SIGMADST".to_vec();
    output.extend_from_slice(&domain_id.to_be_bytes());
    output
}

#[derive(Debug)]
pub struct Cursor<'a> {
    data: &'a [u8],
    offset: usize,
}

impl<'a> Cursor<'a> {
    pub fn new(data: &'a [u8]) -> Self {
        Self { data, offset: 0 }
    }
    pub fn remaining(&self) -> usize {
        self.data.len() - self.offset
    }
    pub fn position(&self) -> usize {
        self.offset
    }
    pub fn take(&mut self, length: usize) -> Result<&'a [u8]> {
        let end = self
            .offset
            .checked_add(length)
            .ok_or(Error::Decode("length overflow"))?;
        let value = self
            .data
            .get(self.offset..end)
            .ok_or(Error::Decode("truncated value"))?;
        self.offset = end;
        Ok(value)
    }
    pub fn read_uint(&mut self, width: usize) -> Result<u64> {
        if !matches!(width, 1 | 2 | 4 | 8) {
            return Err(Error::InvalidInput(
                "integer width must be 1, 2, 4, or 8 bytes",
            ));
        }
        decode_uint(self.take(width)?, width)
    }
    pub fn finish(self) -> Result<()> {
        if self.remaining() == 0 {
            Ok(())
        } else {
            Err(Error::Decode("trailing data"))
        }
    }
}
