//! Persistent Python scheduling sessions reuse the native lazy pool.

use sigma_core::backends::ParallelBackendSession;

use super::{
    Response, array,
    backend_direct::{TaskArg, decode_tasks, project},
};
use crate::{
    backend::{PROCESS_SUPPORTED, RunFn, installed_worker},
    buffer,
    handles::{Mutable, OptionsHandle},
    status::{self, ARGUMENT, FfiResult, Status, UNSUPPORTED},
};

pub(crate) struct BackendSessionHandle(Mutable<ParallelBackendSession>);

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_options_builtin_scheduler(
    options: *const OptionsHandle,
    run: Option<RunFn>,
    user: *mut std::ffi::c_void,
) -> Status {
    status::boundary(|| {
        // The private adapter owns callback/user storage through options clones.
        // Options snapshots remain independent; failed setters preserve state.
        unsafe { buffer::handle(options)?.change(|options| options.builtin_scheduler(run, user)) }
    })
}

fn session(kind: u32, workers: u16) -> FfiResult<ParallelBackendSession> {
    match kind {
        2 => ParallelBackendSession::threads(workers).map_err(status::core),
        3 => {
            if !PROCESS_SUPPORTED {
                return Err(UNSUPPORTED);
            }
            ParallelBackendSession::processes(workers, installed_worker()?).map_err(status::core)
        }
        _ => Err(ARGUMENT),
    }
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_backend_session_new(
    kind: u32,
    workers: u16,
    out: *mut *mut BackendSessionHandle,
) -> Status {
    status::boundary(|| {
        // A non-null output slot is caller-owned for this synchronous call.
        unsafe {
            buffer::publish(out, || {
                Ok(BackendSessionHandle(Mutable::new(session(kind, workers)?)))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_backend_session_execute(
    session: *const BackendSessionHandle,
    canonical: u8,
    tasks: *const TaskArg,
    task_count: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The exclusive session lease and every task payload outlive this call.
        unsafe {
            buffer::publish(out, || {
                if canonical > 1 {
                    return Err(ARGUMENT);
                }
                let session = buffer::handle(session)?;
                let tasks = decode_tasks(array(tasks, task_count)?)?;
                session.0.change(|session| {
                    project(
                        if canonical == 1 {
                            session.execute_canonical(&tasks)
                        } else {
                            session.execute_raw(&tasks)
                        }
                        .map_err(status::core)?,
                    )
                })
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_backend_session_close(
    session: *const BackendSessionHandle,
) -> Status {
    status::boundary(|| {
        // Close borrows the live session exclusively and keeps its allocation.
        unsafe {
            buffer::handle(session)?
                .0
                .change(|session| session.close().map_err(status::core))
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_backend_session_free(
    session: *mut BackendSessionHandle,
) {
    // Drop joins/terminates the owned pool even if explicit close was skipped.
    unsafe { buffer::free(session) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::spec::ids::{AlgorithmId, DomainId};
    use std::ptr;

    unsafe extern "C" fn builtin_hashes(
        _: *mut std::ffi::c_void,
        tasks: *mut crate::backend::Tasks,
    ) -> Status {
        // The core lends one same-thread task batch for this synchronous callback.
        let tasks = unsafe { &*tasks };
        for index in 0..tasks.len().unwrap() {
            let task = tasks.get(index).unwrap();
            let value = sigma_core::crypto::primitives::hash_bytes(
                task.algorithm(),
                task.domain(),
                task.frame(),
            )
            .unwrap();
            if let Err(status) = tasks.submit(task.position(), &value) {
                return status;
            }
        }
        status::OK
    }

    #[test]
    fn scheduler_recomputation_keeps_compatibility_and_physical_counts_separate() {
        use sigma_core::{
            Context, Suite,
            backends::{DeepBranchTask, execute_deep_tasks},
            instrumentation::count_primitives,
        };
        let options = OptionsHandle::new(crate::options::Options::default());
        let context = Context::for_suite(Suite::Deep, &[], &[], &[]).unwrap();
        let tasks = [DeepBranchTask::new(
            0,
            AlgorithmId::Sha512,
            b"one".to_vec(),
            DomainId::HistoryDeepBranchFrame,
        )
        .unwrap()];
        // The callback has no user storage; options and its clone outlive execute.
        unsafe {
            assert_eq!(
                sigma_py_v1_options_builtin_scheduler(&options, None, ptr::null_mut()),
                status::ARGUMENT
            );
            assert!(
                options
                    .snapshot()
                    .unwrap()
                    .resolve_backend(&context)
                    .unwrap()
                    .is_none()
            );
            assert_eq!(
                sigma_py_v1_options_builtin_scheduler(
                    &options,
                    Some(builtin_hashes),
                    ptr::null_mut()
                ),
                status::OK
            );
            let snapshot = options.snapshot().unwrap();
            let backend = snapshot.resolve_backend(&context).unwrap().unwrap();
            let counts = count_primitives();
            let values = execute_deep_tasks(backend.as_ref(), &tasks).unwrap();
            assert_eq!(values.len(), 1);
            assert_eq!(
                counts.counts().iter().map(|value| value.calls).sum::<u64>(),
                1
            );
            assert_eq!(
                counts
                    .physical_counts()
                    .iter()
                    .map(|value| value.calls)
                    .sum::<u64>(),
                2
            );
            drop(counts);
            options
                .change(|options| options.custom(Some(builtin_hashes), ptr::null_mut()))
                .unwrap();
            let backend = options
                .snapshot()
                .unwrap()
                .resolve_backend(&context)
                .unwrap()
                .unwrap();
            let counts = count_primitives();
            assert_eq!(
                execute_deep_tasks(backend.as_ref(), &tasks).unwrap(),
                values
            );
            assert_eq!(
                counts.counts().iter().map(|value| value.calls).sum::<u64>(),
                2
            );
            assert_eq!(
                counts
                    .physical_counts()
                    .iter()
                    .map(|value| value.calls)
                    .sum::<u64>(),
                2
            );
        }
    }

    #[test]
    fn owned_thread_session_reuses_pool_and_close_prevents_resurrection() {
        let frame = b"persistent session";
        let tasks = [TaskArg {
            position: 9,
            algorithm: AlgorithmId::Sha512.into(),
            domain: DomainId::HistoryDeepBranchFrame.into(),
            frame: super::super::BytesArg {
                data: frame.as_ptr(),
                length: frame.len(),
            },
        }];
        // All descriptors, outputs and opaque allocations are live until freed.
        unsafe {
            let mut session = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_backend_session_new(2, 2, &mut session),
                status::OK
            );
            let mut expected = Vec::new();
            for _ in 0..2 {
                let mut out = ptr::null_mut();
                assert_eq!(
                    sigma_py_v1_backend_session_execute(session, 0, tasks.as_ptr(), 1, &mut out),
                    status::OK
                );
                let response = Box::from_raw(out);
                assert_eq!(response.scalars, [1, 9, 0, 0]);
                if expected.is_empty() {
                    expected = response.blobs.clone();
                } else {
                    assert_eq!(response.blobs, expected);
                }
            }
            assert_eq!(sigma_py_v1_backend_session_close(session), status::OK);
            assert_eq!(sigma_py_v1_backend_session_close(session), status::OK);
            let mut out = ptr::dangling_mut();
            assert_eq!(
                sigma_py_v1_backend_session_execute(session, 0, tasks.as_ptr(), 1, &mut out),
                status::STATE
            );
            assert!(out.is_null());
            sigma_py_v1_backend_session_free(session);
            sigma_py_v1_backend_session_free(ptr::null_mut());
        }
    }
}
