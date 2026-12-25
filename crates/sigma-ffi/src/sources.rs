//! Owned source descriptions and synchronous, borrowed callback adapters.

use std::{
    cell::{Cell, RefCell},
    ffi::c_void,
    io::{self, Read},
    path::PathBuf,
};

use sigma_core::{
    Context,
    backends::DeepBranchBackend,
    rounds::{
        control::{CancellationToken, check_cancellation},
        evaluate::{Evaluation, evaluate},
    },
    sources::{
        BytesSource, CanonicalSource, FileOptions, SourceChunks, SourcePolicy, evaluate_file,
        evaluate_reader, validate_chunk_size,
    },
    spec::ids::RoundProfileId,
};

use crate::status::{self, ARGUMENT, CALLBACK, FfiResult, LIMIT, OK, STATE, Status, UNSUPPORTED};

pub type ReadFn = unsafe extern "C" fn(*mut c_void, *mut u8, usize, *mut usize) -> Status;
pub type ResetFn = unsafe extern "C" fn(*mut c_void) -> Status;

#[derive(Clone, Copy)]
struct Callback {
    read: ReadFn,
    user: *mut c_void,
}

impl Callback {
    fn read(self, buffer: &mut [u8], failed: &Cell<bool>) -> io::Result<usize> {
        let mut written = 0;
        // Constructors require the callback/user to remain valid. The buffer
        // and scalar are initialized, exclusive, and borrowed only for this call.
        let code =
            unsafe { (self.read)(self.user, buffer.as_mut_ptr(), buffer.len(), &mut written) };
        if code != OK || written > buffer.len() {
            failed.set(true);
            return Err(io::Error::other("foreign source callback failed"));
        }
        Ok(written)
    }
}

enum SourceState {
    Bytes(BytesSource),
    File {
        path: PathBuf,
        options: FileOptions,
    },
    Reader {
        callback: Callback,
        consumed: bool,
    },
    Replay {
        callback: Callback,
        reset: ResetFn,
        length: u64,
    },
}

pub struct Source {
    state: RefCell<SourceState>,
    poisoned: Cell<bool>,
}

impl Source {
    fn new(state: SourceState) -> Self {
        Self {
            state: RefCell::new(state),
            poisoned: Cell::new(false),
        }
    }

    pub fn bytes(data: &[u8]) -> FfiResult<Self> {
        let mut copy = Vec::new();
        copy.try_reserve_exact(data.len()).map_err(|_| LIMIT)?;
        copy.extend_from_slice(data);
        Ok(Self::new(SourceState::Bytes(BytesSource::new(copy))))
    }

    /// Validate and copy only. Opening is deferred until evaluation.
    pub fn file(encoding: u32, path: &[u8], flags: u32) -> FfiResult<Self> {
        if flags & !3 != 0 {
            return Err(ARGUMENT);
        }
        let path = native_path(encoding, path)?;
        Ok(Self::new(SourceState::File {
            path,
            options: FileOptions {
                snapshot: flags & 1 != 0,
                use_mmap: flags & 2 != 0,
            },
        }))
    }

    /// # Safety
    /// Callback and user storage remain valid until this source is freed and
    /// every synchronous operation has returned. No unwind crosses the callback.
    pub unsafe fn reader(read: Option<ReadFn>, user: *mut c_void) -> FfiResult<Self> {
        let callback = Callback {
            read: read.ok_or(ARGUMENT)?,
            user,
        };
        Ok(Self::new(SourceState::Reader {
            callback,
            consumed: false,
        }))
    }

    /// # Safety
    /// Both callbacks and user storage satisfy the same lifetime and no-unwind
    /// requirements as `reader`. Reset starts a fresh exact-length replay.
    pub unsafe fn replay(
        length: u64,
        read: Option<ReadFn>,
        reset: Option<ResetFn>,
        user: *mut c_void,
    ) -> FfiResult<Self> {
        let callback = Callback {
            read: read.ok_or(ARGUMENT)?,
            user,
        };
        Ok(Self::new(SourceState::Replay {
            callback,
            reset: reset.ok_or(ARGUMENT)?,
            length,
        }))
    }

