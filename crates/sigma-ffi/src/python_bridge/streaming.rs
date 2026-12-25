//! Borrowed preparation/sampling callbacks and owned, bounded placement cursors.

use super::{
    BytesArg, Response, owned,
    primitives_state::{ForeignChunks, ForeignSink, NextFn, WriteFn},
    source_state::NativeSourceHandle,
    values::Project,
};
use crate::{
    buffer,
    context::ContextHandle,
    handles::Mutable,
    sources::Source,
    status::{self, ARGUMENT, FfiResult, Status},
};
use sigma_core::{
    binding::{
        history::RoundBinding,
        prepare::{prepare_anchor, prepare_input},
        types::PersistentBinding,
    },
    layout::{HistoryLayoutPlan, LayoutPlan, iter_placed_binding, iter_placed_round_binding},
    rounds::control::CancellationToken,
    sources::{CanonicalSource, SourceChunks},
};
use std::{borrow::Cow, ffi::c_void};

pub(super) type ReadExactFn = unsafe extern "C" fn(*mut c_void, usize, *mut BytesArg) -> Status;
struct ForeignReader {
    read: ReadExactFn,
    user: *mut c_void,
}
impl sigma_core::binding::parameters::ByteReader for ForeignReader {
    fn read(&mut self, length: usize) -> sigma_core::Result<Vec<u8>> {
        let mut bytes = BytesArg {
            data: std::ptr::null(),
            length: 0,
        };
        // The callback lends one block until its next invocation, copied here.
        if unsafe { (self.read)(self.user, length, &mut bytes) } != status::OK {
            return Err(sigma_core::Error::Callback("byte reader callback failed"));
        }
        if bytes.length != length {
            return Err(sigma_core::Error::InvalidInput(
                "reader returned an unexpected number of bytes",
            ));
        }
        unsafe { buffer::input(bytes.data, bytes.length) }
            .map_err(|_| sigma_core::Error::Callback("invalid byte reader block"))
            .and_then(|bytes| {
                owned(bytes).map_err(|_| sigma_core::Error::LimitExceeded("byte reader allocation"))
            })
    }
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_sample(
    minimum: u64,
    maximum: u64,
    read: Option<ReadExactFn>,
    user: *mut c_void,
    out: *mut u64,
) -> Status {
    status::boundary(|| {
        // The output slot is exclusive; callback storage lives through sampling.
        let out = unsafe { buffer::zero(out)? };
        let mut reader = ForeignReader {
            read: read.ok_or(ARGUMENT)?,
            user,
        };
        *out = sigma_core::binding::parameters::sample_uniform(&mut reader, minimum, maximum)
            .map_err(status::core)?;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_sample_wide(
    minimum: *const u8,
    minimum_length: usize,
    maximum: *const u8,
    maximum_length: usize,
    read: Option<ReadExactFn>,
    user: *mut c_void,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // Inputs and callback storage are borrowed only during this sampler.
        unsafe {
            buffer::publish(out, || {
                let minimum = buffer::input(minimum, minimum_length)?;
                let maximum = buffer::input(maximum, maximum_length)?;
                let mut reader = ForeignReader {
                    read: read.ok_or(ARGUMENT)?,
                    user,
                };
                let value = sigma_core::binding::parameters::sample_uniform_wide(
                    &mut reader,
                    minimum,
                    maximum,
                )
                .map_err(status::core)?;
                Ok(Response::blob(value))
            })
        }
    })
}

/// # Safety
/// Exactly one live typed source is provided and retained through the operation.
pub(super) unsafe fn with_source<T>(
    public: *const Source,
    private: *const NativeSourceHandle,
    operation: impl FnOnce(&dyn CanonicalSource) -> FfiResult<T>,
) -> FfiResult<T> {
    match (public.is_null(), private.is_null()) {
        (false, true) => unsafe { buffer::handle(public)? }.with_canonical(operation),
        (true, false) => unsafe { buffer::handle(private)? }.with_canonical(operation),
        _ => Err(ARGUMENT),
    }
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_prepare(
    context: *const ContextHandle,
    public: *const Source,
    private: *const NativeSourceHandle,
    kind: u32,
    sink: Option<WriteFn>,
    user: *mut c_void,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // All owners and callback storage stay live during the synchronous passes.
        unsafe {
            buffer::publish(out, || {
                let context = buffer::handle(context)?;
                let cancel = CancellationToken::new();
                with_source(public, private, |source| match kind {
                    1 if sink.is_none() => {
                        let (anchor, identity) =
                            prepare_anchor(&context.0, source, &cancel).map_err(status::core)?;
                        let mut response = anchor.project().map_err(status::core)?;
                        response.blobs.push(identity.to_vec());
                        Ok(response)
                    }
                    2 => {
                        let mut sink = sink.map(|write| ForeignSink { write, user });
                        let prepared = prepare_input(
                            &context.0,
                            source,
                            sink.as_mut().map(|value| {
                                value as &mut dyn sigma_core::binding::prepare::MessageSink
                            }),
                            &cancel,
                        )
                        .map_err(status::core)?;
                        prepared.project().map_err(status::core)
                    }
                    _ => Err(ARGUMENT),
                })
            })
        }
    })
}

pub(super) struct PlacementCursor(Mutable<SourceChunks<'static>>);

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_placed_new(
    kind: u32,
    binding: *const u8,
    binding_length: usize,
    plan: *const u8,
    plan_length: usize,
    next: Option<NextFn>,
    user: *mut c_void,
    out: *mut *mut PlacementCursor,
) -> Status {
    status::boundary(|| {
        // Callbacks have no borrowed native parent. Every yielded foreign block
        // is copied before requesting another, so the iterator is truly owned.
        unsafe {
            buffer::publish(out, || {
                let binding = buffer::input(binding, binding_length)?;
                let plan = buffer::input(plan, plan_length)?;
                let next = next.ok_or(ARGUMENT)?;
                let chunks = Box::new(
                    ForeignChunks {
                        next,
                        user,
                        finished: false,
                    }
                    .map(|chunk| chunk.map(Cow::Owned)),
                );
                let placed = match kind {
                    1 => iter_placed_binding(
                        chunks,
                        &PersistentBinding::from_bytes(binding).map_err(status::core)?,
                        &LayoutPlan::from_bytes(plan).map_err(status::core)?,
                    ),
                    2 => iter_placed_round_binding(
                        chunks,
                        &RoundBinding::from_bytes(binding).map_err(status::core)?,
                        &HistoryLayoutPlan::from_bytes(plan).map_err(status::core)?,
                    ),
                    _ => return Err(ARGUMENT),
                }
                .map_err(status::core)?;
                Ok(PlacementCursor(Mutable::new(Box::new(placed))))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_placed_next(
    cursor: *mut PlacementCursor,
    eof: *mut u8,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // Clear all valid outputs before reporting any invalid output argument.
        let eof = unsafe { buffer::zero(eof) };
        unsafe {
            buffer::publish(out, || {
                let eof = eof?;
                buffer::handle(cursor)?.0.change(|cursor| {
                    match cursor.next().transpose().map_err(status::core)? {
                        Some(chunk) => Ok(Response::blob(chunk.into_owned())),
                        None => {
                            *eof = 1;
                            Ok(Response::new(Vec::new(), Vec::new()))
                        }
                    }
                })
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_placed_free(cursor: *mut PlacementCursor) {
    // The caller returns sole ownership after every pull/callback finishes.
    unsafe { buffer::free(cursor) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{context::ContextHandle, python_bridge::source_state::sigma_py_v1_source_bytes};

    #[test]
    fn wrong_reader_length_is_rejected_before_borrowing_or_copying_payload() {
        unsafe extern "C" fn oversized(_: *mut c_void, _: usize, bytes: *mut BytesArg) -> Status {
            // Metadata alone is malformed; the rejected payload is never read.
            unsafe {
                *bytes = BytesArg {
                    data: std::ptr::null(),
                    length: usize::MAX,
                };
            }
            status::OK
        }
        let mut reader = ForeignReader {
            read: oversized,
            user: std::ptr::null_mut(),
        };
        assert!(matches!(
            sigma_core::binding::parameters::ByteReader::read(&mut reader, 1),
            Err(sigma_core::Error::InvalidInput(
                "reader returned an unexpected number of bytes"
            ))
        ));
    }
    use sigma_core::{Context, Suite, rounds::evaluate::evaluate_bytes};
    use std::{cell::Cell, ptr};

    #[test]
    fn preparation_and_placement_are_native_and_do_not_eagerly_pull_the_base() {
        let context = ContextHandle(Context::for_suite(Suite::Deep, b"", b"", b"").unwrap());
        let evaluated = evaluate_bytes(&context.0, b"abc", None, None, true).unwrap();
        let mut source = ptr::null_mut();
        let mut response = ptr::null_mut();
        // Sources/results remain live through each borrow and are freed once.
        unsafe {
            assert_eq!(
                sigma_py_v1_source_bytes(b"abc".as_ptr(), 3, &mut source),
                status::OK
            );
            assert_eq!(
                sigma_py_v1_prepare(
                    &context,
                    ptr::null(),
                    source,
                    2,
                    None,
                    ptr::null_mut(),
                    &mut response
                ),
                status::OK
            );
            assert_eq!(
                (&*response).blobs[0],
                evaluated.prepared().binding().to_bytes().unwrap()
            );
            buffer::free(response);
            buffer::free(source);
        }
        unsafe extern "C" fn next(
            user: *mut c_void,
            out: *mut super::super::BytesArg,
            eof: *mut u8,
        ) -> Status {
            // Initialized test slots and state are borrowed only until return.
            unsafe {
                let count = &*user.cast::<Cell<usize>>();
                let index = count.get();
                count.set(index + 1);
                *out = super::super::BytesArg {
                    data: b"abc".as_ptr(),
                    length: if index == 0 { 3 } else { 0 },
                };
                *eof = u8::from(index != 0);
            }
            status::OK
        }
        let count = Cell::new(0usize);
        let mut cursor = ptr::null_mut();
        let binding = evaluated.prepared().binding().to_bytes().unwrap();
        let plan = evaluated.trace().unwrap().init_layout().to_bytes().unwrap();
        let mut bytes = Vec::new();
        unsafe {
            assert_eq!(
                sigma_py_v1_placed_new(
                    1,
                    binding.as_ptr(),
                    binding.len(),
                    plan.as_ptr(),
                    plan.len(),
                    Some(next),
                    (&count as *const Cell<usize>).cast_mut().cast(),
                    &mut cursor
                ),
                status::OK
            );
            assert_eq!(count.get(), 0);
            loop {
                let mut eof = 0;
                assert_eq!(
                    sigma_py_v1_placed_next(cursor, &mut eof, &mut response),
                    status::OK
                );
                if eof == 0 {
                    bytes.extend_from_slice(&(&*response).blobs[0]);
                }
                buffer::free(response);
                if eof == 1 {
                    break;
                }
            }
            sigma_py_v1_placed_free(cursor);
        }
        assert_eq!(count.get(), 2);
        assert_eq!(
            bytes,
            sigma_core::layout::place_binding(
                b"abc",
                evaluated.prepared().binding(),
                evaluated.trace().unwrap().init_layout()
            )
            .unwrap()
        );
    }
}
