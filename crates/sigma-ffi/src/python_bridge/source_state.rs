//! Owned native sources and bounded pull cursors for the private Python ABI.

use std::{
    cell::{Cell, Ref, RefCell},
    io::{self, Read},
    path::PathBuf,
    rc::{Rc, Weak},
};

use sigma_core::sources::{
    BytesSource, CanonicalSource, IncrementalSpoolSource, MmapFileSource, SourceChunks,
    SourcePolicy, SpoolingStreamSource, StableFileSource,
};

use super::{Response, owned};
use crate::{
    buffer,
    context::{self, CancelHandle, ContextHandle},
    exports::options_snapshot,
    handles::{OptionsHandle, observed_for_python},
    result::{FLAG_TRACE, ResultData},
    sources::ReadFn,
    status::{self, ARGUMENT, CALLBACK, FfiResult, LIMIT, OK, STATE, Status, UNSUPPORTED},
};

enum NativeSource {
    Bytes(BytesSource),
    Stable(StableFileSource),
    Mmap(MmapFileSource),
    MappedFileSnapshot {
        mapped: MmapFileSource,
        snapshot: SpoolingStreamSource,
    },
    Spool(SpoolingStreamSource),
    Incremental(IncrementalSpoolSource),
}

impl NativeSource {
    fn with_python_canonical<T>(
        &self,
        operation: impl FnOnce(&dyn CanonicalSource) -> FfiResult<T>,
    ) -> FfiResult<T> {
        match self {
            Self::Spool(value) => operation(&value.python_replay()),
            Self::Incremental(value) => operation(&value.python_replay()),
            _ => operation(self.canonical()),
        }
    }

    fn python_chunks(&self, chunk_size: usize) -> sigma_core::Result<SourceChunks<'_>> {
        match self {
            Self::Spool(value) => value.python_iter_chunks(chunk_size),
            Self::Incremental(value) => value.python_iter_chunks(chunk_size),
            _ => self.canonical().iter_chunks(chunk_size),
        }
    }

    fn canonical(&self) -> &dyn CanonicalSource {
        match self {
            Self::Bytes(value) => value,
            Self::Stable(value) => value,
            Self::Mmap(value) => value,
            Self::MappedFileSnapshot { mapped, .. } => mapped,
            Self::Spool(value) => value,
            Self::Incremental(value) => value,
        }
    }

    fn close(&mut self) {
        match self {
            Self::Bytes(_) => {}
            Self::Stable(value) => value.close(),
            Self::Mmap(value) => value.close(),
            Self::MappedFileSnapshot { mapped, snapshot } => {
                mapped.close();
                snapshot.close();
            }
            Self::Spool(value) => value.close(),
            Self::Incremental(value) => value.close(),
        }
    }

    fn info(&self) -> sigma_core::Result<(u64, bool)> {
        match self {
            Self::Incremental(value) => Ok((value.current_length()?, value.rolled_to_disk()?)),
            Self::Spool(value) => Ok((value.byte_length()?, value.rolled_to_disk()?)),
            _ => Ok((self.canonical().byte_length()?, false)),
        }
    }
}

struct SourceOwner {
    source: RefCell<NativeSource>,
    finalized: Cell<bool>,
    closed: Cell<bool>,
    cursors: RefCell<Vec<Weak<RefCell<CursorState>>>>,
}

impl SourceOwner {
    fn new(source: NativeSource) -> Self {
        let finalized = !matches!(source, NativeSource::Incremental(_));
        Self {
            source: RefCell::new(source),
            finalized: Cell::new(finalized),
            closed: Cell::new(false),
            cursors: RefCell::new(Vec::new()),
        }
    }

    fn ensure_open(&self) -> FfiResult<()> {
        if self.closed.get() {
            Err(STATE)
        } else {
            Ok(())
        }
    }

    fn close(&self) -> FfiResult<()> {
        if self.closed.replace(true) {
            return Ok(());
        }
        // A cursor owns a strong source reference; the source owns only Weak
        // cursor references. Stop every iterator/lease before closing resources.
        let mut cursors = self.cursors.try_borrow_mut().map_err(|_| STATE)?;
        for cursor in cursors.drain(..).filter_map(|cursor| cursor.upgrade()) {
            cursor.try_borrow_mut().map_err(|_| STATE)?.stop();
        }
        self.source.try_borrow_mut().map_err(|_| STATE)?.close();
        Ok(())
    }
}

pub(crate) struct NativeSourceHandle(Rc<SourceOwner>);

