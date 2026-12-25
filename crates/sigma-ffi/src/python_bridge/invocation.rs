//! Invocation-local observation and owned diagnostics; no persistent TLS owner.

use std::{cell::RefCell, ffi::c_void, rc::Rc};

use sigma_core::{
    Error,
    instrumentation::{CaptureScope, CounterScope, PrimitiveCount, with_observers},
};

use super::{Response, size};
use crate::{
    buffer,
    status::{self, ARGUMENT, Status},
};

pub(super) struct Observer {
    counters: Option<CounterScope>,
    capture: Option<CaptureScope>,
}

struct Failure {
    status: Status,
    errno: Option<i32>,
    message: String,
}

struct ErrorFrame {
    key: Rc<()>,
    failure: Rc<RefCell<Option<Failure>>>,
}

thread_local! {
    static ERRORS: RefCell<Vec<ErrorFrame>> = const { RefCell::new(Vec::new()) };
}

struct ErrorCollector {
    key: Rc<()>,
    failure: Rc<RefCell<Option<Failure>>>,
}

impl ErrorCollector {
    fn new() -> Self {
        let value = Self {
            key: Rc::new(()),
            failure: Rc::new(RefCell::new(None)),
        };
        ERRORS.with(|errors| {
            errors.borrow_mut().push(ErrorFrame {
                key: value.key.clone(),
                failure: value.failure.clone(),
            })
        });
        value
    }

    fn take(&self, status: Status) -> Option<Failure> {
        self.failure
            .borrow_mut()
            .take()
            .filter(|failure| failure.status == status)
    }
}

impl Drop for ErrorCollector {
    fn drop(&mut self) {
        ERRORS.with(|errors| {
            errors
                .borrow_mut()
                .retain(|frame| !Rc::ptr_eq(&frame.key, &self.key))
        });
    }
}

fn errno(error: &Error) -> Option<i32> {
    match error {
        Error::Io(error) => error.raw_os_error(),
        Error::Backend(error) => errno(error),
        _ => None,
    }
}

