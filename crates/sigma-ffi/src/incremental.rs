//! Incremental C calls own their options and publish only complete results.

use sigma_core::sources::Hasher;

use crate::{
    buffer,
    context::{self, CancelHandle, ContextHandle},
    exports::options_snapshot,
    handles::{HasherHandle, HasherState, Mutable, OptionsHandle, observed},
    result::{FLAG_TRACE, ResultData},
    status::{self, Status},
};

/// # Safety
/// Handles remain live and the exclusive output slot is disjoint from inputs.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_hasher_new(
    ctx: *const ContextHandle,
    options: *const OptionsHandle,
    out: *mut *mut HasherHandle,
) -> Status {
    status::boundary(|| {
        // The output slot is exclusive and all borrowed handles remain live.
        unsafe {
            buffer::publish(out, || {
                let context = context::context(ctx)?.clone();
                let options = options_snapshot(options)?;
                let backend = options.resolve_backend(&context)?;
                let hasher = Hasher::new(context, backend, options.policy().clone())
                    .map_err(status::core)?;
                Ok(HasherHandle(Mutable::new(HasherState { hasher, options })))
            })
        }
    })
}

/// # Safety
/// The live hasher is exclusively used and message obeys the borrowed byte contract.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_hasher_update(
    hasher: *mut HasherHandle,
    message: *const u8,
    length: usize,
) -> Status {
    status::boundary(|| {
        // The caller supplies one stable input allocation and a live handle.
        let value = unsafe { buffer::handle(hasher)? };
        value.0.change(|value| {
            // update consumes or copies this borrowed slice before returning.
            value
                .hasher
                .update(unsafe { buffer::input(message, length)? })
                .map_err(status::core)
        })
    })
}

/// # Safety
/// The hasher is live; both scalar outputs are valid, exclusive and disjoint.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_hasher_info(
    hasher: *const HasherHandle,
    offset: *mut u64,
    rolled: *mut u8,
) -> Status {
    status::boundary(|| {
        // Evaluate both validations so every valid scalar is cleared on failure.
        let (offset, rolled) = unsafe { (buffer::zero(offset), buffer::zero(rolled)) };
        let (offset, rolled) = (offset?, rolled?);
        // No mutable reference is formed; read rejects an active mutable lease.
        let value = unsafe { buffer::handle(hasher)? };
        let (length, disk) = value.0.read(|value| {
            Ok((
                value.hasher.offset().map_err(status::core)?,
                value.hasher.rolled_to_disk().map_err(status::core)?,
            ))
        })?;
        *offset = length;
        *rolled = u8::from(disk);
        Ok(())
    })
}

/// # Safety
/// Handles remain live; outputs are exclusive, mutually disjoint and own no result.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_hasher_checkpoint(
    hasher: *mut HasherHandle,
    token: *const CancelHandle,
    offset: *mut u64,
    provisional: *mut u8,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // All output allocations are exclusive and mutually disjoint. Validate
        // them together before ? so each valid output is initialized on failure.
        let (offset, provisional, result) = unsafe {
            (
                buffer::zero(offset),
                buffer::zero(provisional),
                buffer::zero(out),
            )
        };
        let (offset, provisional, _) = (offset?, provisional?, result?);
        let mut completed_offset = 0;
        // publish clears out before callbacks; numeric outputs remain zero until
        // both evaluation and owned result construction have completed.
        unsafe {
            buffer::publish(out, || {
                let cancellation = context::cancellation(token)?;
                let value = buffer::handle(hasher)?;
                let (length, result) = value.0.change(|value| {
                    let HasherState { hasher, options } = value;
                    observed(options, || {
                        hasher
                            .checkpoint_evaluation(cancellation, options.flags() & FLAG_TRACE != 0)
                            .map_err(status::core)
                    })
                })?;
                completed_offset = length;
                Ok(result)
            })?
        };
        *offset = completed_offset;
        *provisional = 1;
        Ok(())
    })
}