impl NativeSourceHandle {
    fn new(source: NativeSource) -> Self {
        Self(Rc::new(SourceOwner::new(source)))
    }

    pub(super) fn initial_stat_fingerprint(&self) -> FfiResult<Vec<i128>> {
        self.0.ensure_open()?;
        let source = self.0.source.try_borrow().map_err(|_| STATE)?;
        match &*source {
            NativeSource::Stable(value) => value.initial_stat_fingerprint().map_err(status::core),
            NativeSource::Mmap(value) => value.initial_stat_fingerprint().map_err(status::core),
            _ => Err(ARGUMENT),
        }
    }

    pub(crate) fn with_canonical<T>(
        &self,
        operation: impl FnOnce(&dyn CanonicalSource) -> FfiResult<T>,
    ) -> FfiResult<T> {
        self.0.ensure_open()?;
        if !self.0.finalized.get() {
            return Err(STATE);
        }
        let source = self.0.source.try_borrow().map_err(|_| STATE)?;
        source.with_python_canonical(operation)
    }
}

impl Drop for NativeSourceHandle {
    fn drop(&mut self) {
        let _ = self.0.close();
    }
}

struct CursorState {
    // Drop order is also enforced explicitly in stop/Drop, including unwind.
    chunks: Option<SourceChunks<'static>>,
    lease: Option<Ref<'static, NativeSource>>,
    source: Rc<SourceOwner>,
}

impl CursorState {
    fn new(source: Rc<SourceOwner>, chunk_size: usize) -> FfiResult<Self> {
        source.ensure_open()?;
        let lease = source.source.try_borrow().map_err(|_| STATE)?;
        // SAFETY: Rc pins the SourceOwner allocation. The retained Ref prevents
        // moving/mutating its NativeSource until the iterator is dropped. Neither
        // the extended guard nor iterator escapes this owner. stop and Drop
        // release chunks before lease before Rc, including failed construction.
        let lease: Ref<'static, NativeSource> = unsafe { std::mem::transmute(lease) };
        // SAFETY: this points into that same guarded, stable Rc allocation. Its
        // reference is used only while lease and source remain in CursorState.
        let value: &'static NativeSource = unsafe { &*(&*lease as *const NativeSource) };
        let chunks = value.python_chunks(chunk_size).map_err(status::core)?;
        Ok(Self {
            chunks: Some(chunks),
            lease: Some(lease),
            source,
        })
    }

    fn stop(&mut self) {
        drop(self.chunks.take());
        drop(self.lease.take());
    }

    fn next(&mut self) -> FfiResult<Option<Vec<u8>>> {
        if self.source.closed.get() {
            self.stop();
            return Err(STATE);
        }
        let Some(chunks) = &mut self.chunks else {
            return Ok(None);
        };
        let result = match chunks.next() {
            Some(Ok(chunk)) => owned(&chunk).map(Some),
            Some(Err(error)) => Err(status::core(error)),
            None => Ok(None),
        };
        if !matches!(&result, Ok(Some(_))) {
            self.stop();
        }
        result
    }
}

impl Drop for CursorState {
    fn drop(&mut self) {
        self.stop();
    }
}

pub(crate) struct SourceCursor(Rc<RefCell<CursorState>>);

struct CallbackReader {
    read: ReadFn,
    user: *mut std::ffi::c_void,
    failed: bool,
}

impl Read for CallbackReader {
    fn read(&mut self, destination: &mut [u8]) -> io::Result<usize> {
        let mut written = 0;
        // The constructor borrows this callback/user synchronously. Outputs are
        // initialized and exclusive; the callback may not retain their pointers.
        let code = unsafe {
            (self.read)(
                self.user,
                destination.as_mut_ptr(),
                destination.len(),
                &mut written,
            )
        };
        if code != OK || written > destination.len() {
            self.failed = true;
            return Err(io::Error::other("foreign source callback failed"));
        }
        Ok(written)
    }
}

