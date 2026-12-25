//! Private, bounded spools. No file handle or temporary pathname is published.

use std::{
    borrow::Cow,
    cell::{RefCell, RefMut},
    fs::{File, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    path::{Path, PathBuf},
};

use crate::{Error, Result};

use super::{CanonicalSource, SourceChunk, SourceChunks, SourcePolicy, validate_chunk_size};

enum Storage {
    Memory(std::io::Cursor<Vec<u8>>),
    Disk(File),
}

impl Read for Storage {
    fn read(&mut self, data: &mut [u8]) -> std::io::Result<usize> {
        match self {
            Self::Memory(value) => value.read(data),
            Self::Disk(value) => super::canonical::read_file_chunk(value, data),
        }
    }
}

impl Seek for Storage {
    fn seek(&mut self, position: SeekFrom) -> std::io::Result<u64> {
        match self {
            Self::Memory(value) => value.seek(position),
            Self::Disk(value) => value.seek(position),
        }
    }
}

struct Spool {
    storage: RefCell<Option<Storage>>,
    policy: SourcePolicy,
    length: u64,
    failed: bool,
    closed: bool,
}

impl Spool {
    fn new(policy: SourcePolicy) -> Self {
        Self {
            storage: RefCell::new(Some(Storage::Memory(std::io::Cursor::new(Vec::new())))),
            policy,
            length: 0,
            failed: false,
            closed: false,
        }
    }

    fn ensure_open(&self) -> Result<()> {
        if self.closed {
            return Err(Error::SourceClosed("source is closed"));
        }
        if self.failed {
            return Err(Error::InvalidState("spool failed during a partial write"));
        }
        Ok(())
    }

    fn append(&mut self, data: &[u8]) -> Result<()> {
        self.ensure_open()?;
        let length = self
            .length
            .checked_add(data.len() as u64)
            .filter(|length| *length <= self.policy.max_spool_bytes)
            .ok_or(Error::LimitExceeded("source exceeds max_spool_bytes"))?;
        let result = self.write(data, length);
        if result.is_err() {
            // Quota errors were rejected before any write. Any I/O failure here
            // leaves only close available, so no truncated digest can escape.
            self.failed = true;
        } else {
            self.length = length;
        }
        result
    }

    fn write(&mut self, data: &[u8], length: u64) -> Result<()> {
        let storage = self.storage.get_mut().as_mut().expect("open spool");
        if matches!(storage, Storage::Memory(_)) && length > self.policy.max_memory_bytes {
            let mut file = match &self.policy.temp_dir {
                Some(directory) => tempfile::tempfile_in(directory)?,
                None => tempfile::tempfile()?,
            };
            let Storage::Memory(memory) = storage else {
                unreachable!()
            };
            file.write_all(memory.get_ref())?;
            file.write_all(data)?;
            *storage = Storage::Disk(file);
        } else {
            match storage {
                Storage::Memory(memory) => {
                    memory
                        .get_mut()
                        .try_reserve(data.len())
                        .map_err(|_| Error::LimitExceeded("cannot allocate source spool"))?;
                    memory.seek(SeekFrom::End(0))?;
                    memory.write_all(data)?;
                }
                Storage::Disk(file) => {
                    file.seek(SeekFrom::End(0))?;
                    file.write_all(data)?;
                }
            }
        }
        Ok(())
    }

    fn chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.ensure_open()?;
        validate_chunk_size(chunk_size)?;
        let mut storage = self
            .storage
            .try_borrow_mut()
            .map_err(|_| Error::InvalidState("a spool replay is already active"))?;
        storage
            .as_mut()
            .expect("open spool")
            .seek(SeekFrom::Start(0))?;
        Ok(Box::new(SpoolChunks {
            storage: ReplayLease::Exclusive(storage),
            chunk_size,
            expected: self.length,
            length_changed: "spool length changed",
            read: 0,
            done: false,
        }))
    }

    fn shared_cursor_chunks(
        &self,
        chunk_size: usize,
        length_changed: &'static str,
    ) -> Result<SourceChunks<'_>> {
        self.ensure_open()?;
        validate_chunk_size(chunk_size)?;
        self.storage
            .try_borrow_mut()
            .map_err(|_| Error::InvalidState("a spool operation is already active"))?
            .as_mut()
            .expect("open spool")
            .seek(SeekFrom::Start(0))?;
        Ok(Box::new(SpoolChunks {
            storage: ReplayLease::Shared(&self.storage),
            chunk_size,
            expected: self.length,
            length_changed,
            read: 0,
            done: false,
        }))
    }

    fn shared_cursor_snapshot(&self) -> Result<SpoolingStreamSource> {
        self.ensure_open()?;
        let mut storage = self
            .storage
            .try_borrow_mut()
            .map_err(|_| Error::InvalidState("a spool operation is already active"))?;
        let storage = storage.as_mut().expect("open spool");
        storage.seek(SeekFrom::Start(0))?;
        let mut policy = self.policy.clone();
        policy.temp_dir = None;
        let result = SpoolingStreamSource::new(storage, policy);
        // The original Python snapshot restores EOF even when copying fails.
        storage.seek(SeekFrom::End(0))?;
        result
    }

    fn snapshot(&mut self) -> Result<SpoolingStreamSource> {
        self.ensure_open()?;
        let storage = self.storage.get_mut().as_mut().expect("open spool");
        storage.seek(SeekFrom::Start(0))?;
        let result = SpoolingStreamSource::new(storage, self.policy.clone());
        let restored = storage.seek(SeekFrom::End(0));
        match (result, restored) {
            (Ok(snapshot), Ok(_)) => Ok(snapshot),
            (Err(error), Ok(_)) => Err(error),
            (_, Err(error)) => {
                self.failed = true;
                Err(error.into())
            }
        }
    }

    fn close(&mut self) {
        self.storage.get_mut().take();
        self.closed = true;
    }

    fn rolled_to_disk(&self) -> Result<bool> {
        self.ensure_open()?;
        Ok(self.length > self.policy.max_memory_bytes)
    }
}

