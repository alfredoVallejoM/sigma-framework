//! Python consumption boundaries differ from the deliberately validating C API.

use sigma_core::sources::Hasher;

use crate::{
    buffer,
    context::{self, CancelHandle, ContextHandle},
    exports::options_snapshot,
    handles::{HasherHandle, HasherState, Mutable, OptionsHandle, observed_for_python},
    result::{FLAG_TRACE, ResultData},
    sources::Source,
    status::{self, Status},
};

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_hasher_new(
    ctx: *const ContextHandle,
    options: *const OptionsHandle,
    out: *mut *mut HasherHandle,
) -> Status {
    status::boundary(|| {
        // Handles are borrowed only during construction; state owns both clones.
        unsafe {
            buffer::publish(out, || {
                let context = context::context(ctx)?.clone();
                let options = options_snapshot(options)?;
                let backend = options.resolve_backend_for_hasher()?;
                let hasher = Hasher::new(context, backend, options.policy().clone())
                    .map_err(status::core)?;
                Ok(HasherHandle(Mutable::new(HasherState { hasher, options })))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_evaluate(
    ctx: *const ContextHandle,
    source: *mut Source,
    options: *const OptionsHandle,
    token: *const CancelHandle,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // Source owns an interior mutation guard across callbacks, not &mut Source.
        unsafe {
            buffer::publish(out, || {
                let context = context::context(ctx)?;
                let source = buffer::handle(source)?;
                let options = options_snapshot(options)?;
                let cancellation = context::cancellation(token)?;
                let backend = options.resolve_backend_for_hasher()?;
                let (_, result) = observed_for_python(&options, || {
                    Ok((
                        (),
                        source.evaluate_for_python(
                            context,
                            options.policy(),
                            backend.as_deref(),
                            cancellation,
                            options.flags() & FLAG_TRACE != 0,
                        )?,
                    ))
                })?;
                Ok(result)
            })
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        context::CancelHandle,
        handles::OptionsHandle,
        incremental::{
            sigma_v1_hasher_checkpoint, sigma_v1_hasher_finalize, sigma_v1_hasher_free,
            sigma_v1_hasher_info, sigma_v1_hasher_update,
        },
        operations::sigma_v1_evaluate,
        options::Options,
        status::{ARGUMENT, CANCELLED, OK, STATE},
    };
    use sigma_core::{Context, Suite, rounds::control::CancellationToken};
    use std::{cell::Cell, ffi::c_void, ptr};

    fn inputs() -> (ContextHandle, OptionsHandle) {
        let context = ContextHandle(
            Context::for_suite(Suite::Wide, b"python consumption", b"", b"").unwrap(),
        );
        let mut options = Options::default();
        options.backend(1, 0).unwrap();
        (context, OptionsHandle::new(options))
    }

    #[test]
    fn wide_backend_hasher_rejects_at_checkpoint_and_finalize_not_construction() {
        let (context, options) = inputs();
        let mut hasher = ptr::null_mut();
        // All local scalar/output slots are initialized and disjoint from inputs.
        unsafe {
            assert_eq!(sigma_py_v1_hasher_new(&context, &options, &mut hasher), OK);
            assert_eq!(sigma_v1_hasher_update(hasher, b"x".as_ptr(), 1), OK);
            let (mut length, mut provisional, mut result) = (0, 0, ptr::null_mut());
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    ptr::null(),
                    &mut length,
                    &mut provisional,
                    &mut result
                ),
                ARGUMENT
            );
            assert!(result.is_null());
            let mut rolled = 0;
            assert_eq!(sigma_v1_hasher_info(hasher, &mut length, &mut rolled), OK);
            assert_eq!(length, 1);
            let cancellation = CancelHandle(CancellationToken::new());
            cancellation.0.cancel();
            assert_eq!(
                sigma_v1_hasher_checkpoint(
                    hasher,
                    &cancellation,
                    &mut length,
                    &mut provisional,
                    &mut result
                ),
                CANCELLED
            );
            assert_eq!(sigma_v1_hasher_info(hasher, &mut length, &mut rolled), OK);
            assert_eq!(length, 1);
            assert_eq!(
                sigma_v1_hasher_finalize(hasher, ptr::null(), &mut result),
                ARGUMENT
            );
            assert_eq!(
                sigma_v1_hasher_info(hasher, &mut length, &mut rolled),
                STATE
            );
            sigma_v1_hasher_free(hasher);
        }
    }

    #[test]
    fn public_canonical_helper_borrows_bytes_and_replay_but_never_consumes_readers() {
        let bytes = Source::bytes(b"ab").unwrap();
        assert_eq!(
            bytes.with_canonical(|source| source.byte_length().map_err(status::core)),
            Ok(2)
        );
        let calls = Cell::new(0usize);
        unsafe extern "C" fn reset(_: *mut c_void) -> i32 {
            OK
        }
        unsafe extern "C" fn failed(_: *mut c_void, _: *mut u8, _: usize, _: *mut usize) -> i32 {
            crate::status::CALLBACK
        }
        // Callback storage remains live through all synchronous helper calls.
        unsafe {
            let reader =
                Source::reader(Some(empty_reader), (&raw const calls).cast_mut().cast()).unwrap();
            assert_eq!(reader.with_canonical(|_| Ok(())), Err(ARGUMENT));
            assert_eq!(calls.get(), 0);
            let replay = Source::replay(
                0,
                Some(empty_reader),
                Some(reset),
                (&raw const calls).cast_mut().cast(),
            )
            .unwrap();
            assert_eq!(
                replay.with_canonical(|source| {
                    for chunk in source.iter_chunks(1).map_err(status::core)? {
                        chunk.map_err(status::core)?;
                    }
                    Ok(())
                }),
                Ok(())
            );
            assert_eq!(calls.get(), 1);
            let replay = Source::replay(0, Some(failed), Some(reset), ptr::null_mut()).unwrap();
            assert_eq!(
                replay.with_canonical(|source| {
                    for chunk in source.iter_chunks(1).map_err(status::core)? {
                        chunk.map_err(status::core)?;
                    }
                    Ok(())
                }),
                Err(crate::status::CALLBACK)
            );
        }
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            bytes.with_canonical::<()>(|_| panic!("canonical helper poison regression"))
        }));
        assert!(result.is_err());
        assert_eq!(bytes.with_canonical(|_| Ok(())), Err(STATE));
    }

    unsafe extern "C" fn empty_reader(
        user: *mut c_void,
        _: *mut u8,
        _: usize,
        written: *mut usize,
    ) -> i32 {
        // The synchronous reader borrows this live Cell and exclusive output slot.
        unsafe {
            let calls = &*user.cast::<Cell<usize>>();
            calls.set(calls.get() + 1);
            *written = 0;
        }
        OK
    }

    #[test]
    fn python_reader_is_captured_before_wide_rejection_but_not_after_early_cancel() {
        let (context, options) = inputs();
        let calls = Cell::new(0usize);
        // Sources borrow callback/user only until the enclosing test drops them.
        unsafe {
            let mut source =
                Source::reader(Some(empty_reader), (&raw const calls).cast_mut().cast()).unwrap();
            let mut result = ptr::null_mut();
            assert_eq!(
                sigma_v1_evaluate(
                    &context,
                    &raw mut source,
                    &options,
                    ptr::null(),
                    &mut result
                ),
                ARGUMENT
            );
            assert_eq!(calls.get(), 0);
            assert_eq!(
                sigma_py_v1_evaluate(
                    &context,
                    &raw mut source,
                    &options,
                    ptr::null(),
                    &mut result
                ),
                ARGUMENT
            );
            assert_eq!(calls.get(), 1);
            assert!(result.is_null());
            let mut source =
                Source::reader(Some(empty_reader), (&raw const calls).cast_mut().cast()).unwrap();
            let cancellation = CancelHandle(CancellationToken::new());
            cancellation.0.cancel();
            assert_eq!(
                sigma_py_v1_evaluate(
                    &context,
                    &raw mut source,
                    &options,
                    &cancellation,
                    &mut result
                ),
                CANCELLED
            );
            assert_eq!(calls.get(), 1);
            assert!(result.is_null());
        }
    }
}