/// # Safety
/// Handles remain live and the exclusive output slot owns no existing result.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_hasher_finalize(
    hasher: *mut HasherHandle,
    token: *const CancelHandle,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // Validate the output and cancellation handle before consuming state.
        // Once entered, core finalization consumes the hasher even on cancellation.
        unsafe {
            buffer::publish(out, || {
                let cancellation = context::cancellation(token)?;
                let value = buffer::handle(hasher)?;
                value.0.change(|value| {
                    let HasherState { hasher, options } = value;
                    observed(options, || {
                        let evaluation = hasher
                            .finalize_evaluation(cancellation, options.flags() & FLAG_TRACE != 0)
                            .map_err(status::core)?;
                        Ok(((), evaluation))
                    })
                    .map(|(_, result)| result)
                })
            })
        }
    })
}

/// # Safety
/// A nonnull pointer transfers sole ownership exactly once after all users finish.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn sigma_v1_hasher_free(hasher: *mut HasherHandle) {
    // The caller transfers sole ownership after all uses and callbacks finish.
    unsafe { buffer::free(hasher) }
}

#[cfg(test)]
mod tests {
    use std::{ffi::c_void, ptr};

    use sigma_core::{
        Context, Suite, api::hash_bytes, crypto::primitives, rounds::control::CancellationToken,
    };

    use super::*;
    use crate::{
        backend::Tasks,
        exports::sigma_v1_options_free,
        options::Options,
        status::{ARGUMENT, BACKEND, CANCELLED, LIMIT, OK, RANGE, STATE},
    };

    fn new_hasher(suite: Suite, options: Options) -> (Context, *mut HasherHandle) {
        let context = Context::for_suite(suite, b"incremental ffi", &[], &[]).unwrap();
        let handle = ContextHandle(context.clone());
        let options = Box::into_raw(Box::new(OptionsHandle::new(options)));
        let mut hasher = ptr::null_mut();
        // The input handles and the output slot are disjoint live allocations.
        unsafe {
            assert_eq!(sigma_v1_hasher_new(&handle, options, &mut hasher), OK);
            sigma_v1_options_free(options);
        }
        (context, hasher)
    }

    #[test]
    fn constructor_rejects_invalid_context_and_source_policy_without_publishing() {
        let context =
            ContextHandle(Context::for_suite(Suite::Wide, b"incremental ffi", &[], &[]).unwrap());
        let mut hasher = ptr::dangling_mut::<HasherHandle>();
        // Null mandatory pointers are rejected; every nonnull output is a live local.
        unsafe {
            assert_eq!(
                sigma_v1_hasher_new(ptr::null(), ptr::null(), &mut hasher),
                ARGUMENT
            );
            assert!(hasher.is_null());
            assert_eq!(
                sigma_v1_hasher_new(&context, ptr::null(), ptr::null_mut()),
                ARGUMENT
            );
        }
        let mut incompatible_policy = Options::default();
        incompatible_policy.limits(12, 9, 4).unwrap();
        let mut incompatible_backend = Options::default();
        incompatible_backend.backend(1, 0).unwrap();
        for options in [incompatible_policy, incompatible_backend] {
            let options = OptionsHandle::new(options);
            // Both inputs remain live and the output has no prior owner.
            unsafe {
                assert_eq!(
                    sigma_v1_hasher_new(&context, &options, &mut hasher),
                    ARGUMENT
                );
                assert!(hasher.is_null());
            }
        }
    }