    pub(crate) fn with_canonical<T>(
        &self,
        operation: impl FnOnce(&dyn CanonicalSource) -> FfiResult<T>,
    ) -> FfiResult<T> {
        let mut state = self.state.try_borrow_mut().map_err(|_| STATE)?;
        if self.poisoned.get() {
            return Err(STATE);
        }
        if !matches!(&*state, SourceState::Bytes(_) | SourceState::Replay { .. }) {
            return Err(ARGUMENT);
        }
        let callback_failed = Cell::new(false);
        self.poisoned.set(true);
        let result = match &mut *state {
            SourceState::Bytes(bytes) => operation(bytes),
            SourceState::Replay {
                callback,
                reset,
                length,
            } => {
                let source = ReplaySource {
                    callback: *callback,
                    reset: *reset,
                    length: *length,
                    failed: &callback_failed,
                };
                operation(&source)
            }
            _ => unreachable!("source family checked before borrowing callback"),
        };
        self.poisoned.set(false);
        if callback_failed.get() {
            Err(CALLBACK)
        } else {
            result
        }
    }

    pub fn evaluate(
        &self,
        context: &Context,
        policy: &SourcePolicy,
        backend: Option<&dyn DeepBranchBackend>,
        cancellation: Option<&CancellationToken>,
        retain_trace: bool,
    ) -> FfiResult<Evaluation> {
        self.evaluate_inner(context, policy, backend, cancellation, retain_trace, false)
    }

    pub(crate) fn evaluate_for_python(
        &self,
        context: &Context,
        policy: &SourcePolicy,
        backend: Option<&dyn DeepBranchBackend>,
        cancellation: Option<&CancellationToken>,
        retain_trace: bool,
    ) -> FfiResult<Evaluation> {
        self.evaluate_inner(context, policy, backend, cancellation, retain_trace, true)
    }

    fn evaluate_inner(
        &self,
        context: &Context,
        policy: &SourcePolicy,
        backend: Option<&dyn DeepBranchBackend>,
        cancellation: Option<&CancellationToken>,
        retain_trace: bool,
        defer_wide_guard: bool,
    ) -> FfiResult<Evaluation> {
        // Keep only an immutable handle reference across user code. RefCell
        // rejects reentry before producing another mutable source reference.
        let mut state = self.state.try_borrow_mut().map_err(|_| STATE)?;
        if self.poisoned.get() || matches!(&*state, SourceState::Reader { consumed: true, .. }) {
            return Err(STATE);
        }
        if !defer_wide_guard
            && context.fields().round_profile == RoundProfileId::WideOnce
            && backend.is_some()
        {
            return Err(ARGUMENT);
        }
        check_cancellation(cancellation).map_err(status::core)?;
        let callback_failed = Cell::new(false);
        // An internal unwind skips the normal reset. The outer C boundary then
        // reports INTERNAL and subsequent use is limited to source_free.
        self.poisoned.set(true);
        let result = match &mut *state {
            SourceState::Bytes(bytes) => {
                evaluate(context, bytes, backend, cancellation, retain_trace)
            }
            SourceState::File { path, options } => evaluate_file(
                context,
                path.as_path(),
                *options,
                backend,
                cancellation,
                retain_trace,
            ),
            SourceState::Reader { callback, consumed } => {
                let mut reader = CallbackReader {
                    callback: *callback,
                    consumed,
                    failed: &callback_failed,
                };
                evaluate_reader(
                    context,
                    &mut reader,
                    policy.clone(),
                    backend,
                    cancellation,
                    retain_trace,
                )
            }
            SourceState::Replay {
                callback,
                reset,
                length,
            } => {
                let source = ReplaySource {
                    callback: *callback,
                    reset: *reset,
                    length: *length,
                    failed: &callback_failed,
                };
                evaluate(context, &source, backend, cancellation, retain_trace)
            }
        };
        self.poisoned.set(false);
        if callback_failed.get() {
            return Err(CALLBACK);
        }
        result.map_err(status::core)
    }
}

