use std::panic::{AssertUnwindSafe, catch_unwind};

pub type Status = i32;
pub type FfiResult<T> = Result<T, Status>;

pub const OK: Status = 0;
pub const ARGUMENT: Status = 1;
pub const DECODE: Status = 2;
pub const LIMIT: Status = 3;
pub const IO: Status = 4;
pub const CHANGED: Status = 5;
pub const STATE: Status = 6;
pub const CANCELLED: Status = 7;
pub const BACKEND: Status = 8;
pub const BUFFER: Status = 9;
pub const UNSUPPORTED: Status = 10;
pub const CALLBACK: Status = 11;
pub const INTERNAL: Status = 12;
pub const RANGE: Status = 13;

pub fn core(error: sigma_core::Error) -> Status {
    let status = match &error {
        sigma_core::Error::InvalidInput(_) => ARGUMENT,
        sigma_core::Error::Decode(_) => DECODE,
        sigma_core::Error::LimitExceeded(_) => LIMIT,
        sigma_core::Error::Io(_) => IO,
        sigma_core::Error::SourceChanged(_) => CHANGED,
        sigma_core::Error::SourceClosed(_) => STATE,
        sigma_core::Error::InvalidState(_) => STATE,
        sigma_core::Error::Cancelled => CANCELLED,
        sigma_core::Error::Backend(_) => BACKEND,
        sigma_core::Error::Callback(_) => CALLBACK,
        _ => INTERNAL,
    };
    crate::python_bridge::invocation::record_core(status, &error);
    status
}

pub fn boundary(operation: impl FnOnce() -> FfiResult<()>) -> Status {
    match catch_unwind(AssertUnwindSafe(operation)) {
        Ok(Ok(())) => OK,
        Ok(Err(status)) => status,
        Err(_) => INTERNAL,
    }
}