    #[test]
    fn checkpoints_and_final_results_own_copied_options_and_observations() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let mut options = Options::default();
            options.limits(2, 128, 4).unwrap();
            options.observe(15, 4 * 1024 * 1024).unwrap();
            let (context, hasher) = new_hasher(suite, options);
            let mut offset = 99;
            let mut rolled = 99;
            let mut provisional = 99;
            let mut first = ptr::null_mut();
            let mut second = ptr::null_mut();
            let mut final_result = ptr::null_mut();
            // Handles remain owned until the final frees; all outputs are disjoint.
            unsafe {
                assert_eq!(sigma_v1_hasher_update(hasher, b"abc".as_ptr(), 3), OK);
                assert_eq!(sigma_v1_hasher_info(hasher, &mut offset, &mut rolled), OK);
                assert_eq!((offset, rolled), (3, 1));
                assert_eq!(
                    sigma_v1_hasher_checkpoint(
                        hasher,
                        ptr::null(),
                        &mut offset,
                        &mut provisional,
                        &mut first
                    ),
                    OK
                );
                assert_eq!((offset, provisional), (3, 1));
                assert_eq!(
                    sigma_v1_hasher_checkpoint(
                        hasher,
                        ptr::null(),
                        &mut offset,
                        &mut provisional,
                        &mut second
                    ),
                    OK
                );
                assert_eq!((&*first).field(1, 0, 0), (&*second).field(1, 0, 0));
                buffer::free(second);
                second = ptr::null_mut();
                assert_eq!((&*first).info().flags, 15);
                assert!((&*first).counts_len().unwrap() > 0);
                assert!((&*first).capture_len().unwrap() > 0);
                assert_eq!((&*first).field(14, 0, 0).unwrap().len(), 32);
                let expected = hash_bytes(&context, b"abc", None, None).unwrap();
                assert_eq!((&*first).digest(), &expected);
                assert_eq!(sigma_v1_hasher_update(hasher, b"\0d".as_ptr(), 2), OK);
                assert_eq!(
                    sigma_v1_hasher_finalize(hasher, ptr::null(), &mut final_result),
                    OK
                );
                assert_eq!(sigma_v1_hasher_update(hasher, ptr::null(), 0), STATE);
                assert_eq!(
                    sigma_v1_hasher_finalize(hasher, ptr::null(), &mut second),
                    STATE
                );
                // The second checkpoint was freed before reusing its output slot.
                assert!(second.is_null());
                assert_eq!(
                    sigma_v1_hasher_info(hasher, &mut offset, &mut rolled),
                    STATE
                );
                assert_eq!((offset, rolled), (0, 0));
                sigma_v1_hasher_free(hasher);
                let expected = hash_bytes(&context, b"abc\0d", None, None).unwrap();
                assert_eq!((&*final_result).digest(), &expected);
                assert!((&*first).validate_trace().is_ok());
                buffer::free(first);
                buffer::free(final_result);
                sigma_v1_hasher_free(ptr::null_mut());
            }
        }
    }

    #[test]
    fn invalid_outputs_and_cancelled_checkpoints_preserve_state_but_finalize_consumes() {
        let (_, hasher) = new_hasher(Suite::Wide, Options::default());
        let mut offset = 99;
        let mut rolled = 99;
        let mut provisional = 99;
        let mut result = ptr::dangling_mut::<ResultData>();
        let token = CancelHandle(CancellationToken::new());
        token.0.cancel();
        // Null and oversized buffers are rejected before creating byte slices;
        // all nonnull output pointers refer to disjoint live locals.
        unsafe {
            assert_eq!(sigma_v1_hasher_update(hasher, ptr::null(), 1), ARGUMENT);
            assert_eq!(
                sigma_v1_hasher_update(hasher, ptr::null(), usize::MAX),
                RANGE
            );
            assert_eq!(sigma_v1_hasher_update(hasher, b"abc".as_ptr(), 3), OK);
            assert_eq!(
                sigma_v1_hasher_info(hasher, ptr::null_mut(), &mut rolled),
                ARGUMENT
            );
            assert_eq!(rolled, 0);
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    ptr::null(),
                    ptr::null_mut(),
                    &mut provisional,
                    &mut result
                ),
                ARGUMENT
            );
            assert_eq!(provisional, 0);
            assert!(result.is_null());
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    ptr::null(),
                    &mut offset,
                    ptr::null_mut(),
                    &mut result
                ),
                ARGUMENT
            );
            assert_eq!(offset, 0);
            assert!(result.is_null());
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    ptr::null(),
                    &mut offset,
                    &mut provisional,
                    ptr::null_mut()
                ),
                ARGUMENT
            );
            assert_eq!((offset, provisional), (0, 0));
            assert_eq!(
                sigma_v1_hasher_finalize(hasher, &token, ptr::null_mut()),
                ARGUMENT
            );
            assert_eq!(sigma_v1_hasher_info(hasher, &mut offset, &mut rolled), OK);
            assert_eq!(offset, 3);
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    &token,
                    &mut offset,
                    &mut provisional,
                    &mut result
                ),
                CANCELLED
            );
            assert_eq!((offset, provisional), (0, 0));
            assert!(result.is_null());
            assert_eq!(sigma_v1_hasher_update(hasher, b"d".as_ptr(), 1), OK);
            assert_eq!(
                sigma_v1_hasher_finalize(hasher, &token, &mut result),
                CANCELLED
            );
            assert!(result.is_null());
            assert_eq!(sigma_v1_hasher_update(hasher, ptr::null(), 0), STATE);
            assert_eq!(
                sigma_v1_hasher_info(hasher, &mut offset, &mut rolled),
                STATE
            );
            assert_eq!((offset, rolled), (0, 0));
            sigma_v1_hasher_free(hasher);
        }

        let mut options = Options::default();
        options.observe(4, 1).unwrap();
        let (_, hasher) = new_hasher(Suite::Wide, options);
        // A capture quota failure cannot publish a digest or consume a checkpoint.
        unsafe {
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    ptr::null(),
                    &mut offset,
                    &mut provisional,
                    &mut result
                ),
                LIMIT
            );
            assert!(result.is_null());
            assert_eq!((offset, provisional), (0, 0));
            assert_eq!(sigma_v1_hasher_update(hasher, b"x".as_ptr(), 1), OK);
            assert_eq!(
                sigma_v1_hasher_finalize(hasher, ptr::null(), &mut result),
                LIMIT
            );
            assert!(result.is_null());
            assert_eq!(
                sigma_v1_hasher_info(hasher, &mut offset, &mut rolled),
                STATE
            );
            sigma_v1_hasher_free(hasher);
        }
    }

    struct CallbackState {
        hasher: *mut HasherHandle,
        calls: usize,
        info_status: Status,
        update_status: Status,
        outputs_cleared: bool,
    }

    unsafe extern "C" fn reenter(user: *mut c_void, tasks: *mut Tasks) -> Status {
        // Tests keep this user allocation and synchronous batch live for the call.
        let state = unsafe { &mut *user.cast::<CallbackState>() };
        state.calls += 1;
        let mut offset = 99;
        let mut rolled = 99;
        // Reentry is legal to attempt and must return STATE without mutation.
        state.info_status = unsafe { sigma_v1_hasher_info(state.hasher, &mut offset, &mut rolled) };
        state.outputs_cleared = offset == 0 && rolled == 0;
        state.update_status = unsafe { sigma_v1_hasher_update(state.hasher, ptr::null(), 0) };
        // Do not panic through C: ordinary failures become a callback status.
        let tasks = unsafe { &*tasks };
        let length = match tasks.len() {
            Ok(value) => value,
            Err(error) => return error,
        };
        for index in 0..length {
            let task = match tasks.get(index) {
                Ok(value) => value,
                Err(error) => return error,
            };
            let value = match primitives::hash_bytes(task.algorithm(), task.domain(), task.frame())
            {
                Ok(value) => value,
                Err(error) => return status::core(error),
            };
            if let Err(error) = tasks.submit(task.position(), &value) {
                return error;
            }
        }
        OK
    }

    #[test]
    fn copied_callback_lifetime_and_exclusive_reentry_survive_options_free() {
        let mut state = CallbackState {
            hasher: ptr::null_mut(),
            calls: 0,
            info_status: BACKEND,
            update_status: BACKEND,
            outputs_cleared: false,
        };
        let mut options = Options::default();
        // The local state and non-unwinding function outlive the resulting hasher.
        unsafe {
            options
                .custom(Some(reenter), (&raw mut state).cast())
                .unwrap();
        }
        let (context, hasher) = new_hasher(Suite::Deep, options);
        state.hasher = hasher;
        let mut result = ptr::null_mut();
        // The copied backend remains live after new_hasher frees original options.
        unsafe {
            assert_eq!(sigma_v1_hasher_update(hasher, b"abc".as_ptr(), 3), OK);
            assert_eq!(
                sigma_v1_hasher_finalize(hasher, ptr::null(), &mut result),
                OK
            );
            assert!(state.calls > 0);
            assert_eq!((state.info_status, state.update_status), (STATE, STATE));
            assert!(state.outputs_cleared);
            sigma_v1_hasher_free(hasher);
            assert_eq!(
                (&*result).digest(),
                &hash_bytes(&context, b"abc", None, None).unwrap()
            );
            buffer::free(result);
        }
    }
}
