//! Stable path replays and independently owned read-only mmap snapshots.

use std::{
    borrow::Cow,
    cell::RefCell,
    fs::{File, Metadata},
    path::{Path, PathBuf},
};

use sha2::{Digest as _, Sha256};

use crate::{Error, Result};

use super::{CanonicalSource, DEFAULT_CHUNK_SIZE, SourceChunk, SourceChunks, validate_chunk_size};

#[derive(Clone, Debug, Eq, PartialEq)]
struct Fingerprint {
    length: u64,
    modified: std::time::SystemTime,
    #[cfg(unix)]
    device: u64,
    #[cfg(unix)]
    inode: u64,
    #[cfg(unix)]
    changed_seconds: i64,
    #[cfg(unix)]
    changed_nanos: i64,
}

impl Fingerprint {
    fn new(metadata: &Metadata) -> std::io::Result<Self> {
        #[cfg(unix)]
        use std::os::unix::fs::MetadataExt;
        Ok(Self {
            length: metadata.len(),
            modified: metadata.modified()?,
            #[cfg(unix)]
            device: metadata.dev(),
            #[cfg(unix)]
            inode: metadata.ino(),
            #[cfg(unix)]
            changed_seconds: metadata.ctime(),
            #[cfg(unix)]
            changed_nanos: metadata.ctime_nsec(),
        })
    }
}

pub struct StableFileSource {
    path: PathBuf,
    initial: Fingerprint,
    content_digest: RefCell<Option<[u8; 32]>>,
    closed: bool,
}

impl StableFileSource {
    pub fn new(path: impl AsRef<Path>) -> Result<Self> {
        let path = path.as_ref().to_owned();
        let metadata = path.metadata()?;
        if !metadata.is_file() {
            return Err(Error::InvalidInput("path must name a regular file"));
        }
        Ok(Self {
            path,
            initial: Fingerprint::new(&metadata)?,
            content_digest: RefCell::new(None),
            closed: false,
        })
    }

    fn ensure_open(&self) -> Result<()> {
        if self.closed {
            Err(Error::SourceClosed("source is closed"))
        } else {
            Ok(())
        }
    }

    fn require_initial(&self, metadata: std::io::Result<Metadata>, changed_io: bool) -> Result<()> {
        let fingerprint = metadata
            .and_then(|value| Fingerprint::new(&value))
            .map_err(|error| file_io(error, changed_io))?;
        if fingerprint != self.initial {
            return Err(Error::SourceChanged("file metadata changed"));
        }
        Ok(())
    }

    pub fn close(&mut self) {
        self.closed = true;
    }

    fn chunks(&self, chunk_size: usize, changed_io: bool) -> Result<SourceChunks<'_>> {
        self.ensure_open()?;
        validate_chunk_size(chunk_size)?;
        self.require_initial(self.path.metadata(), changed_io)?;
        let file = File::open(&self.path).map_err(|error| file_io(error, changed_io))?;
        self.require_initial(file.metadata(), changed_io)?;
        Ok(Box::new(StableChunks {
            source: self,
            file,
            chunk_size,
            digest: Sha256::new(),
            total: 0,
            done: false,
            changed_io,
        }))
    }
}

impl CanonicalSource for StableFileSource {
    fn byte_length(&self) -> Result<u64> {
        self.ensure_open()?;
        Ok(self.initial.length)
    }
    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.chunks(chunk_size, true)
    }
}

fn file_io(error: std::io::Error, changed: bool) -> Error {
    if changed {
        Error::SourceChanged("file became unavailable during replay")
    } else {
        error.into()
    }
}

struct StableChunks<'a> {
    source: &'a StableFileSource,
    file: File,
    chunk_size: usize,
    digest: Sha256,
    total: u64,
    done: bool,
    changed_io: bool,
}

