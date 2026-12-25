//! Monotonic cooperative cancellation at source and evaluation boundaries.

use std::sync::{
    Arc,
    atomic::{AtomicBool, Ordering},
};

use crate::{
    Error, Result,
    sources::{CanonicalSource, SourceChunks},
};

#[derive(Clone, Debug, Default)]
pub struct CancellationToken(Arc<AtomicBool>);

impl CancellationToken {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn cancel(&self) {
        self.0.store(true, Ordering::Release);
    }

    pub fn cancelled(&self) -> bool {
        self.0.load(Ordering::Acquire)
    }

    pub fn raise_if_cancelled(&self) -> Result<()> {
        if self.cancelled() {
            Err(Error::Cancelled)
        } else {
            Ok(())
        }
    }
}

pub fn check_cancellation(token: Option<&CancellationToken>) -> Result<()> {
    token.map_or(Ok(()), CancellationToken::raise_if_cancelled)
}

pub struct CancellableSource<'a> {
    source: &'a dyn CanonicalSource,
    token: &'a CancellationToken,
}

impl<'a> CancellableSource<'a> {
    pub fn new(source: &'a dyn CanonicalSource, token: &'a CancellationToken) -> Self {
        Self { source, token }
    }
}

impl CanonicalSource for CancellableSource<'_> {
    fn byte_length(&self) -> Result<u64> {
        self.token.raise_if_cancelled()?;
        let length = self.source.byte_length()?;
        self.token.raise_if_cancelled()?;
        Ok(length)
    }

    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        cancellable_chunks(self.source, self.token, chunk_size)
    }
}

fn cancellable_chunks<'a>(
    source: &'a dyn CanonicalSource,
    token: &'a CancellationToken,
    chunk_size: usize,
) -> Result<SourceChunks<'a>> {
    token.raise_if_cancelled()?;
    let mut chunks = source.iter_chunks(chunk_size)?;
    token.raise_if_cancelled()?;
    let mut done = false;
    Ok(Box::new(std::iter::from_fn(move || {
        if done {
            return None;
        }
        if let Err(error) = token.raise_if_cancelled() {
            done = true;
            return Some(Err(error));
        }
        let chunk = match chunks.next() {
            Some(Err(error)) => {
                // Python's iterator exception propagates before its next
                // cancellation check. Preserve every source error here.
                done = true;
                return Some(Err(error));
            }
            chunk => chunk,
        };
        if let Err(error) = token.raise_if_cancelled() {
            done = true;
            return Some(Err(error));
        }
        if chunk.is_none() {
            done = true;
        }
        chunk
    })))
}

/// Non-owning optional cancellation view. No allocation or source access on construction.
pub struct CheckedSource<'a> {
    source: &'a dyn CanonicalSource,
    token: Option<&'a CancellationToken>,
}

pub fn checked_source<'a>(
    source: &'a dyn CanonicalSource,
    token: Option<&'a CancellationToken>,
) -> CheckedSource<'a> {
    CheckedSource { source, token }
}

impl CanonicalSource for CheckedSource<'_> {
    fn byte_length(&self) -> Result<u64> {
        check_cancellation(self.token)?;
        let n = self.source.byte_length()?;
        check_cancellation(self.token)?;
        Ok(n)
    }

    fn iter_chunks(&self, n: usize) -> Result<SourceChunks<'_>> {
        match self.token {
            None => self.source.iter_chunks(n),
            Some(token) => cancellable_chunks(self.source, token, n),
        }
    }
}
