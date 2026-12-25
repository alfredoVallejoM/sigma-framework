//! Direct backend calls use typed arrays without the pure-value transport cap.

use sigma_core::{
    backends::{
        DeepBranchBackend, DeepBranchResult, DeepBranchTask, ProcessDeepBranchBackend,
        SerialDeepBranchBackend, ThreadDeepBranchBackend, execute_deep_tasks,
    },
    spec::ids::{AlgorithmId, DomainId},
};

use super::{BytesArg, Response, array, owned};
use crate::{
    backend::{PROCESS_SUPPORTED, installed_worker},
    buffer,
    status::{self, ARGUMENT, BACKEND, FfiResult, LIMIT, Status, UNSUPPORTED},
};

#[repr(C)]
pub(crate) struct TaskArg {
    pub(super) position: u16,
    pub(super) algorithm: u16,
    pub(super) domain: u16,
    pub(super) frame: BytesArg,
}

#[repr(C)]
pub(crate) struct ResultArg {
    position: u16,
    value: BytesArg,
}

struct ExternalResults(Vec<DeepBranchResult>);
impl DeepBranchBackend for ExternalResults {
    fn name(&self) -> &str {
        "custom"
    }
    fn execute(&self, _: &[DeepBranchTask]) -> sigma_core::Result<Vec<DeepBranchResult>> {
        Ok(self.0.clone())
    }
}

/// Descriptor payloads remain live/immutable through this synchronous copy.
pub(super) unsafe fn decode_tasks(descriptors: &[TaskArg]) -> FfiResult<Vec<DeepBranchTask>> {
    let mut tasks = Vec::new();
    tasks
        .try_reserve_exact(descriptors.len())
        .map_err(|_| LIMIT)?;
    for task in descriptors {
        let algorithm = AlgorithmId::try_from(task.algorithm).map_err(|_| ARGUMENT)?;
        let domain = DomainId::try_from(task.domain).map_err(|_| ARGUMENT)?;
        tasks.push(
            DeepBranchTask::new(
                task.position,
                algorithm,
                owned(unsafe { buffer::input(task.frame.data, task.frame.length)? })?,
                domain,
            )
            .map_err(status::core)?,
        );
    }
    Ok(tasks)
}