enum ReplayLease<'a> {
    Exclusive(RefMut<'a, Option<Storage>>),
    Shared(&'a RefCell<Option<Storage>>),
}

struct SpoolChunks<'a> {
    storage: ReplayLease<'a>,
    chunk_size: usize,
    expected: u64,
    length_changed: &'static str,
    read: u64,
    done: bool,
}

impl<'a> Iterator for SpoolChunks<'a> {
    type Item = Result<SourceChunk<'a>>;

    fn next(&mut self) -> Option<Self::Item> {
        if self.done {
            return None;
        }
        let mut buffer = vec![0; self.chunk_size];
        let shared_cursor = matches!(self.storage, ReplayLease::Shared(_));
        let result = match &mut self.storage {
            ReplayLease::Exclusive(storage) => storage
                .as_mut()
                .expect("open borrowed spool")
                .read(&mut buffer),
            ReplayLease::Shared(storage) => {
                let Ok(mut storage) = storage.try_borrow_mut() else {
                    self.done = true;
                    return Some(Err(Error::InvalidState(
                        "a spool operation is already active",
                    )));
                };
                let Some(storage) = storage.as_mut() else {
                    self.done = true;
                    return Some(Err(Error::SourceClosed("source is closed")));
                };
                storage.read(&mut buffer)
            }
        };
        match result {
            Ok(0) => {
                self.done = true;
                (self.read != self.expected)
                    .then_some(Err(Error::SourceChanged(self.length_changed)))
            }
            Ok(count) => {
                self.read = match self.read.checked_add(count as u64) {
                    Some(total) if shared_cursor || total <= self.expected => total,
                    _ => {
                        self.done = true;
                        return Some(Err(Error::SourceChanged(self.length_changed)));
                    }
                };
                buffer.truncate(count);
                Some(Ok(Cow::Owned(buffer)))
            }
            Err(error) => {
                self.done = true;
                Some(Err(error.into()))
            }
        }
    }
}

pub struct SpoolingStreamSource {
    spool: Spool,
}

struct SharedCursorReplay<'a> {
    spool: &'a Spool,
    finalized: bool,
    length_changed: &'static str,
}

impl CanonicalSource for SharedCursorReplay<'_> {
    fn byte_length(&self) -> Result<u64> {
        if !self.finalized {
            return Err(Error::InvalidState("incremental source is not finalized"));
        }
        self.spool.ensure_open()?;
        Ok(self.spool.length)
    }

    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.byte_length()?;
        self.spool
            .shared_cursor_chunks(chunk_size, self.length_changed)
    }
}

impl SpoolingStreamSource {
    /// Preserve the original Python shared seek cursor without changing Rust replay leases.
    #[doc(hidden)]
    pub fn shared_cursor_replay(&self) -> impl CanonicalSource + '_ {
        SharedCursorReplay {
            spool: &self.spool,
            finalized: true,
            length_changed: "spool length changed",
        }
    }

    #[doc(hidden)]
    pub fn shared_cursor_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.spool
            .shared_cursor_chunks(chunk_size, "spool length changed")
    }

    pub fn new(reader: &mut dyn Read, policy: SourcePolicy) -> Result<Self> {
        let policy = policy.for_reader()?;
        let mut buffer = vec![0; policy.read_size];
        let mut spool = Spool::new(policy);
        loop {
            let count = reader.read(&mut buffer)?;
            if count > buffer.len() {
                return Err(Error::LimitExceeded(
                    "stream returned more than requested read_size",
                ));
            }
            if count == 0 {
                break;
            }
            spool.append(&buffer[..count])?;
        }
        Ok(Self { spool })
    }

    pub fn rolled_to_disk(&self) -> Result<bool> {
        self.spool.rolled_to_disk()
    }
    pub fn closed(&self) -> bool {
        self.spool.closed
    }
    pub fn close(&mut self) {
        self.spool.close();
    }
}

impl CanonicalSource for SpoolingStreamSource {
    fn byte_length(&self) -> Result<u64> {
        self.spool.ensure_open()?;
        Ok(self.spool.length)
    }
    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.spool.chunks(chunk_size)
    }
}