struct CallbackReader<'a> {
    callback: Callback,
    consumed: &'a mut bool,
    failed: &'a Cell<bool>,
}

impl Read for CallbackReader<'_> {
    fn read(&mut self, data: &mut [u8]) -> io::Result<usize> {
        *self.consumed = true;
        self.callback.read(data, self.failed)
    }
}

struct ReplaySource<'a> {
    callback: Callback,
    reset: ResetFn,
    length: u64,
    failed: &'a Cell<bool>,
}

impl CanonicalSource for ReplaySource<'_> {
    fn byte_length(&self) -> sigma_core::Result<u64> {
        Ok(self.length)
    }

    fn iter_chunks(&self, chunk_size: usize) -> sigma_core::Result<SourceChunks<'_>> {
        validate_chunk_size(chunk_size)?;
        // No callback pointer or user storage is retained beyond the owning
        // Source, and this reset occurs synchronously on the calling thread.
        if unsafe { (self.reset)(self.callback.user) } != OK {
            self.failed.set(true);
            return Err(io::Error::other("foreign source reset failed").into());
        }
        let mut done = false;
        Ok(Box::new(std::iter::from_fn(move || {
            if done {
                return None;
            }
            let mut buffer = vec![0; chunk_size];
            match self.callback.read(&mut buffer, self.failed) {
                Ok(0) => {
                    done = true;
                    None
                }
                Ok(count) => {
                    buffer.truncate(count);
                    Some(Ok(std::borrow::Cow::Owned(buffer)))
                }
                Err(error) => {
                    done = true;
                    Some(Err(error.into()))
                }
            }
        })))
    }
}