pub(super) fn project(results: Vec<DeepBranchResult>) -> FfiResult<Response> {
    let mut scalars = vec![results.len() as u64];
    let mut blobs = Vec::new();
    for result in results {
        let counts = result.primitive_counts();
        let inputs = result.oracle_inputs();
        let additions = 3usize
            .checked_add(counts.len().checked_mul(5).ok_or(LIMIT)?)
            .and_then(|value| value.checked_add(inputs.len()))
            .ok_or(LIMIT)?;
        scalars.try_reserve(additions).map_err(|_| LIMIT)?;
        blobs
            .try_reserve(1usize.checked_add(inputs.len()).ok_or(LIMIT)?)
            .map_err(|_| LIMIT)?;
        scalars.extend([
            u64::from(result.position()),
            counts.len() as u64,
            inputs.len() as u64,
        ]);
        for count in counts {
            scalars.extend([
                u64::from(u16::from(count.algorithm)),
                u64::from(u16::from(count.domain)),
                count.calls,
                count.input_bytes,
                count.output_bytes,
            ]);
        }
        scalars.extend(
            inputs
                .iter()
                .map(|value| u64::from(u16::from(value.algorithm))),
        );
        blobs.push(owned(result.value())?);
        for input in inputs {
            blobs.push(owned(&input.data)?);
        }
    }
    let mut response = Response::new(scalars, blobs);
    response.operation = 500;
    Ok(response)
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_backend_execute(
    kind: u32,
    workers: u16,
    canonical: u8,
    tasks: *const TaskArg,
    task_count: usize,
    results: *const ResultArg,
    result_count: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The descriptors and all nonempty payloads stay initialized/immutable
        // in their caller-owned allocations through this synchronous call.
        unsafe {
            buffer::publish(out, || {
                if canonical > 1
                    || (matches!(kind, 0 | 4) && (canonical == 0 || workers != 0))
                    || (!matches!(kind, 0 | 4) && result_count != 0)
                {
                    return Err(ARGUMENT);
                }
                let descriptors = array(tasks, task_count)?;
                let supplied = array(results, result_count)?;
                let tasks = decode_tasks(descriptors)?;
                let backend: Box<dyn DeepBranchBackend> = match kind {
                    0 | 4 => {
                        let mut results = Vec::new();
                        results.try_reserve_exact(result_count).map_err(|_| LIMIT)?;
                        for result in supplied {
                            results.push(
                                DeepBranchResult::new(
                                    result.position,
                                    owned(buffer::input(result.value.data, result.value.length)?)?,
                                )
                                .map_err(|_| BACKEND)?,
                            );
                        }
                        Box::new(ExternalResults(results))
                    }
                    1 if workers == 0 => Box::new(SerialDeepBranchBackend),
                    2 => Box::new(ThreadDeepBranchBackend::new(workers).map_err(status::core)?),
                    3 => {
                        if !PROCESS_SUPPORTED {
                            return Err(UNSUPPORTED);
                        }
                        Box::new(
                            ProcessDeepBranchBackend::new(workers, installed_worker()?)
                                .map_err(status::core)?,
                        )
                    }
                    _ => return Err(ARGUMENT),
                };
                let execute = || {
                    if canonical == 1 {
                        execute_deep_tasks(backend.as_ref(), &tasks).and_then(|values| {
                            tasks
                                .iter()
                                .zip(values)
                                .map(|(task, value)| DeepBranchResult::new(task.position(), value))
                                .collect()
                        })
                    } else {
                        backend.execute(&tasks)
                    }
                };
                let result = if kind == 4 {
                    sigma_core::instrumentation::without_compatibility(execute)
                } else {
                    execute()
                }
                .map_err(status::core)?;
                project(result)
            })
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ptr;

    fn task(position: u16, data: &[u8]) -> TaskArg {
        TaskArg {
            position,
            algorithm: AlgorithmId::Sha512.into(),
            domain: DomainId::HistoryDeepBranchFrame.into(),
            frame: BytesArg {
                data: data.as_ptr(),
                length: data.len(),
            },
        }
    }

    #[test]
    fn replaced_scheduler_results_are_recomputed_with_physical_accounting() {
        use sigma_core::instrumentation::count_primitives;
        let task = task(0, b"native primitive input");
        let value = [17; 64];
        let result = ResultArg {
            position: 0,
            value: BytesArg {
                data: value.as_ptr(),
                length: value.len(),
            },
        };
        let counts = count_primitives();
        // A replaced scheduler cannot supply unchecked values. Verification is
        // physical work, separate from the original Python compatibility view.
        unsafe {
            let mut out = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_backend_execute(4, 0, 1, &task, 1, &result, 1, &mut out),
                status::BACKEND
            );
            assert!(out.is_null());
            assert!(counts.counts().is_empty());
            assert_eq!(
                counts
                    .physical_counts()
                    .iter()
                    .map(|row| row.calls)
                    .sum::<u64>(),
                1
            );
            assert_eq!(
                sigma_py_v1_backend_execute(0, 0, 1, &task, 1, &result, 1, &mut out),
                status::BACKEND
            );
            assert!(out.is_null());
        }
    }

    #[test]
    fn raw_empty_arbitrary_duplicate_positions_and_large_counts_have_no_transport_cap() {
        // Every descriptor and its frame outlive the synchronous borrowed call.
        unsafe {
            for kind in [1, 2] {
                let mut out = ptr::null_mut();
                assert_eq!(
                    sigma_py_v1_backend_execute(
                        kind,
                        0,
                        0,
                        ptr::null(),
                        0,
                        ptr::null(),
                        0,
                        &mut out
                    ),
                    status::OK
                );
                let response = Box::from_raw(out);
                assert_eq!(response.scalars, [0]);
                assert!(response.blobs.is_empty());
            }
            let descriptors = [task(7, b"a"), task(7, b"b"), task(3, b"c")];
            let mut out = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_backend_execute(
                    2,
                    2,
                    0,
                    descriptors.as_ptr(),
                    3,
                    ptr::null(),
                    0,
                    &mut out
                ),
                status::OK
            );
            let response = Box::from_raw(out);
            assert_eq!(response.scalars, [3, 7, 0, 0, 7, 0, 0, 3, 0, 0]);
            let descriptors: Vec<_> = (0..21846).map(|_| task(9, b"x")).collect();
            assert_eq!(
                sigma_py_v1_backend_execute(
                    1,
                    0,
                    0,
                    descriptors.as_ptr(),
                    descriptors.len(),
                    ptr::null(),
                    0,
                    &mut out
                ),
                status::OK
            );
            assert_eq!(Box::from_raw(out).scalars[0], 21846);
        }
    }

    #[test]
    fn canonical_validation_uses_core_and_external_results_never_gain_trust() {
        let descriptors = [task(0, b"a"), task(1, b"b")];
        let mut out = ptr::null_mut();
        // Successful responses transfer unique ownership; errors clear out.
        unsafe {
            assert_eq!(
                sigma_py_v1_backend_execute(
                    1,
                    0,
                    1,
                    descriptors.as_ptr(),
                    2,
                    ptr::null(),
                    0,
                    &mut out
                ),
                status::OK
            );
            let expected = Box::from_raw(out);
            let results = [
                ResultArg {
                    position: 1,
                    value: BytesArg {
                        data: expected.blobs[1].as_ptr(),
                        length: 64,
                    },
                },
                ResultArg {
                    position: 0,
                    value: BytesArg {
                        data: expected.blobs[0].as_ptr(),
                        length: 64,
                    },
                },
            ];
            assert_eq!(
                sigma_py_v1_backend_execute(
                    0,
                    0,
                    1,
                    descriptors.as_ptr(),
                    2,
                    results.as_ptr(),
                    2,
                    &mut out
                ),
                status::OK
            );
            assert_eq!(Box::from_raw(out).blobs, expected.blobs);
            let wrong = [
                ResultArg {
                    position: 0,
                    value: BytesArg {
                        data: [0; 64].as_ptr(),
                        length: 64,
                    },
                },
                ResultArg {
                    position: 1,
                    value: BytesArg {
                        data: expected.blobs[1].as_ptr(),
                        length: 64,
                    },
                },
            ];
            assert_eq!(
                sigma_py_v1_backend_execute(
                    0,
                    0,
                    1,
                    descriptors.as_ptr(),
                    2,
                    wrong.as_ptr(),
                    2,
                    &mut out
                ),
                BACKEND
            );
            assert!(out.is_null());
            let arbitrary = [task(7, b"a")];
            assert_eq!(
                sigma_py_v1_backend_execute(
                    1,
                    0,
                    1,
                    arbitrary.as_ptr(),
                    1,
                    ptr::null(),
                    0,
                    &mut out
                ),
                ARGUMENT
            );
            assert!(out.is_null());
        }
    }
}
