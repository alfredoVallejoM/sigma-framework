//! Domain-free provider snapshots used only by the original Python raw factory.

use super::Response;
use crate::{
    buffer,
    handles::Mutable,
    status::{self, ARGUMENT, Status},
};
use sigma_core::{crypto::primitives::RawHashAdapter, spec::ids::AlgorithmId};

pub(super) struct RawHashHandle(Mutable<RawHashAdapter>);

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_raw_new(
    algorithm: u16,
    out: *mut *mut RawHashHandle,
) -> Status {
    status::boundary(|| {
        // The exclusive output slot is initialized before algorithm validation.
        unsafe {
            buffer::publish(out, || {
                let algorithm = AlgorithmId::try_from(algorithm).map_err(|_| ARGUMENT)?;
                Ok(RawHashHandle(Mutable::new(RawHashAdapter::new(algorithm))))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_raw_update(
    handle: *mut RawHashHandle,
    data: *const u8,
    length: usize,
) -> Status {
    status::boundary(|| {
        // The owner lease excludes mutation/free while the input is borrowed.
        unsafe {
            let data = buffer::input(data, length)?;
            buffer::handle(handle)?.0.change(|value| {
                value.update(data);
                Ok(())
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_raw_digest(
    handle: *const RawHashHandle,
    length: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // Response owns the output; no input/state reference escapes this call.
        unsafe {
            buffer::publish(out, || {
                buffer::handle(handle)?
                    .0
                    .read(|value| Ok(Response::blob(value.digest(length).map_err(status::core)?)))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_raw_copy(
    handle: *const RawHashHandle,
    out: *mut *mut RawHashHandle,
) -> Status {
    status::boundary(|| {
        // A cloned provider state is independent of the still-owned source.
        unsafe {
            buffer::publish(out, || {
                buffer::handle(handle)?
                    .0
                    .read(|value| Ok(RawHashHandle(Mutable::new(value.clone()))))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_raw_free(handle: *mut RawHashHandle) {
    // The caller returns sole ownership after all provider calls have completed.
    unsafe { buffer::free(handle) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::status::OK;
    use std::ptr;

    #[test]
    fn raw_provider_ffi_owns_copies_and_never_consumes_the_original() {
        unsafe {
            let mut original = ptr::null_mut();
            assert_eq!(sigma_py_v1_raw_new(4, &mut original), OK);
            assert_eq!(sigma_py_v1_raw_update(original, b"ab".as_ptr(), 2), OK);
            let mut copied = ptr::null_mut();
            assert_eq!(sigma_py_v1_raw_copy(original, &mut copied), OK);
            assert_ne!(original, copied);
            let mut result = ptr::null_mut();
            assert_eq!(sigma_py_v1_raw_digest(original, 100, &mut result), OK);
            let expected = (&(*result).blobs)[0].clone();
            buffer::free(result);
            assert_eq!(sigma_py_v1_raw_update(copied, b"c".as_ptr(), 1), OK);
            assert_eq!(sigma_py_v1_raw_digest(original, 100, &mut result), OK);
            assert_eq!((&(*result).blobs)[0], expected);
            buffer::free(result);
            sigma_py_v1_raw_free(original);
            assert_eq!(sigma_py_v1_raw_digest(copied, 100, &mut result), OK);
            assert_ne!((&(*result).blobs)[0], expected);
            buffer::free(result);
            sigma_py_v1_raw_free(copied);
        }
    }

    #[test]
    fn invalid_raw_inputs_clear_outputs_and_leave_valid_providers_usable() {
        unsafe {
            let mut handle = ptr::dangling_mut();
            assert_eq!(sigma_py_v1_raw_new(0xffff, &mut handle), ARGUMENT);
            assert!(handle.is_null());
            assert_eq!(sigma_py_v1_raw_new(1, &mut handle), OK);
            let mut result = ptr::dangling_mut();
            assert_eq!(sigma_py_v1_raw_digest(handle, 63, &mut result), ARGUMENT);
            assert!(result.is_null());
            assert_eq!(sigma_py_v1_raw_update(handle, ptr::null(), 1), ARGUMENT);
            assert_eq!(sigma_py_v1_raw_update(handle, ptr::null(), 0), OK);
            assert_eq!(sigma_py_v1_raw_digest(handle, 64, &mut result), OK);
            assert_eq!((&(*result).blobs)[0].len(), 64);
            buffer::free(result);
            sigma_py_v1_raw_free(handle);
            sigma_py_v1_raw_free(ptr::null_mut());
            let mut copy = ptr::dangling_mut();
            assert_eq!(sigma_py_v1_raw_copy(ptr::null(), &mut copy), ARGUMENT);
            assert!(copy.is_null());
        }
    }
}
