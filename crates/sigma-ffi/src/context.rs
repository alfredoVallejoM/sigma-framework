use crate::{
    buffer,
    status::{self, FfiResult, Status},
};
use sigma_core::{Context, Suite, rounds::control::CancellationToken};

pub struct ContextHandle(pub Context);
pub struct CancelHandle(pub CancellationToken);

pub unsafe fn context<'a>(pointer: *const ContextHandle) -> FfiResult<&'a Context> {
    // The containing handle follows the shared live-handle contract.
    Ok(&unsafe { buffer::handle(pointer)? }.0)
}

pub unsafe fn cancellation<'a>(
    pointer: *const CancelHandle,
) -> FfiResult<Option<&'a CancellationToken>> {
    if pointer.is_null() {
        return Ok(None);
    }
    // A nonnull cancellation handle remains live through this operation.
    Ok(Some(&unsafe { buffer::handle(pointer)? }.0))
}

#[unsafe(no_mangle)]
pub extern "C" fn sigma_v1_abi() -> u32 {
    1 << 16
}

#[unsafe(no_mangle)]
pub extern "C" fn sigma_v1_capabilities() -> u64 {
    1 | (if crate::backend::PROCESS_SUPPORTED {
        2
    } else {
        0
    }) | 4
        | 8
        | 16
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_version(dst: *mut u8, cap: usize, needed: *mut usize) -> Status {
    status::boundary(|| {
        // All byte buffers and scalar outputs follow the exported copy contract.
        unsafe {
            buffer::copy(
                sigma_core::version::PACKAGE_VERSION.as_bytes(),
                dst,
                cap,
                needed,
            )
        }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_context_new(
    suite: u16,
    salt: *const u8,
    ns: usize,
    challenge: *const u8,
    nc: usize,
    app: *const u8,
    na: usize,
    out: *mut *mut ContextHandle,
) -> Status {
    status::boundary(|| {
        // Mandatory out is live, exclusive, and disjoint from every input buffer.
        let out = unsafe { buffer::output(out)? };
        *out = std::ptr::null_mut();
        let suite = Suite::try_from(suite).map_err(|_| status::ARGUMENT)?;
        // Nonempty ranges are caller-owned stable allocations for this call.
        let value = Context::for_suite(
            suite,
            unsafe { buffer::input(salt, ns)? },
            unsafe { buffer::input(challenge, nc)? },
            unsafe { buffer::input(app, na)? },
        )
        .map_err(status::core)?;
        *out = Box::into_raw(Box::new(ContextHandle(value)));
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_context_parse(
    wire: *const u8,
    n: usize,
    out: *mut *mut ContextHandle,
) -> Status {
    status::boundary(|| {
        // The output allocation is exclusive and disjoint from the borrowed wire.
        let out = unsafe { buffer::output(out)? };
        *out = std::ptr::null_mut();
        // The wire remains stable until parsing finishes.
        let value =
            Context::from_bytes(unsafe { buffer::input(wire, n)? }).map_err(status::core)?;
        *out = Box::into_raw(Box::new(ContextHandle(value)));
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_context_copy(
    ctx: *const ContextHandle,
    dst: *mut u8,
    cap: usize,
    needed: *mut usize,
) -> Status {
    status::boundary(|| {
        // Initialize the mandatory scalar even if handle validation fails.
        *unsafe { buffer::output(needed)? } = 0;
        // The shared live context and exclusive output buffers do not overlap.
        let value = unsafe { context(ctx)? }.to_bytes().map_err(status::core)?;
        unsafe { buffer::copy(&value, dst, cap, needed) }
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_context_free(ctx: *mut ContextHandle) {
    // Null is accepted; a nonnull handle transfers its sole ownership back.
    unsafe { buffer::free(ctx) }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_cancel_new(out: *mut *mut CancelHandle) -> Status {
    status::boundary(|| {
        // The mandatory handle output is exclusively writable.
        let out = unsafe { buffer::output(out)? };
        *out = std::ptr::null_mut();
        *out = Box::into_raw(Box::new(CancelHandle(CancellationToken::new())));
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_cancel_request(token: *mut CancelHandle) {
    let _ = status::boundary(|| {
        // Cancellation only shares the atomic token; no mutable handle reference is made.
        unsafe { buffer::handle(token)? }.0.cancel();
        Ok(())
    });
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_cancel_free(token: *mut CancelHandle) {
    // Concurrent users must already have finished before ownership is reclaimed.
    unsafe { buffer::free(token) }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn invalid_inputs_clear_handles_and_copy_queries_do_not_write_bytes() {
        assert_eq!(sigma_v1_abi(), 1 << 16);
        let mut ctx = std::ptr::null_mut();
        let mut needed = 99;
        // Every nonnull pointer here names a live exclusive local allocation.
        unsafe {
            assert_eq!(
                sigma_v1_context_new(
                    0xffff,
                    std::ptr::null(),
                    0,
                    std::ptr::null(),
                    0,
                    std::ptr::null(),
                    0,
                    &mut ctx
                ),
                status::ARGUMENT
            );
            assert!(ctx.is_null());
            assert_eq!(
                sigma_v1_context_new(
                    0x0321,
                    std::ptr::null(),
                    0,
                    std::ptr::null(),
                    0,
                    std::ptr::null(),
                    0,
                    &mut ctx
                ),
                status::OK
            );
            assert_eq!(
                sigma_v1_context_copy(ctx, std::ptr::null_mut(), 0, &mut needed),
                status::OK
            );
            assert!(needed > 14);
            assert_eq!(
                sigma_v1_context_copy(std::ptr::null(), std::ptr::null_mut(), 0, &mut needed),
                status::ARGUMENT
            );
            assert_eq!(needed, 0);
            sigma_v1_context_free(ctx);
            sigma_v1_context_free(std::ptr::null_mut());
        }
    }
}
