//! Validated logical options; operations and hashers own independent clones.

use std::{ffi::c_void, sync::Arc};

use sigma_core::{
    Context,
    backends::{
        DeepBranchBackend, ProcessDeepBranchBackend, SerialDeepBranchBackend,
        ThreadDeepBranchBackend, branches::BuiltinSchedulerBackend,
    },
    sources::{SourcePolicy, validate_chunk_size},
    spec::ids::RoundProfileId,
};

use crate::{
    backend::{CallbackBackend, PROCESS_SUPPORTED, RunFn, installed_worker},
    status::{self, ARGUMENT, BACKEND, FfiResult, RANGE, UNSUPPORTED},
};

#[derive(Clone, Default)]
enum BackendChoice {
    #[default]
    Default,
    Serial,
    Threads(u16),
    Processes(u16),
    Custom(Arc<CallbackBackend>),
    BuiltinScheduler(Arc<BuiltinSchedulerBackend>),
}

#[derive(Clone, Default)]
pub struct Options {
    policy: SourcePolicy,
    backend: BackendChoice,
    flags: u32,
    capture_limit: usize,
}

impl Options {
    pub fn limits(&mut self, ram: u64, spool: u64, read_size: usize) -> FfiResult<()> {
        if ram == 0 {
            return Err(ARGUMENT);
        }
        validate_chunk_size(read_size).map_err(status::core)?;
        self.policy = SourcePolicy {
            max_memory_bytes: ram,
            max_spool_bytes: spool,
            read_size,
            temp_dir: self.policy.temp_dir.clone(),
        };
        Ok(())
    }

    pub fn backend(&mut self, kind: u32, workers: u32) -> FfiResult<()> {
        let choice = match kind {
            0 if workers == 0 => BackendChoice::Default,
            1 if workers == 0 => BackendChoice::Serial,
            2 if workers <= 64 => BackendChoice::Threads(workers as u16),
            3 if workers <= 64 => {
                if !PROCESS_SUPPORTED {
                    return Err(UNSUPPORTED);
                }
                BackendChoice::Processes(workers as u16)
            }
            _ => return Err(ARGUMENT),
        };
        self.backend = choice;
        Ok(())
    }

    /// # Safety
    /// run/user remain valid through all derived options and hashers. The callback
    /// completes synchronously on the calling thread without unwinding through C.
    // Arc retains logical ownership for Hasher; it does not grant Send/Sync.
    #[allow(clippy::arc_with_non_send_sync)]
    pub unsafe fn custom(&mut self, run: Option<RunFn>, user: *mut c_void) -> FfiResult<()> {
        let run = run.ok_or(ARGUMENT)?;
        // The FFI caller transfers the callback lifetime/no-unwind contract.
        let backend = unsafe { CallbackBackend::new(run, user) };
        self.backend = BackendChoice::Custom(Arc::new(backend));
        Ok(())
    }

    /// # Safety
    /// Same synchronous callback lifetime as custom(); only the private Python
    /// exact built-in scheduler adapter may select this compatibility boundary.
    #[allow(clippy::arc_with_non_send_sync)]
    pub(crate) unsafe fn builtin_scheduler(
        &mut self,
        run: Option<RunFn>,
        user: *mut c_void,
    ) -> FfiResult<()> {
        let run = run.ok_or(ARGUMENT)?;
        let callback = unsafe { CallbackBackend::new(run, user) };
        self.backend =
            BackendChoice::BuiltinScheduler(Arc::new(BuiltinSchedulerBackend::new(move |tasks| {
                callback.execute(tasks)
            })));
        Ok(())
    }

    pub fn observe(&mut self, flags: u32, limit: u64) -> FfiResult<()> {
        if flags & !15 != 0 || ((flags & 4 != 0) != (limit != 0)) {
            return Err(ARGUMENT);
        }
        let limit = usize::try_from(limit).map_err(|_| RANGE)?;
        if limit > isize::MAX as usize {
            return Err(RANGE);
        }
        self.flags = flags;
        self.capture_limit = limit;
        Ok(())
    }