pub struct IncrementalSpoolSource {
    spool: Spool,
    finalized: bool,
}

impl IncrementalSpoolSource {
    #[doc(hidden)]
    pub fn shared_cursor_replay(&self) -> impl CanonicalSource + '_ {
        SharedCursorReplay {
            spool: &self.spool,
            finalized: self.finalized,
            length_changed: "incremental spool length changed",
        }
    }

    #[doc(hidden)]
    pub fn shared_cursor_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.ensure_finalized()?;
        self.spool
            .shared_cursor_chunks(chunk_size, "incremental spool length changed")
    }

    #[doc(hidden)]
    pub fn shared_cursor_snapshot(&self) -> Result<SpoolingStreamSource> {
        self.spool.shared_cursor_snapshot()
    }

    pub fn new(policy: SourcePolicy) -> Result<Self> {
        Ok(Self {
            spool: Spool::new(policy.for_incremental()?),
            finalized: false,
        })
    }

    pub fn update(&mut self, data: &[u8]) -> Result<()> {
        self.spool.ensure_open()?;
        if self.finalized {
            return Err(Error::InvalidState("incremental source is finalized"));
        }
        self.spool.append(data)
    }

    pub fn snapshot(&mut self) -> Result<SpoolingStreamSource> {
        self.spool.snapshot()
    }
    pub fn current_length(&self) -> Result<u64> {
        self.spool.ensure_open()?;
        Ok(self.spool.length)
    }
    pub fn rolled_to_disk(&self) -> Result<bool> {
        self.spool.rolled_to_disk()
    }
    pub fn closed(&self) -> bool {
        self.spool.closed
    }
    pub fn close(&mut self) {
        self.spool.close();
    }

    pub fn finalize(&mut self) -> Result<()> {
        self.spool.ensure_open()?;
        if self.finalized {
            return Err(Error::InvalidState(
                "incremental source is already finalized",
            ));
        }
        self.finalized = true;
        self.spool
            .storage
            .get_mut()
            .as_mut()
            .expect("open spool")
            .seek(SeekFrom::Start(0))?;
        Ok(())
    }

    fn ensure_finalized(&self) -> Result<()> {
        self.spool.ensure_open()?;
        if !self.finalized {
            return Err(Error::InvalidState("incremental source is not finalized"));
        }
        Ok(())
    }
}

impl CanonicalSource for IncrementalSpoolSource {
    fn byte_length(&self) -> Result<u64> {
        self.ensure_finalized()?;
        Ok(self.spool.length)
    }
    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        self.ensure_finalized()?;
        self.spool.chunks(chunk_size)
    }
}

/// File snapshots are always private disk files and have no reader spool quota.
/// Both complete stable replays finish before this source is returned.
#[doc(hidden)]
pub fn private_file_snapshot(
    source: &dyn CanonicalSource,
    cancellation: Option<&crate::rounds::control::CancellationToken>,
) -> Result<SpoolingStreamSource> {
    let mut spool = Spool::new(SourcePolicy {
        max_spool_bytes: u64::MAX,
        ..SourcePolicy::default()
    });
    spool.storage = RefCell::new(Some(Storage::Disk(tempfile::tempfile()?)));
    copy_consistent_snapshot(source, cancellation, |chunk| spool.append(chunk))?;
    Ok(SpoolingStreamSource { spool })
}

fn copy_consistent_snapshot(
    source: &dyn CanonicalSource,
    cancellation: Option<&crate::rounds::control::CancellationToken>,
    mut write: impl FnMut(&[u8]) -> Result<()>,
) -> Result<()> {
    use crate::rounds::control::check_cancellation;
    for chunk in super::replay(source, super::DEFAULT_CHUNK_SIZE)? {
        let chunk = chunk?;
        check_cancellation(cancellation)?;
        write(&chunk)?;
        check_cancellation(cancellation)?;
    }
    for chunk in super::replay(source, super::DEFAULT_CHUNK_SIZE)? {
        chunk?;
        check_cancellation(cancellation)?;
    }
    Ok(())
}

/// Named private path required by the original `_immutable_snapshot` helper.
/// The same two-pass capture routine serves anonymous and named snapshots.
#[doc(hidden)]
pub struct NamedFileSnapshot {
    directory: tempfile::TempDir,
    path: PathBuf,
}

impl NamedFileSnapshot {
    pub fn new(
        path: &Path,
        cancellation: Option<&crate::rounds::control::CancellationToken>,
    ) -> Result<Self> {
        let source = super::StableFileSource::new(path)?;
        let directory = tempfile::Builder::new()
            .prefix("sigma-file-snapshot-")
            .tempdir()?;
        let path = directory.path().join("input.bin");
        let mut output = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&path)?;
        copy_consistent_snapshot(&source, cancellation, |chunk| {
            output.write_all(chunk)?;
            Ok(())
        })?;
        drop(output);
        Ok(Self { directory, path })
    }

    pub fn path(&self) -> &Path {
        debug_assert_eq!(self.path.parent(), Some(self.directory.path()));
        &self.path
    }
}
