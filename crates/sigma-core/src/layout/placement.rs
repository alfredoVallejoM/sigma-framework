//! Shared streaming insertion, with slots measured in the original base stream.

use crate::{
    Error, Result,
    crypto::domain_tag,
    sources::{SourceChunk, SourceChunks},
    spec::ids::DomainId,
};
use std::{borrow::Cow, collections::VecDeque};

pub(crate) struct PlacementEncoding {
    header: Vec<u8>,
    records: VecDeque<(u64, Vec<u8>)>,
    base_length: u64,
    pub(crate) total_length: u64,
}

pub fn encode_field_record(
    magic: &[u8; 8],
    domain: DomainId,
    field: u16,
    value: &[u8],
) -> Result<Vec<u8>> {
    let length = 28usize
        .checked_add(value.len())
        .ok_or(Error::LimitExceeded("placed field length"))?;
    let mut record = Vec::new();
    record
        .try_reserve_exact(length)
        .map_err(|_| Error::LimitExceeded("placed field allocation"))?;
    record.extend_from_slice(magic);
    record.extend_from_slice(&domain_tag(domain));
    record.extend_from_slice(&field.to_be_bytes());
    record.extend_from_slice(&(value.len() as u64).to_be_bytes());
    record.extend_from_slice(value);
    Ok(record)
}

impl PlacementEncoding {
    pub(crate) fn new(
        stream_magic: &[u8; 8],
        field_magic: &[u8; 8],
        domain: DomainId,
        plan_bytes: Vec<u8>,
        base_length: u64,
        values: Vec<(u16, Vec<u8>)>,
        placements: impl IntoIterator<Item = (u16, u64)>,
    ) -> Result<Self> {
        let mut records = VecDeque::new();
        let mut body_length = base_length;
        for (field, slot) in placements {
            let value = &values
                .iter()
                .find(|(tag, _)| *tag == field)
                .ok_or(Error::InvalidState("unknown placement field"))?
                .1;
            let length = 28u64
                .checked_add(value.len() as u64)
                .ok_or(Error::LimitExceeded("placed field length"))?;
            body_length = body_length
                .checked_add(length)
                .ok_or(Error::LimitExceeded("placed body length is out of range"))?;
            let record = encode_field_record(field_magic, domain, field, value)?;
            records.push_back((slot, record));
        }
        let plan_length = u32::try_from(plan_bytes.len())
            .map_err(|_| Error::LimitExceeded("placement plan length"))?;
        let mut header = Vec::new();
        header.extend_from_slice(stream_magic);
        header.extend_from_slice(&3u16.to_be_bytes());
        header.extend_from_slice(&plan_length.to_be_bytes());
        header.extend_from_slice(&plan_bytes);
        header.extend_from_slice(&body_length.to_be_bytes());
        let total_length = body_length
            .checked_add(header.len() as u64)
            .ok_or(Error::LimitExceeded("placed stream length is out of range"))?;
        Ok(Self {
            header,
            records,
            base_length,
            total_length,
        })
    }
}

pub struct PlacedChunks<'a> {
    base: SourceChunks<'a>,
    records: VecDeque<(u64, Vec<u8>)>,
    queued: VecDeque<SourceChunk<'a>>,
    base_length: u64,
    offset: u64,
    allow_empty: bool,
    done: bool,
}

impl<'a> PlacedChunks<'a> {
    pub(crate) fn new(
        base: SourceChunks<'a>,
        encoding: PlacementEncoding,
        allow_empty: bool,
    ) -> Self {
        let mut result = Self {
            base,
            records: encoding.records,
            queued: VecDeque::from([Cow::Owned(encoding.header)]),
            base_length: encoding.base_length,
            offset: 0,
            allow_empty,
            done: false,
        };
        result.emit_at(0);
        result
    }
    fn emit_at(&mut self, slot: u64) {
        while self.records.front().is_some_and(|(next, _)| *next == slot) {
            self.queued.push_back(Cow::Owned(
                self.records.pop_front().expect("pending placement").1,
            ));
        }
    }
    fn slice(chunk: &SourceChunk<'a>, start: usize, end: usize) -> SourceChunk<'a> {
        match chunk {
            Cow::Borrowed(data) => Cow::Borrowed(&data[start..end]),
            Cow::Owned(data) => Cow::Owned(data[start..end].to_vec()),
        }
    }
    fn accept_chunk(&mut self, chunk: SourceChunk<'a>) -> Result<()> {
        if chunk.is_empty() && !self.allow_empty {
            return Err(Error::InvalidInput("base chunks must be non-empty"));
        }
        let end = self
            .offset
            .checked_add(chunk.len() as u64)
            .filter(|end| *end <= self.base_length)
            .ok_or(Error::InvalidInput(
                "base exceeds layout base_length: input is longer than declared base",
            ))?;
        let mut local = 0;
        while let Some(&(slot, _)) = self.records.front().filter(|(slot, _)| *slot <= end) {
            let boundary = usize::try_from(
                slot.checked_sub(self.offset)
                    .ok_or(Error::InvalidState("placement precedes base cursor"))?,
            )
            .map_err(|_| Error::LimitExceeded("placement offset"))?;
            if boundary > local {
                self.queued.push_back(Self::slice(&chunk, local, boundary));
                local = boundary;
            }
            self.emit_at(slot);
        }
        if local < chunk.len() {
            self.queued
                .push_back(Self::slice(&chunk, local, chunk.len()));
        }
        self.offset = end;
        Ok(())
    }
}

impl<'a> Iterator for PlacedChunks<'a> {
    type Item = Result<SourceChunk<'a>>;
    fn next(&mut self) -> Option<Self::Item> {
        loop {
            if let Some(chunk) = self.queued.pop_front() {
                return Some(Ok(chunk));
            }
            if self.done {
                return None;
            }
            match self.base.next() {
                Some(Ok(chunk)) => {
                    if let Err(error) = self.accept_chunk(chunk) {
                        self.done = true;
                        return Some(Err(error));
                    }
                }
                Some(Err(error)) => {
                    self.done = true;
                    return Some(Err(error));
                }
                None => {
                    self.done = true;
                    if self.offset != self.base_length {
                        return Some(Err(Error::InvalidInput(
                            "base is shorter than layout base_length",
                        )));
                    }
                    if !self.records.is_empty() {
                        return Some(Err(Error::InvalidState("unconsumed layout placement")));
                    }
                }
            }
        }
    }
}

pub(crate) fn materialize(chunks: PlacedChunks<'_>) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    for chunk in chunks {
        output.extend_from_slice(&chunk?);
    }
    Ok(output)
}