impl StableChunks<'_> {
    fn finish(&mut self) -> Result<()> {
        self.source
            .require_initial(self.file.metadata(), self.changed_io)?;
        self.source
            .require_initial(self.source.path.metadata(), self.changed_io)?;
        if self.total != self.source.initial.length {
            return Err(Error::SourceChanged("file length changed during replay"));
        }
        let current: [u8; 32] = self.digest.clone().finalize().into();
        #[cfg(windows)]
        {
            let mut path_file = File::open(&self.source.path)
                .map_err(|_| Error::SourceChanged("file became unavailable during verification"))?;
            let mut digest = Sha256::new();
            let mut count = 0u64;
            let mut buffer = vec![0; DEFAULT_CHUNK_SIZE];
            loop {
                let size = super::canonical::read_file_chunk(&mut path_file, &mut buffer).map_err(
                    |_| Error::SourceChanged("file became unavailable during verification"),
                )?;
                if size == 0 {
                    break;
                }
                count = count
                    .checked_add(size as u64)
                    .filter(|n| *n <= self.source.initial.length)
                    .ok_or(Error::SourceChanged("file grew during verification"))?;
                digest.update(&buffer[..size]);
            }
            if count != self.source.initial.length || <[u8; 32]>::from(digest.finalize()) != current
            {
                return Err(Error::SourceChanged("file content changed during replay"));
            }
        }
        let mut previous = self.source.content_digest.borrow_mut();
        if previous.is_some_and(|value| value != current) {
            return Err(Error::SourceChanged("file content changed between replays"));
        }
        *previous = Some(current);
        Ok(())
    }
}

impl<'a> Iterator for StableChunks<'a> {
    type Item = Result<SourceChunk<'a>>;

    fn next(&mut self) -> Option<Self::Item> {
        if self.done {
            return None;
        }
        let mut buffer = vec![0; self.chunk_size];
        match super::canonical::read_file_chunk(&mut self.file, &mut buffer) {
            Ok(0) => {
                self.done = true;
                self.finish().err().map(Err)
            }
            Ok(count) => {
                self.total = match self.total.checked_add(count as u64) {
                    Some(total) if total <= self.source.initial.length => total,
                    _ => {
                        self.done = true;
                        return Some(Err(Error::SourceChanged("file grew during replay")));
                    }
                };
                buffer.truncate(count);
                self.digest.update(&buffer);
                Some(Ok(Cow::Owned(buffer)))
            }
            Err(error) => {
                self.done = true;
                Some(Err(file_io(error, self.changed_io)))
            }
        }
    }
}

pub struct MmapFileSource {
    snapshot: Option<sigma_mmap::PrivateSnapshot>,
    length: u64,
}

impl MmapFileSource {
    pub fn new(path: impl AsRef<Path>) -> Result<Self> {
        let source = StableFileSource::new(path)?;
        // The original mmap constructor propagates operational OSError, while
        // StableFileSource turns replay I/O into SourceChangedError.
        Self::capture(
            source.byte_length()?,
            source.chunks(DEFAULT_CHUNK_SIZE, false)?,
        )
    }

    #[doc(hidden)]
    pub fn from_source(source: &dyn CanonicalSource) -> Result<Self> {
        let length = source.byte_length()?;
        Self::capture(length, Box::new(super::replay(source, DEFAULT_CHUNK_SIZE)?))
    }

    fn capture(length: u64, chunks: SourceChunks<'_>) -> Result<Self> {
        let snapshot = sigma_mmap::PrivateSnapshot::capture(length, |writer| {
            for chunk in chunks {
                writer.write_all(&chunk?)?;
            }
            Ok::<(), Error>(())
        })?;
        Ok(Self {
            snapshot: Some(snapshot),
            length,
        })
    }

    pub fn close(&mut self) {
        self.snapshot.take();
    }
}

impl CanonicalSource for MmapFileSource {
    fn byte_length(&self) -> Result<u64> {
        self.snapshot
            .as_ref()
            .ok_or(Error::SourceClosed("source is closed"))?;
        Ok(self.length)
    }

    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        let snapshot = self
            .snapshot
            .as_ref()
            .ok_or(Error::SourceClosed("source is closed"))?;
        validate_chunk_size(chunk_size)?;
        Ok(Box::new(
            snapshot
                .as_bytes()
                .chunks(chunk_size)
                .map(|chunk| Ok(Cow::Borrowed(chunk))),
        ))
    }
}