/// Called only at an FFI error conversion, never logs or stores a global error.
pub(crate) fn record_core(status: Status, error: &Error) {
    ERRORS.with(|errors| {
        let target = errors.borrow().last().map(|frame| frame.failure.clone());
        if let Some(target) = target {
            *target.borrow_mut() = Some(Failure {
                status,
                errno: errno(error),
                message: error.to_string(),
            });
        }
    });
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_observer_new(
    flags: u32,
    limit: u64,
    out: *mut *mut Observer,
) -> Status {
    status::boundary(|| {
        // The output slot is disjoint and exclusively borrowed until publication.
        unsafe {
            buffer::publish(out, || {
                if flags == 0 || flags & !6 != 0 || (flags & 4 == 0 && limit != 0) {
                    return Err(ARGUMENT);
                }
                let limit = size(limit)?;
                Ok(Observer {
                    counters: (flags & 2 != 0).then(CounterScope::detached),
                    capture: (flags & 4 != 0).then(|| CaptureScope::detached(limit)),
                })
            })
        }
    })
}

fn count_row(count: PrimitiveCount, scalars: &mut Vec<u64>) {
    scalars.extend([
        u64::from(u16::from(count.algorithm)),
        u64::from(u16::from(count.domain)),
        count.calls,
        count.input_bytes,
        count.output_bytes,
    ]);
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_observer_query(
    observer: *const Observer,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // Query snapshots own their bytes and never invoke engine or callbacks.
        unsafe {
            buffer::publish(out, || {
                let observer = buffer::handle(observer)?;
                let counts = observer
                    .counters
                    .as_ref()
                    .map(CounterScope::counts)
                    .unwrap_or_default();
                let physical = observer
                    .counters
                    .as_ref()
                    .map(CounterScope::physical_counts)
                    .unwrap_or_default();
                let records = observer
                    .capture
                    .as_ref()
                    .map(CaptureScope::records)
                    .unwrap_or_default();
                let mut scalars = vec![
                    counts.len() as u64,
                    physical.len() as u64,
                    records.len() as u64,
                    observer
                        .capture
                        .as_ref()
                        .map_or(0, |scope| scope.retained_bytes() as u64),
                ];
                for count in counts.into_iter().chain(physical) {
                    count_row(count, &mut scalars);
                }
                let mut blobs = Vec::new();
                for record in records {
                    scalars.push(u64::from(u16::from(record.algorithm)));
                    blobs.push(record.data);
                }
                Ok(Response::new(scalars, blobs))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_observer_free(observer: *mut Observer) {
    // The caller returns sole ownership after all native/Python leases finish.
    unsafe { buffer::free(observer) }
}

pub(super) type InvokeFn = unsafe extern "C" fn(*mut c_void) -> Status;

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_invoke(
    counter: *const Observer,
    capture: *const Observer,
    callback: Option<InvokeFn>,
    user: *mut c_void,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // Handles have shared synchronous access; no state borrow spans callback.
        unsafe {
            buffer::publish(out, || {
                let callback = callback.ok_or(ARGUMENT)?;
                let counter = if counter.is_null() {
                    None
                } else {
                    Some(buffer::handle(counter)?.counters.as_ref().ok_or(ARGUMENT)?)
                };
                let capture = if capture.is_null() {
                    None
                } else {
                    Some(buffer::handle(capture)?.capture.as_ref().ok_or(ARGUMENT)?)
                };
                let errors = ErrorCollector::new();
                let returned = with_observers(counter, capture, || callback(user));
                let (returned, failure) = if returned < 0 {
                    (
                        status::CALLBACK,
                        Some(Failure {
                            status: status::CALLBACK,
                            errno: None,
                            message: "invocation callback returned a negative status".to_owned(),
                        }),
                    )
                } else if returned == status::OK {
                    (returned, None)
                } else {
                    (returned, errors.take(returned))
                };
                let (has_errno, errno, message) = match failure {
                    Some(Failure { errno, message, .. }) => (
                        u64::from(errno.is_some()),
                        u64::from(errno.unwrap_or_default() as u32),
                        message.into_bytes(),
                    ),
                    None => (0, 0, Vec::new()),
                };
                Ok(Response::new(
                    vec![returned as u64, has_errno, errno],
                    vec![message],
                ))
            })
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        crypto::{HashAccumulator, hash_bytes},
        instrumentation::{capture_active, counters_active},
        spec::ids::{AlgorithmId, DomainId},
    };
    use std::{io, ptr};

    unsafe extern "C" fn missing_file(_: *mut c_void) -> Status {
        let absent = std::env::temp_dir().join(format!(
            "sigma-invocation-missing-file-{}",
            std::process::id()
        ));
        match std::fs::File::open(absent) {
            Err(error) => status::core(Error::Io(error)),
            Ok(_) => status::INTERNAL,
        }
    }

    #[test]
    fn invoke_preserves_owned_errno_and_does_not_republish_after_success() {
        unsafe extern "C" fn success(_: *mut c_void) -> Status {
            status::OK
        }
        let mut response = ptr::null_mut();
        // Outputs are live allocations and every returned response is freed once.
        unsafe {
            assert_eq!(
                sigma_py_v1_invoke(
                    ptr::null(),
                    ptr::null(),
                    Some(missing_file),
                    ptr::null_mut(),
                    &mut response
                ),
                status::OK
            );
            assert_eq!((*response).scalars, [status::IO as u64, 1, 2]);
            assert_eq!(
                String::from_utf8_lossy(&(&*response).blobs[0]),
                Error::Io(io::Error::from_raw_os_error(2)).to_string()
            );
            buffer::free(response);
            assert_eq!(
                sigma_py_v1_invoke(
                    ptr::null(),
                    ptr::null(),
                    Some(success),
                    ptr::null_mut(),
                    &mut response
                ),
                status::OK
            );
            assert_eq!((*response).scalars, [0, 0, 0]);
            assert_eq!((*response).blobs, [Vec::<u8>::new()]);
            buffer::free(response);
        }
        assert!(ERRORS.with(|errors| errors.borrow().is_empty()));
    }

    #[test]
    fn nested_collectors_restore_parent_and_scope_unwind_removes_collector() {
        let outer = ErrorCollector::new();
        status::core(Error::InvalidState("outer diagnostic"));
        {
            let inner = ErrorCollector::new();
            status::core(Error::Io(io::Error::from_raw_os_error(2)));
            assert_eq!(inner.take(status::IO).unwrap().errno, Some(2));
        }
        assert!(
            outer
                .take(status::STATE)
                .unwrap()
                .message
                .contains("outer diagnostic")
        );
        drop(outer);
        assert!(
            std::panic::catch_unwind(|| {
                let _inner = ErrorCollector::new();
                panic!("injected unwind");
            })
            .is_err()
        );
        assert!(ERRORS.with(|errors| errors.borrow().is_empty()));
    }

    #[test]
    fn detached_observer_retains_capture_between_accumulator_calls_and_allows_query() {
        let mut observer = ptr::null_mut();
        let mut response = ptr::null_mut();
        // The observer is exclusively owned until all accumulator use is complete.
        unsafe {
            assert_eq!(sigma_py_v1_observer_new(6, 32, &mut observer), status::OK);
            assert!(!counters_active());
            assert!(!capture_active());
            let owner = &*observer;
            let mut accumulator =
                with_observers(owner.counters.as_ref(), owner.capture.as_ref(), || {
                    assert_eq!(
                        sigma_py_v1_observer_query(observer, &mut response),
                        status::OK
                    );
                    buffer::free(response);
                    HashAccumulator::new(AlgorithmId::Sha512, DomainId::InitFrame).unwrap()
                });
            assert!(!counters_active());
            with_observers(owner.counters.as_ref(), owner.capture.as_ref(), || {
                accumulator.update(b"abc").unwrap()
            });
            let digest = with_observers(owner.counters.as_ref(), owner.capture.as_ref(), || {
                accumulator.digest().unwrap()
            });
            assert_eq!(
                digest,
                hash_bytes(AlgorithmId::Sha512, DomainId::InitFrame, b"abc").unwrap()
            );
            assert_eq!(
                sigma_py_v1_observer_query(observer, &mut response),
                status::OK
            );
            assert_eq!(&(&*response).scalars[..4], &[1, 1, 1, 13]);
            assert_eq!((&*response).blobs[0], b"SIGMA3DS\x03\x08abc");
            buffer::free(response);
            sigma_py_v1_observer_free(observer);
        }
    }

    #[test]
    fn argument_failure_clears_outputs_and_bad_callback_status_is_owned() {
        unsafe extern "C" fn negative(_: *mut c_void) -> Status {
            -1
        }
        let mut observer = ptr::dangling_mut();
        let mut response = ptr::dangling_mut();
        // Output slots are initialized before validation, never dereference sentinels.
        unsafe {
            assert_eq!(
                sigma_py_v1_observer_new(0, 0, &mut observer),
                status::ARGUMENT
            );
            assert!(observer.is_null());
            assert_eq!(
                sigma_py_v1_invoke(
                    ptr::null(),
                    ptr::null(),
                    None,
                    ptr::null_mut(),
                    &mut response
                ),
                status::ARGUMENT
            );
            assert!(response.is_null());
            assert_eq!(
                sigma_py_v1_invoke(
                    ptr::null(),
                    ptr::null(),
                    Some(negative),
                    ptr::null_mut(),
                    &mut response
                ),
                status::OK
            );
            assert_eq!((*response).scalars, [status::CALLBACK as u64, 0, 0]);
            buffer::free(response);
        }
    }
}