fn native_path(encoding: u32, path: &[u8]) -> FfiResult<PathBuf> {
    match encoding {
        1 => {
            #[cfg(unix)]
            {
                use std::{ffi::OsString, os::unix::ffi::OsStringExt};
                if path.is_empty() || path.contains(&0) {
                    return Err(ARGUMENT);
                }
                Ok(PathBuf::from(OsString::from_vec(path.to_vec())))
            }
            #[cfg(not(unix))]
            {
                let _ = path;
                Err(UNSUPPORTED)
            }
        }
        2 => {
            #[cfg(windows)]
            {
                use std::{ffi::OsString, os::windows::ffi::OsStringExt};
                if path.is_empty() || !path.len().is_multiple_of(2) {
                    return Err(ARGUMENT);
                }
                let units: Vec<_> = path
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
                let _ = path;
                Err(UNSUPPORTED)
            }
        }
        _ => Err(ARGUMENT),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{Suite, outputs::digest::digest_from_evaluation};

    fn context(suite: Suite) -> Context {
        Context::for_suite(suite, b"", b"", b"").unwrap()
    }

    struct Input {
        data: Vec<u8>,
        position: usize,
        calls: usize,
        resets: usize,
        fail_read: bool,
        fail_reset: bool,
        oversized: bool,
        fail_on_call: Option<usize>,
        change_on_reset: bool,
    }
    impl Input {
        fn new() -> Self {
            Self {
                data: b"ab\0c".to_vec(),
                position: 0,
                calls: 0,
                resets: 0,
                fail_read: false,
                fail_reset: false,
                oversized: false,
                fail_on_call: None,
                change_on_reset: false,
            }
        }
    }

    unsafe extern "C" fn read(
        user: *mut c_void,
        destination: *mut u8,
        capacity: usize,
        written: *mut usize,
    ) -> Status {
        // Every test lends one live Input for the entire synchronous call.
        let input = unsafe { &mut *user.cast::<Input>() };
        input.calls += 1;
        if input.fail_read || input.fail_on_call == Some(input.calls) {
            // An error must discard this output count rather than process it.
            unsafe {
                *written = usize::MAX;
            }
            return status::IO;
        }
        if input.oversized {
            unsafe {
                *written = capacity + 1;
            }
            return OK;
        }
        let count = (input.data.len() - input.position).min(capacity).min(2);
        // Both regions are live and disjoint; count is bounded by capacity.
        unsafe {
            std::ptr::copy_nonoverlapping(
                input.data.as_ptr().add(input.position),
                destination,
                count,
            );
            *written = count;
        }
        input.position += count;
        OK
    }

    unsafe extern "C" fn reset(user: *mut c_void) -> Status {
        let input = unsafe { &mut *user.cast::<Input>() };
        input.resets += 1;
        if input.fail_reset {
            return status::IO;
        }
        if input.change_on_reset && input.resets == 2 {
            input.data[0] ^= 1;
        }
        input.position = 0;
        OK
    }

    #[test]
    fn bytes_are_owned_and_results_outlive_the_source() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let context = context(suite);
            let mut input = b"ab\0c".to_vec();
            let source = Source::bytes(&input).unwrap();
            input.fill(0);
            let evaluation = source
                .evaluate(&context, &SourcePolicy::default(), None, None, false)
                .unwrap();
            drop(source);
            let expected = Source::bytes(b"ab\0c")
                .unwrap()
                .evaluate(&context, &SourcePolicy::default(), None, None, false)
                .unwrap();
            assert_eq!(
                digest_from_evaluation(&evaluation).unwrap(),
                digest_from_evaluation(&expected).unwrap()
            );
        }
    }

    #[test]
    fn reader_is_single_use_only_after_the_first_callback() {
        let context = context(Suite::Wide);
        let mut input = Input::new();
        // The source is dropped before Input; callbacks never keep output pointers.
        let source =
            unsafe { Source::reader(Some(read), (&mut input as *mut Input).cast()) }.unwrap();
        let cancel = CancellationToken::new();
        cancel.cancel();
        assert!(matches!(
            source.evaluate(
                &context,
                &SourcePolicy::default(),
                None,
                Some(&cancel),
                false
            ),
            Err(status::CANCELLED)
        ));
        let invalid = SourcePolicy {
            read_size: 0,
            ..SourcePolicy::default()
        };
        assert!(matches!(
            source.evaluate(&context, &invalid, None, None, false),
            Err(ARGUMENT)
        ));
        assert_eq!(input.calls, 0);
        source
            .evaluate(&context, &SourcePolicy::default(), None, None, false)
            .unwrap();
        assert_eq!(input.calls, 3);
        assert!(matches!(
            source.evaluate(&context, &SourcePolicy::default(), None, None, false),
            Err(STATE)
        ));
        assert_eq!(input.calls, 3);
        drop(source);
        assert_eq!(input.position, 4); // No close/reset callback ran on destruction.
    }

    #[test]
    fn replay_resets_each_exact_pass_and_can_be_evaluated_again() {
        let context = context(Suite::DeepVector);
        let mut input = Input::new();
        let source = unsafe {
            Source::replay(
                4,
                Some(read),
                Some(reset),
                (&mut input as *mut Input).cast(),
            )
        }
        .unwrap();
        for repetitions in 1..=2 {
            source
                .evaluate(&context, &SourcePolicy::default(), None, None, false)
                .unwrap();
            assert_eq!(input.resets, 3 * repetitions);
            assert_eq!(input.calls, 9 * repetitions);
        }
        drop(source);
        assert_eq!(input.resets, 6);
    }

    #[test]
    fn callback_failures_and_declared_length_errors_remain_distinct() {
        let context = context(Suite::Wide);
        for (fail_read, fail_reset, oversized) in [
            (true, false, false),
            (false, true, false),
            (false, false, true),
        ] {
            let mut input = Input {
                fail_read,
                fail_reset,
                oversized,
                ..Input::new()
            };
            let source = unsafe {
                Source::replay(
                    4,
                    Some(read),
                    Some(reset),
                    (&mut input as *mut Input).cast(),
                )
            }
            .unwrap();
            assert!(matches!(
                source.evaluate(&context, &SourcePolicy::default(), None, None, false),
                Err(CALLBACK)
            ));
        }
        for length in [3, 5] {
            let mut input = Input::new();
            let source = unsafe {
                Source::replay(
                    length,
                    Some(read),
                    Some(reset),
                    (&mut input as *mut Input).cast(),
                )
            }
            .unwrap();
            assert!(matches!(
                source.evaluate(&context, &SourcePolicy::default(), None, None, false),
                Err(status::CHANGED)
            ));
        }
        let mut input = Input {
            change_on_reset: true,
            ..Input::new()
        };
        let source = unsafe {
            Source::replay(
                4,
                Some(read),
                Some(reset),
                (&mut input as *mut Input).cast(),
            )
        }
        .unwrap();
        assert!(matches!(
            source.evaluate(&context, &SourcePolicy::default(), None, None, false),
            Err(status::CHANGED)
        ));
        assert_eq!(input.resets, 2);
        let mut input = Input {
            fail_on_call: Some(2),
            ..Input::new()
        };
        let source =
            unsafe { Source::reader(Some(read), (&mut input as *mut Input).cast()) }.unwrap();
        assert!(matches!(
            source.evaluate(&context, &SourcePolicy::default(), None, None, false),
            Err(CALLBACK)
        ));
        assert_eq!(input.position, 2);
        assert!(matches!(
            source.evaluate(&context, &SourcePolicy::default(), None, None, false),
            Err(STATE)
        ));
        // Null user data is allowed when a callback has no per-user state;
        // missing function pointers are always invalid and never invoked.
        unsafe {
            assert!(matches!(
                Source::reader(None, std::ptr::null_mut()),
                Err(ARGUMENT)
            ));
            assert!(matches!(
                Source::replay(0, Some(read), None, std::ptr::null_mut()),
                Err(ARGUMENT)
            ));
        }
    }

    #[test]
    fn exclusive_borrow_rejects_reentry_and_unwind_poisons_the_source() {
        let context = context(Suite::Wide);
        let source = Source::bytes(b"abc").unwrap();
        let borrowed = source.state.borrow_mut();
        assert!(matches!(
            source.evaluate(&context, &SourcePolicy::default(), None, None, false),
            Err(STATE)
        ));
        drop(borrowed);
        let phases =
            sigma_core::instrumentation::observe_phases(|_| panic!("sentinel phase failure"));
        let status = status::boundary(|| {
            source
                .evaluate(&context, &SourcePolicy::default(), None, None, false)
                .map(|_| ())
        });
        assert_eq!(status, status::INTERNAL);
        drop(phases);
        assert!(matches!(
            source.evaluate(&context, &SourcePolicy::default(), None, None, false),
            Err(STATE)
        ));
    }

    #[test]
    fn file_constructor_is_lazy_and_validates_native_encoding() {
        assert!(matches!(Source::file(99, b"anything", 0), Err(ARGUMENT)));
        assert!(matches!(Source::file(1, b"anything", 4), Err(ARGUMENT)));
        #[cfg(unix)]
        {
            assert!(matches!(Source::file(1, b"", 0), Err(ARGUMENT)));
            assert!(matches!(Source::file(1, b"ab\0c", 0), Err(ARGUMENT)));
            assert!(matches!(Source::file(2, b"a\0", 0), Err(UNSUPPORTED)));
            let source = Source::file(1, b"/sigma-test-nonexistent-\xff/input", 0).unwrap();
            let cancel = CancellationToken::new();
            cancel.cancel();
            assert!(matches!(
                source.evaluate(
                    &context(Suite::Wide),
                    &SourcePolicy::default(),
                    None,
                    Some(&cancel),
                    false
                ),
                Err(status::CANCELLED)
            ));
            assert!(matches!(
                source.evaluate(
                    &context(Suite::Wide),
                    &SourcePolicy::default(),
                    None,
                    None,
                    false
                ),
                Err(status::IO)
            ));
        }
        #[cfg(windows)]
        {
            assert!(matches!(Source::file(1, b"anything", 0), Err(UNSUPPORTED)));
            assert!(matches!(Source::file(2, b"a", 0), Err(ARGUMENT)));
            assert!(matches!(Source::file(2, &[0, 0], 0), Err(ARGUMENT)));
            assert!(Source::file(2, &[0x61, 0, 0x00, 0xd8], 0).is_ok());
        }
    }
}
