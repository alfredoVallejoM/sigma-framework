//! Replayable canonical byte sources. Borrowing a source never closes it.

pub mod canonical;
pub mod file;
pub mod incremental;
pub mod io;
pub mod spool;

pub use canonical::{DEFAULT_MAX_MEMORY_BYTES, DEFAULT_MAX_SPOOL_BYTES, SourcePolicy};
pub use file::{MmapFileSource, StableFileSource};
pub use incremental::{Checkpoint, Hasher};
pub use io::{FileOptions, digest_file, evaluate_file, evaluate_reader};
pub use spool::{IncrementalSpoolSource, SpoolingStreamSource};

use std::borrow::Cow;

use crate::{Error, Result};

pub const DEFAULT_CHUNK_SIZE: usize = 1 << 20;
pub const MAX_SOURCE_CHUNK_SIZE: usize = 1 << 24;
pub type SourceChunk<'a> = Cow<'a, [u8]>;
pub type SourceChunks<'a> = Box<dyn Iterator<Item = Result<SourceChunk<'a>>> + 'a>;

pub fn validate_chunk_size(chunk_size: usize) -> Result<()> {
    if !(1..=MAX_SOURCE_CHUNK_SIZE).contains(&chunk_size) {
        return Err(Error::InvalidInput("chunk_size is out of range"));
    }
    Ok(())
}

pub trait CanonicalSource {
    fn byte_length(&self) -> Result<u64>;
    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>>;
}

/// Borrow a replayable slice for one or more synchronous evaluations.
/// Neither the returned digest nor an evaluation borrows the input.
#[derive(Clone, Copy, Debug)]
pub struct SliceSource<'a>(&'a [u8]);

impl<'a> SliceSource<'a> {
    pub fn new(data: &'a [u8]) -> Self {
        Self(data)
    }
}

impl CanonicalSource for SliceSource<'_> {
    fn byte_length(&self) -> Result<u64> {
        Ok(self.0.len() as u64)
    }
    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        validate_chunk_size(chunk_size)?;
        Ok(Box::new(
            self.0
                .chunks(chunk_size)
                .map(|part| Ok(Cow::Borrowed(part))),
        ))
    }
}

#[derive(Clone, Debug)]
pub struct BytesSource {
    data: Vec<u8>,
}

impl BytesSource {
    pub fn new(data: Vec<u8>) -> Self {
        Self { data }
    }
}

impl CanonicalSource for BytesSource {
    fn byte_length(&self) -> Result<u64> {
        Ok(self.data.len() as u64)
    }

    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        validate_chunk_size(chunk_size)?;
        Ok(Box::new(
            self.data
                .chunks(chunk_size)
                .map(|chunk| Ok(Cow::Borrowed(chunk))),
        ))
    }
}

/// Validate a complete replay from any external implementation of the trait.
pub fn replay(source: &dyn CanonicalSource, chunk_size: usize) -> Result<SourceReplay<'_>> {
    validate_chunk_size(chunk_size)?;
    let expected = source.byte_length()?;
    Ok(SourceReplay {
        chunks: source.iter_chunks(chunk_size)?,
        expected,
        read: 0,
        chunk_size,
        done: false,
    })
}

pub struct SourceReplay<'a> {
    chunks: SourceChunks<'a>,
    expected: u64,
    read: u64,
    chunk_size: usize,
    done: bool,
}

impl<'a> Iterator for SourceReplay<'a> {
    type Item = Result<SourceChunk<'a>>;

    fn next(&mut self) -> Option<Self::Item> {
        if self.done {
            return None;
        }
        let chunk = match self.chunks.next() {
            Some(Ok(chunk)) => chunk,
            Some(Err(error)) => {
                self.done = true;
                return Some(Err(error));
            }
            None => {
                self.done = true;
                return (self.read != self.expected)
                    .then_some(Err(Error::SourceChanged("source byte length mismatch")));
            }
        };
        let next = self.read.checked_add(chunk.len() as u64);
        if chunk.is_empty()
            || chunk.len() > self.chunk_size
            || next.is_none_or(|length| length > self.expected)
        {
            self.done = true;
            return Some(Err(Error::SourceChanged(
                "invalid canonical source chunk or byte length",
            )));
        }
        self.read = next.expect("checked source length");
        Some(Ok(chunk))
    }
}
