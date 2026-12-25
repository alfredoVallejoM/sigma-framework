//! Canonical typed transcript framing, streamed without a payload allocation.

use crate::{Error, Result, spec::ids::DomainId};

pub const TRANSCRIPT_MAGIC: &[u8; 8] = b"SIGMA3TR";
pub const TRANSCRIPT_VERSION: u16 = 3;
pub const MAX_TRANSCRIPT_FIELD_LENGTH: u64 = u64::MAX;

pub trait TranscriptSink {
    fn update(&mut self, data: &[u8]) -> Result<()>;
}

impl TranscriptSink for Vec<u8> {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        self.extend_from_slice(data);
        Ok(())
    }
}

pub struct TranscriptWriter<S> {
    sink: S,
    last_tag: u16,
    finished: bool,
    failed: bool,
}

impl<S: TranscriptSink> TranscriptWriter<S> {
    pub fn new(mut sink: S, domain: DomainId) -> Result<Self> {
        let mut header = [0; 10];
        header[..8].copy_from_slice(TRANSCRIPT_MAGIC);
        header[8..].copy_from_slice(&TRANSCRIPT_VERSION.to_be_bytes());
        sink.update(&header)?;
        sink.update(&u16::from(domain).to_be_bytes())?;
        Ok(Self {
            sink,
            last_tag: 0,
            finished: false,
            failed: false,
        })
    }

    fn ensure_writable(&self) -> Result<()> {
        if self.failed {
            return Err(Error::InvalidState("transcript writer is invalid"));
        }
        if self.finished {
            return Err(Error::InvalidState("transcript is finalized"));
        }
        Ok(())
    }

    /// Validate state before a foreign facade converts tag/length arguments.
    pub fn writable_last_tag(&self) -> Result<u16> {
        self.ensure_writable()?;
        Ok(self.last_tag)
    }

    pub fn write_field<B: AsRef<[u8]>>(
        &mut self,
        tag: u16,
        length: u64,
        chunks: impl IntoIterator<Item = Result<B>>,
    ) -> Result<()> {
        self.ensure_writable()?;
        if tag <= self.last_tag {
            return Err(Error::InvalidInput(
                "transcript tags must be unique and strictly increasing",
            ));
        }
        // Poison before calling a sink or iterator, including if either unwinds.
        self.failed = true;
        let mut header = [0; 10];
        header[..2].copy_from_slice(&tag.to_be_bytes());
        header[2..].copy_from_slice(&length.to_be_bytes());
        self.sink.update(&header)?;
        let mut written = 0u64;
        for chunk in chunks {
            let chunk = chunk?;
            let chunk = chunk.as_ref();
            written = written
                .checked_add(chunk.len() as u64)
                .ok_or(Error::LimitExceeded(
                    "field payload exceeds declared length",
                ))?;
            if written > length {
                return Err(Error::InvalidInput("field payload exceeds declared length"));
            }
            self.sink.update(chunk)?;
        }
        if written != length {
            return Err(Error::InvalidInput(
                "field payload is shorter than declared length",
            ));
        }
        self.last_tag = tag;
        self.failed = false;
        Ok(())
    }

    pub fn write_bytes(&mut self, tag: u16, value: &[u8]) -> Result<()> {
        self.write_field(tag, value.len() as u64, [Ok(value)])
    }

    pub fn finish(&mut self) -> Result<()> {
        if !self.failed && self.finished {
            return Err(Error::InvalidState("transcript is already finalized"));
        }
        self.ensure_writable()?;
        self.finished = true;
        Ok(())
    }

    /// Recover the sink only after a complete, successful transcript.
    pub fn into_inner(self) -> Result<S> {
        if self.failed || !self.finished {
            return Err(Error::InvalidState("transcript is incomplete or invalid"));
        }
        Ok(self.sink)
    }
}

pub fn encode_transcript<'a>(
    domain: DomainId,
    fields: impl IntoIterator<Item = (u16, &'a [u8])>,
) -> Result<Vec<u8>> {
    let mut writer = TranscriptWriter::new(Vec::new(), domain)?;
    for (tag, value) in fields {
        writer.write_bytes(tag, value)?;
    }
    writer.finish()?;
    writer.into_inner()
}