pub(super) fn native_path(encoding: u32, bytes: &[u8]) -> FfiResult<PathBuf> {
    if bytes.is_empty() {
        return Err(ARGUMENT);
    }
    match encoding {
        1 => {
            #[cfg(unix)]
            {
                use std::{ffi::OsString, os::unix::ffi::OsStringExt};
                if bytes.contains(&0) {
                    return Err(ARGUMENT);
                }
                Ok(PathBuf::from(OsString::from_vec(owned(bytes)?)))
            }
            #[cfg(not(unix))]
            {
                Err(UNSUPPORTED)
            }
        }
        2 => {
            #[cfg(windows)]
            {
                use std::{ffi::OsString, os::windows::ffi::OsStringExt};
                if !bytes.len().is_multiple_of(2) {
                    return Err(ARGUMENT);
                }
                let units: Vec<_> = bytes
                    .as_chunks::<2>()
                    .0
                    .iter()
                    .map(|value| u16::from_le_bytes(*value))
                    .collect();
                if units.contains(&0) {
                    return Err(ARGUMENT);
                }
                Ok(PathBuf::from(OsString::from_wide(&units)))
            }
            #[cfg(not(windows))]
            {
                Err(UNSUPPORTED)
            }
        }
        _ => Err(ARGUMENT),
    }
}

