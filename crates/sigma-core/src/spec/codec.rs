//! Bounded records and byte sequences; no suite-specific limits belong here.

use std::collections::BTreeMap;

use super::encoding::{Cursor, append_tlv, buffer, decode_tlv, tlv_length};
use crate::{Error, Result};

pub const RECORD_VERSION: u16 = 3;
pub const MAX_SEQUENCE_ITEMS: usize = 64;
pub const MAX_SEQUENCE_ITEM_LENGTH: usize = 1 << 16;
pub const MAX_RECORD_BODY_LENGTH: usize = 1 << 20;

fn record_body<'a>(data: &'a [u8], magic: &[u8]) -> Result<&'a [u8]> {
    if data.len() < 14 || &data[..8] != magic {
        return Err(Error::Decode("invalid record magic"));
    }
    if data.len() > 14 + MAX_RECORD_BODY_LENGTH {
        return Err(Error::Decode("record is too large"));
    }
    let mut cursor = Cursor::new(data);
    if cursor.take(8)? != magic {
        return Err(Error::Decode("invalid record magic"));
    }
    if cursor.read_uint(2)? != u64::from(RECORD_VERSION) {
        return Err(Error::Decode("unsupported record version"));
    }
    let length = cursor.read_uint(4)? as usize;
    if length > MAX_RECORD_BODY_LENGTH {
        return Err(Error::Decode("record body is too large"));
    }
    if cursor.remaining() != length {
        return Err(Error::Decode("record length mismatch"));
    }
    let body = cursor.take(length)?;
    cursor.finish()?;
    Ok(body)
}

pub fn validate_record_prefix(
    data: &[u8],
    magic: &[u8],
    expected_fields: &[(u16, &[u8])],
) -> Result<()> {
    if magic.len() != 8 {
        return Err(Error::InvalidInput("record magic must be exactly 8 bytes"));
    }
    if data.len() < 14 || &data[..8] != magic {
        return Err(Error::Decode("invalid record magic or truncated header"));
    }
    let mut cursor = Cursor::new(record_body(data, magic)?);
    for (expected_tag, expected_value) in expected_fields {
        if cursor.remaining() < 6 {
            return Err(Error::Decode("truncated record discriminator"));
        }
        let tag = cursor.read_uint(2)? as u16;
        let length = cursor.read_uint(4)? as usize;
        if tag != *expected_tag
            || length != expected_value.len()
            || cursor.remaining() < length
            || cursor.take(length)? != *expected_value
        {
            return Err(Error::Decode("unexpected record discriminator"));
        }
    }
    Ok(())
}

pub fn encode_record(magic: &[u8], fields: &[(u16, &[u8])]) -> Result<Vec<u8>> {
    if magic.len() != 8 {
        return Err(Error::InvalidInput("record magic must be exactly 8 bytes"));
    }
    let length = tlv_length(fields)?;
    if length > MAX_RECORD_BODY_LENGTH {
        return Err(Error::LimitExceeded("record body is too large"));
    }
    let mut output = buffer(14 + length)?;
    output.extend_from_slice(magic);
    output.extend_from_slice(&RECORD_VERSION.to_be_bytes());
    output.extend_from_slice(&(length as u32).to_be_bytes());
    append_tlv(&mut output, fields);
    Ok(output)
}

pub fn decode_record<'a>(
    data: &'a [u8],
    magic: &[u8],
    allowed_tags: &[u16],
    required_tags: Option<&[u16]>,
) -> Result<BTreeMap<u16, &'a [u8]>> {
    let fields = decode_tlv(record_body(data, magic)?, allowed_tags)?;
    let required = required_tags.unwrap_or(allowed_tags);
    if !required.iter().all(|tag| fields.contains_key(tag))
        || !fields.keys().all(|tag| required.contains(tag))
    {
        return Err(Error::Decode("missing required record field"));
    }
    Ok(fields)
}

pub fn encode_bytes_sequence(values: &[&[u8]]) -> Result<Vec<u8>> {
    if values.is_empty() || values.len() > MAX_SEQUENCE_ITEMS {
        return Err(Error::InvalidInput(
            "byte sequence item count is out of range",
        ));
    }
    let mut length = 2usize;
    for value in values {
        if value.is_empty() || value.len() > MAX_SEQUENCE_ITEM_LENGTH {
            return Err(Error::InvalidInput(
                "byte sequence item length is out of range",
            ));
        }
        length = length
            .checked_add(4)
            .and_then(|size| size.checked_add(value.len()))
            .ok_or(Error::LimitExceeded("byte sequence encoded length"))?;
    }
    let mut output = buffer(length)?;
    output.extend_from_slice(&(values.len() as u16).to_be_bytes());
    for value in values {
        output.extend_from_slice(&(value.len() as u32).to_be_bytes());
        output.extend_from_slice(value);
    }
    Ok(output)
}

pub fn decode_bytes_sequence(data: &[u8]) -> Result<Vec<&[u8]>> {
    let mut cursor = Cursor::new(data);
    let count = cursor.read_uint(2)? as usize;
    if count == 0 || count > MAX_SEQUENCE_ITEMS {
        return Err(Error::Decode("byte sequence item count is out of range"));
    }
    let mut values = Vec::new();
    values
        .try_reserve_exact(count)
        .map_err(|_| Error::LimitExceeded("byte sequence allocation"))?;
    for _ in 0..count {
        let length = cursor.read_uint(4)? as usize;
        if length == 0 || length > MAX_SEQUENCE_ITEM_LENGTH {
            return Err(Error::Decode("invalid byte sequence item length"));
        }
        values.push(cursor.take(length)?);
    }
    cursor.finish()?;
    Ok(values)
}