    pub fn resolve_backend(
        &self,
        context: &Context,
    ) -> FfiResult<Option<Arc<dyn DeepBranchBackend>>> {
        if !matches!(self.backend, BackendChoice::Default)
            && context.fields().round_profile == RoundProfileId::WideOnce
        {
            return Err(ARGUMENT);
        }
        self.resolve_backend_for_hasher()
    }

    /// Python incremental construction defers the Wide/backend rejection until
    /// evaluation, after the original checkpoint/finalize consumption boundary.
    pub(crate) fn resolve_backend_for_hasher(
        &self,
    ) -> FfiResult<Option<Arc<dyn DeepBranchBackend>>> {
        Ok(match &self.backend {
            BackendChoice::Default => None,
            BackendChoice::Serial => Some(Arc::new(SerialDeepBranchBackend)),
            BackendChoice::Threads(workers) => Some(Arc::new(
                ThreadDeepBranchBackend::new(*workers).map_err(status::core)?,
            )),
            BackendChoice::Processes(workers) => {
                let path = installed_worker()?;
                Some(Arc::new(
                    ProcessDeepBranchBackend::new(*workers, path).map_err(|_| BACKEND)?,
                ))
            }
            BackendChoice::Custom(backend) => Some(backend.clone()),
            BackendChoice::BuiltinScheduler(backend) => Some(backend.clone()),
        })
    }

    pub(crate) fn policy(&self) -> &SourcePolicy {
        &self.policy
    }
    pub(crate) fn flags(&self) -> u32 {
        self.flags
    }
    pub(crate) fn capture_limit(&self) -> usize {
        self.capture_limit
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::Suite;

    #[test]
    fn failed_setters_preserve_previous_options_and_clone_is_independent() {
        let mut options = Options::default();
        options.limits(12, 9, 4096).unwrap();
        assert_eq!(options.limits(0, 99, 4096), Err(ARGUMENT));
        assert_eq!(options.limits(99, 99, 0), Err(ARGUMENT));
        assert_eq!(
            (
                options.policy().max_memory_bytes,
                options.policy().max_spool_bytes,
                options.policy().read_size
            ),
            (12, 9, 4096)
        );
        options.observe(1 | 4, 1024).unwrap();
        for (flags, limit) in [(16, 0), (4, 0), (0, 9), (1, 9)] {
            assert_eq!(options.observe(flags, limit), Err(ARGUMENT));
        }
        assert_eq!((options.flags(), options.capture_limit()), (5, 1024));
        let mut copy = options.clone();
        copy.observe(0, 0).unwrap();
        assert_eq!((options.flags(), options.capture_limit()), (5, 1024));
    }

    #[test]
    fn backend_validation_and_wide_rejection_precede_worker_resolution() {
        let deep = Context::for_suite(Suite::Deep, b"ffi backend", &[], &[]).unwrap();
        let wide = Context::for_suite(Suite::Wide, b"ffi backend", &[], &[]).unwrap();
        let mut options = Options::default();
        assert!(options.resolve_backend(&wide).unwrap().is_none());
        options.backend(2, 4).unwrap();
        for (kind, workers) in [(0, 1), (1, 1), (2, 65), (3, 65), (4, 0)] {
            assert_eq!(options.backend(kind, workers), Err(ARGUMENT));
        }
        assert_eq!(
            options.resolve_backend(&deep).unwrap().unwrap().name(),
            "thread"
        );
        assert!(matches!(options.resolve_backend(&wide), Err(ARGUMENT)));
        assert!(matches!(
            unsafe { options.custom(None, std::ptr::null_mut()) },
            Err(ARGUMENT)
        ));
        assert_eq!(
            options.resolve_backend(&deep).unwrap().unwrap().name(),
            "thread"
        );
        options.backend(1, 0).unwrap();
        assert!(matches!(options.resolve_backend(&wide), Err(ARGUMENT)));
        #[cfg(target_os = "linux")]
        {
            options.backend(3, 4).unwrap();
            assert!(matches!(options.resolve_backend(&wide), Err(ARGUMENT)));
        }
    }
}
