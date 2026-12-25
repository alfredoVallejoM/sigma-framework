//! Resource policies shared by reader capture and incremental spools.

use std::{
    fs::File,
    io::{self, Read},
    path::PathBuf,
};

use crate::{Error, Result};

use super::{DEFAULT_CHUNK_SIZE, validate_chunk_size};

pub const DEFAULT_MAX_MEMORY_BYTES: u64 = 1 << 20;
pub const DEFAULT_MAX_SPOOL_BYTES: u64 = 1 << 30;

#[derive(Clone, Debug)]
pub struct SourcePolicy {
    pub max_memory_bytes: u64,
    pub max_spool_bytes: u64,
    pub read_size: usize,
    pub temp_dir: Option<PathBuf>,
}

impl Default for SourcePolicy {
    fn default() -> Self {
        Self {
            max_memory_bytes: DEFAULT_MAX_MEMORY_BYTES,
            max_spool_bytes: DEFAULT_MAX_SPOOL_BYTES,
            read_size: DEFAULT_CHUNK_SIZE,
            temp_dir: None,
        }
    }
}

impl SourcePolicy {
    pub(crate) fn for_reader(mut self) -> Result<Self> {
        self.validate()?;
        if self.max_spool_bytes != 0 {
            self.max_memory_bytes = self.max_memory_bytes.min(self.max_spool_bytes);
        }
        Ok(self)
    }

    pub(crate) fn for_incremental(self) -> Result<Self> {
        self.validate()?;
        if self.max_spool_bytes != 0 && self.max_memory_bytes > self.max_spool_bytes {
            return Err(Error::InvalidInput(
                "max_memory_bytes exceeds max_spool_bytes",
            ));
        }
        Ok(self)
    }

    fn validate(&self) -> Result<()> {
        if self.max_memory_bytes == 0 {
            return Err(Error::InvalidInput("max_memory_bytes is out of range"));
        }
        validate_chunk_size(self.read_size)
    }
}

/// Retry OS interruption for internal files, preserving user-reader errors.
pub(crate) fn read_file_chunk(file: &mut File, buffer: &mut [u8]) -> io::Result<usize> {
    retry_interrupted(|| file.read(buffer))
}

fn retry_interrupted<T>(mut call: impl FnMut() -> io::Result<T>) -> io::Result<T> {
    loop {
        match call() {
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            result => return result,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn file_retry_preserves_bytes_and_propagates_non_interrupted_error() {
        let mut calls = 0;
        let mut buffer = [0; 3];
        let count = retry_interrupted(|| {
            calls += 1;
            if calls == 1 {
                return Err(io::Error::from(io::ErrorKind::Interrupted));
            }
            buffer.copy_from_slice(b"abc");
            Ok(3)
        })
        .unwrap();
        assert_eq!((calls, count, buffer), (2, 3, *b"abc"));
        let mut calls = 0;
        let result = retry_interrupted::<usize>(|| {
            calls += 1;
            Err(io::Error::from(if calls == 1 {
                io::ErrorKind::Interrupted
            } else {
                io::ErrorKind::PermissionDenied
            }))
        });
        assert_eq!(calls, 2);
        assert!(matches!(result, Err(error) if error.kind() == io::ErrorKind::PermissionDenied));
    }
}