fn policy(
    ram: u64,
    spool: u64,
    read_size: usize,
    encoding: u32,
    directory: &[u8],
) -> FfiResult<SourcePolicy> {
    let temp_dir = if encoding == 0 {
        if !directory.is_empty() {
            return Err(ARGUMENT);
        }
        None
    } else {
        Some(native_path(encoding, directory)?)
    };
    Ok(SourcePolicy {
        max_memory_bytes: ram,
        max_spool_bytes: spool,
        read_size,
        temp_dir,
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_bytes(
    data: *const u8,
    n: usize,
    out: *mut *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // Source owns a copy; caller buffers and exclusive output are disjoint.
        unsafe {
            buffer::publish(out, || {
                Ok(NativeSourceHandle::new(NativeSource::Bytes(
                    BytesSource::new(owned(buffer::input(data, n)?)?),
                )))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_file(
    kind: u32,
    encoding: u32,
    path: *const u8,
    n: usize,
    out: *mut *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // Validation clears out before opening or copying any filesystem data.
        unsafe {
            buffer::publish(out, || {
                let path = native_path(encoding, buffer::input(path, n)?)?;
                let source = match kind {
                    2 => NativeSource::Stable(StableFileSource::new(path).map_err(status::core)?),
                    3 => NativeSource::Mmap(MmapFileSource::new(path).map_err(status::core)?),
                    _ => return Err(ARGUMENT),
                };
                Ok(NativeSourceHandle::new(source))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_file_snapshot(
    encoding: u32,
    path: *const u8,
    n: usize,
    use_mmap: u8,
    token: *const CancelHandle,
    out: *mut *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // Both filesystem captures complete while the exclusive output is null.
        unsafe {
            buffer::publish(out, || {
                if use_mmap > 1 {
                    return Err(ARGUMENT);
                }
                let cancellation = context::cancellation(token)?;
                sigma_core::rounds::control::check_cancellation(cancellation)
                    .map_err(status::core)?;
                let path = native_path(encoding, buffer::input(path, n)?)?;
                let stable = StableFileSource::new(path).map_err(status::core)?;
                let snapshot =
                    sigma_core::sources::spool::private_file_snapshot(&stable, cancellation)
                        .map_err(status::core)?;
                sigma_core::rounds::control::check_cancellation(cancellation)
                    .map_err(status::core)?;
                let source = if use_mmap == 1 {
                    let mapped = MmapFileSource::from_source(&snapshot).map_err(status::core)?;
                    NativeSource::MappedFileSnapshot { mapped, snapshot }
                } else {
                    NativeSource::Spool(snapshot)
                };
                Ok(NativeSourceHandle::new(source))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_spool(
    read: Option<ReadFn>,
    user: *mut std::ffi::c_void,
    ram: u64,
    spool: u64,
    read_size: usize,
    temp_encoding: u32,
    temp: *const u8,
    temp_n: usize,
    out: *mut *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // Callback/user stay valid through this synchronous eager constructor.
        unsafe {
            buffer::publish(out, || {
                let mut reader = CallbackReader {
                    read: read.ok_or(ARGUMENT)?,
                    user,
                    failed: false,
                };
                let policy = policy(
                    ram,
                    spool,
                    read_size,
                    temp_encoding,
                    buffer::input(temp, temp_n)?,
                )?;
                let result = SpoolingStreamSource::new(&mut reader, policy);
                if reader.failed {
                    return Err(CALLBACK);
                }
                Ok(NativeSourceHandle::new(NativeSource::Spool(
                    result.map_err(status::core)?,
                )))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_incremental(
    ram: u64,
    spool: u64,
    temp_encoding: u32,
    temp: *const u8,
    temp_n: usize,
    out: *mut *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // Policy and copied native temporary-directory bytes precede allocation.
        unsafe {
            buffer::publish(out, || {
                let policy = policy(
                    ram,
                    spool,
                    1 << 20,
                    temp_encoding,
                    buffer::input(temp, temp_n)?,
                )?;
                Ok(NativeSourceHandle::new(NativeSource::Incremental(
                    IncrementalSpoolSource::new(policy).map_err(status::core)?,
                )))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_info(
    source: *const NativeSourceHandle,
    length: *mut u64,
    flags: *mut u32,
) -> Status {
    status::boundary(|| {
        // Clear every valid output even when another mandatory output is null.
        let (length, flags) = unsafe { (buffer::zero(length), buffer::zero(flags)) };
        let (length, flags) = (length?, flags?);
        // This shared source reference is guarded independently of any cursor.
        let source = &unsafe { buffer::handle(source)? }.0;
        if source.closed.get() {
            *flags = 1;
            return Ok(());
        }
        let (size, rolled) = source
            .source
            .try_borrow()
            .map_err(|_| STATE)?
            .info()
            .map_err(status::core)?;
        *length = size;
        *flags = (u32::from(rolled) << 1) | (u32::from(source.finalized.get()) << 2);
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_update(
    source: *mut NativeSourceHandle,
    data: *const u8,
    n: usize,
) -> Status {
    status::boundary(|| {
        // Mutating an active replay is rejected before a mutable state lease.
        let source = &unsafe { buffer::handle(source)? }.0;
        source.ensure_open()?;
        let data = unsafe { buffer::input(data, n)? };
        match &mut *source.source.try_borrow_mut().map_err(|_| STATE)? {
            NativeSource::Incremental(value) => value.update(data).map_err(status::core),
            _ => Err(STATE),
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_snapshot(
    source: *mut NativeSourceHandle,
    out: *mut *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // Snapshot shares the Python replay owner and borrows storage only while copying.
        unsafe {
            buffer::publish(out, || {
                let source = &buffer::handle(source)?.0;
                source.ensure_open()?;
                match &*source.source.try_borrow().map_err(|_| STATE)? {
                    NativeSource::Incremental(value) => Ok(NativeSourceHandle::new(
                        NativeSource::Spool(value.python_snapshot().map_err(status::core)?),
                    )),
                    _ => Err(STATE),
                }
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_finalize(
    source: *mut NativeSourceHandle,
) -> Status {
    status::boundary(|| {
        // The mutable borrow excludes any cursor containing an extended lease.
        let source = &unsafe { buffer::handle(source)? }.0;
        source.ensure_open()?;
        match &mut *source.source.try_borrow_mut().map_err(|_| STATE)? {
            NativeSource::Incremental(value) => {
                value.finalize().map_err(status::core)?;
                source.finalized.set(true);
                Ok(())
            }
            _ => Err(STATE),
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_evaluate(
    ctx: *const ContextHandle,
    source: *mut NativeSourceHandle,
    options: *const OptionsHandle,
    token: *const CancelHandle,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // No callback observes a mutable source reference. The shared state
        // lease prevents mutation while evaluate and result construction run.
        unsafe {
            buffer::publish(out, || {
                let context = context::context(ctx)?;
                let source = &buffer::handle(source)?.0;
                source.ensure_open()?;
                let options = options_snapshot(options)?;
                let cancellation = context::cancellation(token)?;
                let backend = options.resolve_backend(context)?;
                let source = source.source.try_borrow().map_err(|_| STATE)?;
                let (_, result) = observed_for_python(&options, || {
                    Ok((
                        (),
                        source.with_python_canonical(|source| {
                            sigma_core::rounds::evaluate::evaluate(
                                context,
                                source,
                                backend.as_deref(),
                                cancellation,
                                options.flags() & FLAG_TRACE != 0,
                            )
                            .map_err(status::core)
                        })?,
                    ))
                })?;
                Ok(result)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_free(source: *mut NativeSourceHandle) {
    // NativeSourceHandle::drop stops every iterator and lease before resources.
    unsafe { buffer::free(source) }
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_cursor_new(
    source: *mut NativeSourceHandle,
    chunk_size: usize,
    out: *mut *mut SourceCursor,
) -> Status {
    status::boundary(|| {
        // The caller owns a live source; the cursor retains its stable allocation.
        unsafe {
            buffer::publish(out, || {
                let source = &buffer::handle(source)?.0;
                let cursor = Rc::new(RefCell::new(CursorState::new(source.clone(), chunk_size)?));
                let mut cursors = source.cursors.try_borrow_mut().map_err(|_| STATE)?;
                cursors.retain(|cursor| cursor.strong_count() != 0);
                cursors.try_reserve(1).map_err(|_| LIMIT)?;
                cursors.push(Rc::downgrade(&cursor));
                Ok(SourceCursor(cursor))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_cursor_next(
    cursor: *mut SourceCursor,
    has: *mut u8,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // Tuple initialization clears both valid outputs before any ? or pull.
        let (has, out) = unsafe { (buffer::zero(has), buffer::zero(out)) };
        let (has, out) = (has?, out?);
        let cursor = unsafe { buffer::handle(cursor)? };
        let Some(chunk) = cursor.0.try_borrow_mut().map_err(|_| STATE)?.next()? else {
            return Ok(());
        };
        let mut response = Response::blob(chunk);
        response.operation = 400;
        *out = Box::into_raw(Box::new(response));
        *has = 1;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_cursor_free(cursor: *mut SourceCursor) {
    // CursorState::drop releases iterator before guard before source allocation.
    unsafe { buffer::free(cursor) }
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_cancel_query(
    token: *const CancelHandle,
    cancelled: *mut u8,
) -> Status {
    status::boundary(|| {
        // Querying shares only the atomic token; NULL means disabled cancellation.
        let cancelled = unsafe { buffer::zero(cancelled)? };
        *cancelled = u8::from(
            unsafe { context::cancellation(token)? }.is_some_and(|token| token.cancelled()),
        );
        Ok(())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{Context, Suite, rounds::control::CancellationToken};
    use std::{
        ffi::c_void,
        ptr,
        sync::atomic::{AtomicU64, Ordering},
    };

    fn pull(cursor: *mut SourceCursor) -> Result<Option<Vec<u8>>, Status> {
        let mut has = 99;
        let mut out = ptr::dangling_mut();
        // Every cursor passed by tests is live and both output locals are disjoint.
        let code = unsafe { sigma_py_v1_cursor_next(cursor, &mut has, &mut out) };
        if code != OK {
            assert_eq!(has, 0);
            assert!(out.is_null());
            return Err(code);
        }
        if has == 0 {
            assert!(out.is_null());
            return Ok(None);
        }
        // A successful pull transfers this unique response owner to the test.
        let response = unsafe { Box::from_raw(out) };
        assert_eq!(response.operation, 400);
        assert!(response.scalars.is_empty());
        assert_eq!(response.blobs.len(), 1);
        Ok(Some(response.blobs[0].clone()))
    }

    fn collect(cursor: *mut SourceCursor) -> Vec<u8> {
        let mut data = Vec::new();
        while let Some(chunk) = pull(cursor).unwrap() {
            data.extend(chunk);
        }
        data
    }

    #[test]
    fn canonical_helper_requires_finalized_open_source_and_shares_python_replays() {
        let mut source = NativeSourceHandle::new(NativeSource::Incremental(
            IncrementalSpoolSource::new(SourcePolicy::default()).unwrap(),
        ));
        let called = Cell::new(false);
        assert_eq!(
            source.with_canonical(|_| {
                called.set(true);
                Ok(())
            }),
            Err(STATE)
        );
        assert!(!called.get());
        // This live stack handle is only borrowed by finalize; it is dropped by Rust.
        unsafe {
            assert_eq!(sigma_py_v1_source_finalize(&raw mut source), OK);
        }
        assert_eq!(
            source.with_canonical(|source| source.byte_length().map_err(status::core)),
            Ok(0)
        );
        let cursor = CursorState::new(source.0.clone(), 1).unwrap();
        assert_eq!(source.with_canonical(|_| Ok(())), Ok(()));
        drop(cursor);
        assert_eq!(source.with_canonical(|_| Ok(())), Ok(()));
        source.0.close().unwrap();
        assert_eq!(source.with_canonical(|_| Ok(())), Err(STATE));
    }

    #[test]
    fn immutable_source_helpers_preserve_an_already_started_cursor() {
        let source =
            NativeSourceHandle::new(NativeSource::Bytes(BytesSource::new(b"abcde".to_vec())));
        let mut cursor = CursorState::new(source.0.clone(), 2).unwrap();
        assert_eq!(cursor.next().unwrap(), Some(b"ab".to_vec()));
        let context = Context::for_suite(Suite::Deep, &[], &[], &[]).unwrap();
        source
            .with_canonical(|input| {
                sigma_core::binding::prepare::prepare_input(
                    &context,
                    input,
                    None,
                    &CancellationToken::new(),
                )
                .map(|_| ())
                .map_err(status::core)
            })
            .unwrap();
        assert_eq!(cursor.next().unwrap(), Some(b"cd".to_vec()));
        assert_eq!(cursor.next().unwrap(), Some(b"e".to_vec()));
        assert_eq!(cursor.next().unwrap(), None);
    }

    #[test]
    fn source_first_free_stops_cursors_and_cursor_first_free_releases_lease() {
        let mut source = ptr::null_mut();
        let mut cursor = ptr::null_mut();
        // The small input and every opaque output/owner are valid and disjoint.
        unsafe {
            assert_eq!(
                sigma_py_v1_source_bytes(b"abcde".as_ptr(), 5, &mut source),
                OK
            );
            let allocation = Rc::downgrade(&(*source).0);
            assert_eq!(sigma_py_v1_cursor_new(source, 2, &mut cursor), OK);
            assert_eq!(pull(cursor).unwrap(), Some(b"ab".to_vec()));
            sigma_py_v1_source_free(source);
            assert!(allocation.upgrade().is_some());
            assert_eq!(pull(cursor), Err(STATE));
            sigma_py_v1_cursor_free(cursor);
            assert!(allocation.upgrade().is_none());

            assert_eq!(
                sigma_py_v1_source_incremental(2, 128, 0, ptr::null(), 0, &mut source),
                OK
            );
            assert_eq!(sigma_py_v1_source_update(source, b"abcde".as_ptr(), 5), OK);
            let mut snapshot = ptr::null_mut();
            assert_eq!(sigma_py_v1_source_snapshot(source, &mut snapshot), OK);
            assert_eq!(sigma_py_v1_source_update(source, b"f".as_ptr(), 1), OK);
            assert_eq!(sigma_py_v1_cursor_new(snapshot, 2, &mut cursor), OK);
            assert_eq!(collect(cursor), b"abcde");
            sigma_py_v1_cursor_free(cursor);
            sigma_py_v1_source_free(snapshot);
            snapshot = ptr::null_mut();
            assert_eq!(sigma_py_v1_source_finalize(source), OK);
            assert_eq!(sigma_py_v1_cursor_new(source, 2, &mut cursor), OK);
            assert_eq!(pull(cursor).unwrap(), Some(b"ab".to_vec()));
            assert_eq!(sigma_py_v1_source_snapshot(source, &mut snapshot), OK);
            assert!(!snapshot.is_null());
            assert_eq!(pull(cursor), Err(status::CHANGED));
            sigma_py_v1_cursor_free(cursor);
            sigma_py_v1_source_free(snapshot);
            snapshot = ptr::null_mut();
            assert_eq!(sigma_py_v1_source_snapshot(source, &mut snapshot), OK);
            assert_eq!(sigma_py_v1_cursor_new(snapshot, 2, &mut cursor), OK);
            assert_eq!(collect(cursor), b"abcdef");
            sigma_py_v1_cursor_free(cursor);
            sigma_py_v1_source_free(snapshot);
            sigma_py_v1_source_free(source);
        }
    }

    struct Input {
        position: usize,
        calls: usize,
        failed: bool,
    }

    unsafe extern "C" fn read(
        user: *mut c_void,
        destination: *mut u8,
        capacity: usize,
        written: *mut usize,
    ) -> Status {
        // The test lends this Input and the constructor invokes it synchronously.
        let value = unsafe { &mut *user.cast::<Input>() };
        value.calls += 1;
        if value.failed {
            unsafe {
                *written = usize::MAX;
            }
            return status::IO;
        }
        let data = b"abcde";
        let count = (data.len() - value.position).min(capacity).min(2);
        // The callback outputs are exclusive and the input is stable/nonoverlapping.
        unsafe {
            ptr::copy_nonoverlapping(data.as_ptr().add(value.position), destination, count);
            *written = count;
        }
        value.position += count;
        OK
    }

    #[test]
    fn eager_spool_policy_callback_errors_and_all_outputs_follow_the_contract() {
        let mut input = Input {
            position: 0,
            calls: 0,
            failed: false,
        };
        let mut source = ptr::null_mut();
        let mut cursor = ptr::null_mut();
        // The source eagerly consumes this borrowed callback without closing it.
        unsafe {
            assert_eq!(
                sigma_py_v1_source_spool(
                    Some(read),
                    (&raw mut input).cast(),
                    12,
                    4,
                    3,
                    0,
                    ptr::null(),
                    0,
                    &mut source
                ),
                LIMIT
            );
            assert!(source.is_null());
            assert!(input.calls > 0);
            input.position = 0;
            assert_eq!(
                sigma_py_v1_source_spool(
                    Some(read),
                    (&raw mut input).cast(),
                    12,
                    9,
                    3,
                    0,
                    ptr::null(),
                    0,
                    &mut source
                ),
                OK
            );
            assert_eq!(input.position, 5);
            let mut length = 99;
            let mut flags = 99;
            assert_eq!(sigma_py_v1_source_info(source, &mut length, &mut flags), OK);
            assert_eq!((length, flags), (5, 4)); // RAM clamped to 9, no rollover.
            assert_eq!(sigma_py_v1_cursor_new(source, 2, &mut cursor), OK);
            let mut has = 99;
            let mut response = ptr::dangling_mut();
            assert_eq!(
                sigma_py_v1_cursor_next(cursor, ptr::null_mut(), &mut response),
                ARGUMENT
            );
            assert!(response.is_null());
            assert_eq!(
                sigma_py_v1_cursor_next(cursor, &mut has, ptr::null_mut()),
                ARGUMENT
            );
            assert_eq!(has, 0);
            assert_eq!(collect(cursor), b"abcde");
            sigma_py_v1_cursor_free(cursor);
            sigma_py_v1_source_free(source);
            input.failed = true;
            assert_eq!(
                sigma_py_v1_source_spool(
                    Some(read),
                    (&raw mut input).cast(),
                    12,
                    9,
                    3,
                    0,
                    ptr::null(),
                    0,
                    &mut source
                ),
                CALLBACK
            );
            assert!(source.is_null());
        }
    }

    struct Directory(PathBuf);
    impl Directory {
        fn new() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            loop {
                let path = std::env::temp_dir().join(format!(
                    "sigma-private-source-{}-{}",
                    std::process::id(),
                    NEXT.fetch_add(1, Ordering::Relaxed)
                ));
                match std::fs::create_dir(&path) {
                    Ok(()) => return Self(path),
                    Err(error) if error.kind() == io::ErrorKind::AlreadyExists => continue,
                    Err(error) => panic!("create test directory: {error}"),
                }
            }
        }
    }
    impl Drop for Directory {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[cfg(unix)]
    #[test]
    fn file_construction_is_eager_and_private_mmap_survives_original_mutation() {
        use std::os::unix::ffi::OsStrExt;
        let directory = Directory::new();
        let path = directory.0.join("source.bin");
        std::fs::write(&path, b"abcde").unwrap();
        let bytes = path.as_os_str().as_bytes();
        let mut stable = ptr::null_mut();
        let mut mapped = ptr::null_mut();
        let mut cursor = ptr::null_mut();
        // The path bytes remain immutable throughout each eager constructor.
        unsafe {
            assert_eq!(
                sigma_py_v1_source_file(2, 1, bytes.as_ptr(), bytes.len(), &mut stable),
                OK
            );
            assert_eq!(
                sigma_py_v1_source_file(3, 1, bytes.as_ptr(), bytes.len(), &mut mapped),
                OK
            );
            std::fs::write(&path, b"changed input").unwrap();
            assert_eq!(
                sigma_py_v1_cursor_new(stable, 2, &mut cursor),
                status::CHANGED
            );
            assert!(cursor.is_null());
            assert_eq!(sigma_py_v1_cursor_new(mapped, 2, &mut cursor), OK);
            assert_eq!(collect(cursor), b"abcde");
            sigma_py_v1_source_free(mapped);
            assert_eq!(pull(cursor), Err(STATE));
            sigma_py_v1_cursor_free(cursor);
            sigma_py_v1_source_free(stable);
            let raw = directory.0.as_os_str().as_bytes();
            let mut incremental = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_source_incremental(
                    2,
                    128,
                    1,
                    raw.as_ptr(),
                    raw.len(),
                    &mut incremental
                ),
                OK
            );
            assert_eq!(
                sigma_py_v1_source_update(incremental, b"abcde".as_ptr(), 5),
                OK
            );
            let mut length = 0;
            let mut flags = 0;
            assert_eq!(
                sigma_py_v1_source_info(incremental, &mut length, &mut flags),
                OK
            );
            assert_eq!((length, flags), (5, 2));
            sigma_py_v1_source_free(incremental);
        }
        assert_eq!(std::fs::read_dir(&directory.0).unwrap().count(), 1);
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn eager_file_snapshot_retains_both_copies_and_cleans_up() {
        use std::os::unix::ffi::OsStrExt;
        const CHILD_DIRECTORY: &str = "SIGMA_FFI_SNAPSHOT_CHILD_DIRECTORY";
        fn private_bytes(directory: &std::path::Path) -> u64 {
            std::fs::read_dir("/proc/self/fd")
                .unwrap()
                .filter_map(|entry| {
                    let fd = entry.ok()?.path();
                    std::fs::read_link(&fd)
                        .ok()?
                        .starts_with(directory)
                        .then(|| std::fs::metadata(fd).ok().map(|value| value.len()))
                        .flatten()
                })
                .sum()
        }
        if let Some(directory) = std::env::var_os(CHILD_DIRECTORY) {
            let directory = PathBuf::from(directory);
            let path = directory.join("source.bin");
            let bytes = path.as_os_str().as_bytes();
            let mut source = ptr::null_mut();
            let mut cursor = ptr::null_mut();
            // Every eager source owns its two captures independently of pathname.
            unsafe {
                for use_mmap in [0, 1] {
                    std::fs::write(&path, b"abcde").unwrap();
                    assert_eq!(
                        sigma_py_v1_source_file_snapshot(
                            1,
                            bytes.as_ptr(),
                            bytes.len(),
                            use_mmap,
                            ptr::null(),
                            &mut source
                        ),
                        OK
                    );
                    assert_eq!(
                        private_bytes(&directory),
                        if use_mmap == 1 { 10 } else { 5 }
                    );
                    std::fs::write(&path, b"changed input").unwrap();
                    assert_eq!(sigma_py_v1_cursor_new(source, 2, &mut cursor), OK);
                    assert_eq!(collect(cursor), b"abcde");
                    sigma_py_v1_cursor_free(cursor);
                    sigma_py_v1_source_free(source);
                    assert_eq!(private_bytes(&directory), 0);
                }
                std::fs::remove_file(&path).unwrap();
                let token = CancelHandle(CancellationToken::new());
                token.0.cancel();
                assert_eq!(
                    sigma_py_v1_source_file_snapshot(
                        1,
                        bytes.as_ptr(),
                        bytes.len(),
                        1,
                        &token,
                        &mut source
                    ),
                    status::CANCELLED
                );
                assert!(source.is_null());
                assert_eq!(private_bytes(&directory), 0);
            }
            return;
        }
        let directory = Directory::new();
        let full_name = concat!(
            module_path!(),
            "::eager_file_snapshot_retains_both_copies_and_cleans_up"
        );
        let name = full_name
            .strip_prefix(concat!(env!("CARGO_CRATE_NAME"), "::"))
            .unwrap();
        let result = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", name, "--nocapture"])
            .env("TMPDIR", &directory.0)
            .env(CHILD_DIRECTORY, &directory.0)
            .output()
            .unwrap();
        assert!(
            result.status.success(),
            "{}\n{}",
            String::from_utf8_lossy(&result.stdout),
            String::from_utf8_lossy(&result.stderr)
        );
        assert_eq!(std::fs::read_dir(&directory.0).unwrap().count(), 0);
    }

    #[test]
    fn native_source_evaluation_keeps_result_ownership_and_cancel_query_is_atomic() {
        let context =
            ContextHandle(Context::for_suite(Suite::Deep, b"private source", &[], &[]).unwrap());
        let cancel = CancelHandle(CancellationToken::new());
        let mut source = ptr::null_mut();
        let mut result = ptr::null_mut();
        let mut cancelled = 99;
        // Handles and output locals live for every synchronous call below.
        unsafe {
            assert_eq!(
                sigma_py_v1_source_bytes(b"abcde".as_ptr(), 5, &mut source),
                OK
            );
            assert_eq!(sigma_py_v1_cancel_query(ptr::null(), &mut cancelled), OK);
            assert_eq!(cancelled, 0);
            assert_eq!(
                sigma_py_v1_source_evaluate(&context, source, ptr::null(), &cancel, &mut result),
                OK
            );
            let expected = sigma_core::api::hash_bytes(&context.0, b"abcde", None, None).unwrap();
            sigma_py_v1_source_free(source);
            assert_eq!((&*result).digest(), &expected);
            buffer::free(result);
            cancel.0.cancel();
            assert_eq!(sigma_py_v1_cancel_query(&cancel, &mut cancelled), OK);
            assert_eq!(cancelled, 1);
            assert_eq!(
                sigma_py_v1_source_bytes(b"abcde".as_ptr(), 5, &mut source),
                OK
            );
            assert_eq!(
                sigma_py_v1_source_evaluate(&context, source, ptr::null(), &cancel, &mut result),
                status::CANCELLED
            );
            assert!(result.is_null());
            sigma_py_v1_source_free(source);
        }
    }
}
