//! Address-based module lookup, isolated from the safe execution core.

use crate::status::{FfiResult, UNSUPPORTED};
use std::path::PathBuf;

pub(crate) const PROCESS_SUPPORTED: bool = cfg!(target_os = "linux");

#[cfg(target_os = "linux")]
fn loaded_module() -> FfiResult<PathBuf> {
    use crate::status::BACKEND;
    use std::{
        ffi::{CStr, OsStr, c_char, c_int, c_void},
        os::unix::ffi::OsStrExt,
    };

    #[repr(C)]
    struct DlInfo {
        filename: *const c_char,
        base: *mut c_void,
        symbol: *const c_char,
        address: *mut c_void,
    }
    #[link(name = "dl")]
    unsafe extern "C" {
        fn dladdr(address: *const c_void, info: *mut DlInfo) -> c_int;
    }
    static MODULE_ANCHOR: u8 = 0;
    let mut info = DlInfo {
        filename: std::ptr::null(),
        base: std::ptr::null_mut(),
        symbol: std::ptr::null(),
        address: std::ptr::null_mut(),
    };
    // A private data address belongs to this image, avoiding function PLT lookup.
    // dladdr initializes info and its filename is library-owned NUL-terminated data.
    let found = unsafe { dladdr((&raw const MODULE_ANCHOR).cast(), &raw mut info) };
    if found == 0 || info.filename.is_null() {
        return Err(UNSUPPORTED);
    }
    // This module cannot be unloaded during its own synchronous API call.
    let bytes = unsafe { CStr::from_ptr(info.filename) }.to_bytes();
    let module = PathBuf::from(OsStr::from_bytes(bytes));
    if !module.is_absolute() {
        return Err(UNSUPPORTED);
    }
    module.canonicalize().map_err(|_| BACKEND)
}

pub(crate) fn installed_worker() -> FfiResult<PathBuf> {
    #[cfg(target_os = "linux")]
    {
        loaded_module()?
            .parent()
            .map(|directory| directory.join("sigma-worker"))
            .ok_or(UNSUPPORTED)
    }
    #[cfg(not(target_os = "linux"))]
    {
        Err(UNSUPPORTED)
    }
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;
    #[test]
    fn private_address_resolves_this_statically_linked_test_image() {
        let module = loaded_module().unwrap();
        assert_eq!(
            module,
            std::env::current_exe().unwrap().canonicalize().unwrap()
        );
        assert_eq!(
            installed_worker().unwrap(),
            module.parent().unwrap().join("sigma-worker")
        );
    }
}
