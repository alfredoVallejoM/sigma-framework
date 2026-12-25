//! Options, source ownership and callback task exports; no cryptographic logic.

use crate::{
    backend::{RunFn, Tasks},
    buffer,
    handles::OptionsHandle,
    options::Options,
    sources::{ReadFn, ResetFn, Source},
    status::{self, FfiResult, Status},
};
use std::ffi::c_void;

/// # Safety
/// Nonnull options point to a live shared handle through this call.
pub(crate) unsafe fn options_snapshot(pointer: *const OptionsHandle) -> FfiResult<Options> {
    if pointer.is_null() {
        return Ok(Options::default());
    }
    // The short clone lock is released before resolving backends or calling users.
    unsafe { buffer::handle(pointer)? }.snapshot()
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_options_new(out: *mut *mut OptionsHandle) -> Status {
    status::boundary(|| {
        // The output slot is exclusive; ownership is transferred only after success.
        unsafe { buffer::publish(out, || Ok(OptionsHandle::new(Options::default()))) }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_options_limits(
    o: *mut OptionsHandle,
    ram: u64,
    spool: u64,
    read_size: usize,
) -> Status {
    status::boundary(|| {
        // Only the guarded interior is mutably borrowed; reentry is rejected.
        unsafe { buffer::handle(o)? }.change(|value| value.limits(ram, spool, read_size))
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_options_backend(
    o: *mut OptionsHandle,
    kind: u32,
    workers: u32,
) -> Status {
    status::boundary(|| {
        // The live handle owns its configuration; failed validation preserves it.
        unsafe { buffer::handle(o)? }.change(|value| value.backend(kind, workers))
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_options_custom(
    o: *mut OptionsHandle,
    run: Option<RunFn>,
    user: *mut c_void,
) -> Status {
    status::boundary(|| {
        // The caller retains run/user through every derived hasher and prevents C unwinding.
        unsafe { buffer::handle(o)? }.change(|value| unsafe { value.custom(run, user) })
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_options_observe(
    o: *mut OptionsHandle,
    flags: u32,
    capture_limit: u64,
) -> Status {
    status::boundary(|| {
        // The exclusive configuration change is committed only after validation.
        unsafe { buffer::handle(o)? }.change(|value| value.observe(flags, capture_limit))
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_options_free(o: *mut OptionsHandle) {
    // Null is accepted; no concurrent call or derived borrow may be active.
    unsafe { buffer::free(o) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_source_bytes(
    data: *const u8,
    n: usize,
    out: *mut *mut Source,
) -> Status {
    status::boundary(|| {
        // The constructor copies the stable caller buffer before returning ownership.
        unsafe { buffer::publish(out, || Source::bytes(buffer::input(data, n)?)) }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_source_file(
    encoding: u32,
    path: *const u8,
    n: usize,
    flags: u32,
    out: *mut *mut Source,
) -> Status {
    status::boundary(|| {
        // Native path bytes are copied; opening is deferred until evaluation.
        unsafe {
            buffer::publish(out, || {
                Source::file(encoding, buffer::input(path, n)?, flags)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_source_reader(
    read: Option<ReadFn>,
    user: *mut c_void,
    out: *mut *mut Source,
) -> Status {
    status::boundary(|| {
        // read/user remain caller-owned through source_free and never unwind through C.
        unsafe { buffer::publish(out, || Source::reader(read, user)) }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_source_replay(
    length: u64,
    read: Option<ReadFn>,
    reset: Option<ResetFn>,
    user: *mut c_void,
    out: *mut *mut Source,
) -> Status {
    status::boundary(|| {
        // Callbacks are borrowed synchronously; the library never closes user resources.
        unsafe { buffer::publish(out, || Source::replay(length, read, reset, user)) }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_source_free(src: *mut Source) {
    // The caller returns sole ownership once all source operations have finished.
    unsafe { buffer::free(src) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_tasks_len(tasks: *const Tasks, n: *mut usize) -> Status {
    status::boundary(|| {
        // The mandatory scalar and borrowed callback handle live throughout this call.
        let n = unsafe { buffer::zero(n)? };
        *n = unsafe { buffer::handle(tasks)? }.len()?;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_task_get(
    tasks: *const Tasks,
    index: usize,
    position: *mut u16,
    alg: *mut u16,
    domain: *mut u16,
    dst: *mut u8,
    cap: usize,
    needed: *mut usize,
) -> Status {
    status::boundary(|| {
        // All scalar outputs and destination are disjoint exclusive allocations.
        let (position, alg, domain, needed_value) = unsafe {
            (
                buffer::zero(position),
                buffer::zero(alg),
                buffer::zero(domain),
                buffer::zero(needed),
            )
        };
        let (position, alg, domain, _) = (position?, alg?, domain?, needed_value?);
        // Tasks are borrowed only in their callback thread; get checks that affinity.
        let task = unsafe { buffer::handle(tasks)? }.get(index)?;
        // Copy queries and short buffers never modify dst or invoke hashing.
        let copied = unsafe { buffer::copy(task.frame(), dst, cap, needed) };
        if matches!(copied, Ok(()) | Err(status::BUFFER)) {
            *position = task.position();
            *alg = task.algorithm().into();
            *domain = task.domain().into();
        }
        copied
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_task_submit(
    tasks: *mut Tasks,
    position: u16,
    result: *const u8,
    n: usize,
) -> Status {
    status::boundary(|| {
        // A shared handle avoids aliasing mutable references during the foreign callback.
        let tasks = unsafe { buffer::handle(tasks)? };
        tasks.len()?;
        let result = match unsafe { buffer::input(result, n) } {
            Ok(result) => result,
            Err(error) => {
                tasks.invalidate();
                return Err(error);
            }
        };
        tasks.submit(position, result)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        Error,
        backends::{DeepBranchBackend, DeepBranchTask},
        spec::ids::{AlgorithmId, DomainId},
    };

    type Report = Vec<(Status, u16, u16, u16, usize)>;

    unsafe extern "C" fn invalid_copy(user: *mut c_void, tasks: *mut Tasks) -> Status {
        // The test lends this report exclusively until the synchronous callback returns.
        let report = unsafe { &mut *user.cast::<Report>() };
        for capacity in [1, usize::MAX] {
            let (mut position, mut alg, mut domain, mut needed) = (99, 99, 99, 99);
            // All scalar allocations are valid and disjoint; the null destination must be rejected.
            let result = unsafe {
                sigma_v1_task_get(
                    tasks,
                    0,
                    &mut position,
                    &mut alg,
                    &mut domain,
                    std::ptr::null_mut(),
                    capacity,
                    &mut needed,
                )
            };
            report.push((result, position, alg, domain, needed));
        }
        status::CALLBACK
    }

    #[test]
    fn task_copy_argument_and_range_failures_publish_no_metadata() {
        let mut report = Report::new();
        // Callback and borrowed report outlive execute; no foreign unwinding occurs.
        let backend = unsafe {
            crate::backend::CallbackBackend::new(
                invalid_copy,
                std::ptr::from_mut(&mut report).cast(),
            )
        };
        let task = DeepBranchTask::new(
            0,
            AlgorithmId::Sha512,
            vec![1],
            DomainId::HistoryDeepBranchFrame,
        )
        .unwrap();
        assert!(matches!(backend.execute(&[task]), Err(Error::Callback(_))));
        assert_eq!(
            report,
            [(status::ARGUMENT, 0, 0, 0, 0), (status::RANGE, 0, 0, 0, 0)]
        );
    }
}
