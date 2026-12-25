//! Owned frame handles; INIT borrows a source only while validating or writing.

use super::{
    BytesArg, Response, array, owned,
    primitives_state::{ForeignSink, WriteFn},
    source_state::NativeSourceHandle,
    streaming::with_source,
};
use crate::{
    buffer,
    context::ContextHandle,
    sources::Source,
    status::{self, ARGUMENT, FfiResult, Status},
};
use sigma_core::{
    Error,
    binding::{history::RoundBinding, prepare::PreparedBinding, types::PersistentBinding},
    layout::{HistoryLayoutPlan, LayoutPlan},
    rounds::framing::{
        MAX_MATERIALIZED_FRAME,
        owned::{FrameKind, OwnedFrameSpec},
    },
    sources::CanonicalSource,
    spec::ids::AlgorithmId,
};
use std::ffi::c_void;

pub(super) struct FrameHandle(OwnedFrameSpec);

unsafe fn bytes<'a>(argument: *const BytesArg) -> FfiResult<&'a [u8]> {
    // The descriptor and its complete payload are borrowed through this call.
    let argument = unsafe { buffer::handle(argument)? };
    unsafe { buffer::input(argument.data, argument.length) }
}

fn frame_error(error: Error) -> Status {
    match error {
        Error::SourceChanged("init source content does not match prepared binding") => {
            status::core(Error::InvalidInput(
                "init source content does not match prepared binding",
            ))
        }
        Error::LimitExceeded("init frame is too large to materialize") => status::core(
            Error::InvalidInput("init frame is too large to materialize"),
        ),
        other => status::core(other),
    }
}

unsafe fn with_frame_source<T>(
    frame: &OwnedFrameSpec,
    public: *const Source,
    private: *const NativeSourceHandle,
    operation: impl FnOnce(Option<&dyn CanonicalSource>) -> FfiResult<T>,
) -> FfiResult<T> {
    if frame.kind() == FrameKind::Init {
        // Exactly one typed source is retained by the caller for the operation.
        unsafe { with_source(public, private, |source| operation(Some(source))) }
    } else if public.is_null() && private.is_null() {
        operation(None)
    } else {
        Err(ARGUMENT)
    }
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_init_new(
    ctx: *const ContextHandle,
    binding: *const BytesArg,
    identity: *const BytesArg,
    layout: *const BytesArg,
    public: *const Source,
    private: *const NativeSourceHandle,
    out: *mut *mut FrameHandle,
) -> Status {
    status::boundary(|| {
        // Inputs/descriptors remain immutable and disjoint from the exclusive out.
        unsafe {
            buffer::publish(out, || {
                let context = buffer::handle(ctx)?.0.clone();
                let binding =
                    PersistentBinding::from_bytes(bytes(binding)?).map_err(status::core)?;
                let identity: [u8; 32] = bytes(identity)?.try_into().map_err(|_| ARGUMENT)?;
                let prepared = PreparedBinding::new(binding, identity);
                let layout = LayoutPlan::from_bytes(bytes(layout)?).map_err(status::core)?;
                with_source(public, private, |source| {
                    OwnedFrameSpec::init(context, prepared, layout, source)
                        .map(FrameHandle)
                        .map_err(frame_error)
                })
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_state_new(
    kind: u32,
    ctx: *const ContextHandle,
    binding: *const BytesArg,
    layout: *const BytesArg,
    round_index: u64,
    state: *const BytesArg,
    out: *mut *mut FrameHandle,
) -> Status {
    status::boundary(|| {
        // Owned decoded fields outlive every temporary borrowed frame view.
        unsafe {
            buffer::publish(out, || {
                if !matches!(kind, 2 | 3) {
                    return Err(ARGUMENT);
                }
                let context = buffer::handle(ctx)?.0.clone();
                let binding = RoundBinding::from_bytes(bytes(binding)?).map_err(status::core)?;
                let layout = HistoryLayoutPlan::from_bytes(bytes(layout)?).map_err(status::core)?;
                let state = bytes(state)?;
                let expected = if kind == 3 {
                    context.fields().joint_algorithms.len() * 64
                } else {
                    usize::from(context.fields().state_size)
                };
                if kind == 3 && state.is_empty() {
                    return Err(status::core(Error::InvalidInput(
                        "vector must be non-empty bytes",
                    )));
                }
                if state.len() != expected {
                    return Err(status::core(Error::InvalidInput(if kind == 3 {
                        "vector width does not match joint algorithms"
                    } else {
                        "state size does not match context"
                    })));
                }
                let state = owned(state)?;
                OwnedFrameSpec::state(context, binding, layout, round_index, state, kind == 3)
                    .map(FrameHandle)
                    .map_err(frame_error)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_branch_new(
    ctx: *const ContextHandle,
    round_index: u64,
    branch_index: usize,
    algorithm: u16,
    state: *const FrameHandle,
    out: *mut *mut FrameHandle,
) -> Status {
    status::boundary(|| {
        // Typed state is already validated. Its private fields cannot be forged.
        unsafe {
            buffer::publish(out, || {
                let context = &buffer::handle(ctx)?.0;
                let state = &buffer::handle(state)?.0;
                let algorithm = AlgorithmId::try_from(algorithm).map_err(|_| ARGUMENT)?;
                OwnedFrameSpec::branch(context, round_index, branch_index, algorithm, state)
                    .map(FrameHandle)
                    .map_err(frame_error)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_fold_new(
    ctx: *const ContextHandle,
    round_index: u64,
    branches: *const BytesArg,
    branch_count: usize,
    out: *mut *mut FrameHandle,
) -> Status {
    status::boundary(|| {
        // Array bounds are checked before reading descriptors or allocating.
        unsafe {
            buffer::publish(out, || {
                let context = &buffer::handle(ctx)?.0;
                let branches = array(branches, branch_count)?;
                if branches.len() != context.fields().joint_algorithms.len() {
                    return Err(status::core(Error::InvalidInput(
                        "branches must match joint algorithms",
                    )));
                }
                if branches.iter().any(|branch| branch.length != 64) {
                    return Err(status::core(Error::InvalidInput(
                        "branch width does not match algorithm output size",
                    )));
                }
                let mut values = Vec::new();
                values
                    .try_reserve_exact(branch_count)
                    .map_err(|_| status::LIMIT)?;
                for branch in branches {
                    values.push(owned(buffer::input(branch.data, branch.length)?)?);
                }
                OwnedFrameSpec::fold(context, round_index, &values)
                    .map(FrameHandle)
                    .map_err(frame_error)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_info(
    frame: *const FrameHandle,
    kind: *mut u32,
    length: *mut u64,
) -> Status {
    status::boundary(|| {
        // Both valid scalar outputs are cleared even if the other pointer is null.
        let (kind, length) = unsafe { (buffer::zero(kind), buffer::zero(length)) };
        let (kind, length) = (kind?, length?);
        let frame = &unsafe { buffer::handle(frame)? }.0;
        *kind = frame.kind() as u32;
        *length = frame.encoded_length();
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_copy(
    frame: *const FrameHandle,
    public: *const Source,
    private: *const NativeSourceHandle,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The returned response owns one materialization; copy queries never replay.
        unsafe {
            buffer::publish(out, || {
                let frame = &buffer::handle(frame)?.0;
                if frame.kind() == FrameKind::Init
                    && frame.encoded_length() > MAX_MATERIALIZED_FRAME
                {
                    return Err(frame_error(Error::LimitExceeded(
                        "init frame is too large to materialize",
                    )));
                }
                let wire = with_frame_source(frame, public, private, |source| {
                    frame.to_bytes(source).map_err(frame_error)
                })?;
                let mut response = Response::blob(wire);
                response.operation = 600;
                Ok(response)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_write(
    frame: *const FrameHandle,
    public: *const Source,
    private: *const NativeSourceHandle,
    write: Option<WriteFn>,
    user: *mut c_void,
) -> Status {
    status::boundary(|| {
        // The sink borrows callback storage and every chunk only synchronously.
        let frame = &unsafe { buffer::handle(frame)? }.0;
        let mut sink = ForeignSink {
            write: write.ok_or(ARGUMENT)?,
            user,
        };
        unsafe {
            with_frame_source(frame, public, private, |source| {
                frame.write_to(source, &mut sink).map_err(frame_error)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_frame_free(frame: *mut FrameHandle) {
    // Nonnull input transfers unique ownership after all borrows/callbacks end.
    unsafe { buffer::free(frame) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        Context, Suite,
        binding::{history::history_seed, prepare::prepare_input},
        instrumentation::count_primitives,
        layout::{derive_history_layout, derive_layout},
        rounds::{control::CancellationToken, framing::InitFrame},
        sources::BytesSource,
        spec::ids::LayoutKind,
    };
    use std::{cell::Cell, ptr};

    fn argument(data: &[u8]) -> BytesArg {
        BytesArg {
            data: data.as_ptr(),
            length: data.len(),
        }
    }

    unsafe extern "C" fn sink(user: *mut c_void, data: *const u8, length: usize) -> Status {
        // Tests keep this unique Vec and the borrowed native block live throughout.
        unsafe {
            (&mut *user.cast::<Vec<u8>>())
                .extend_from_slice(std::slice::from_raw_parts(data, length));
        }
        status::OK
    }
    unsafe extern "C" fn bad_sink(user: *mut c_void, _: *const u8, _: usize) -> Status {
        // This live Cell only records the first synchronous callback invocation.
        unsafe {
            (&*user.cast::<Cell<bool>>()).set(true);
        }
        status::CALLBACK
    }

    #[test]
    fn init_handle_queries_do_not_hash_and_copy_response_never_replays_again() {
        let context =
            ContextHandle(Context::for_suite(Suite::Deep, b"owned ffi", b"", b"").unwrap());
        let source = BytesSource::new(b"24".to_vec());
        let prepared = prepare_input(&context.0, &source, None, &CancellationToken::new()).unwrap();
        let layout = derive_layout(&context.0, prepared.binding(), LayoutKind::Init, 0, 2).unwrap();
        let expected = InitFrame::new(&context.0, &prepared, &layout, &source)
            .unwrap()
            .to_bytes()
            .unwrap();
        let binding_wire = prepared.binding().to_bytes().unwrap();
        let layout_wire = layout.to_bytes().unwrap();
        let binding = argument(&binding_wire);
        let identity = argument(prepared.source_sha256());
        let layout = argument(&layout_wire);
        let source = Source::bytes(b"24").unwrap();
        let mut frame = ptr::null_mut();
        // All descriptors, handles and disjoint output locals outlive each call.
        unsafe {
            assert_eq!(
                sigma_py_v1_frame_init_new(
                    &context,
                    &binding,
                    &identity,
                    &layout,
                    &source,
                    ptr::null(),
                    &mut frame
                ),
                status::OK
            );
            let scope = count_primitives();
            let (mut kind, mut length) = (0, 0);
            assert_eq!(
                sigma_py_v1_frame_info(frame, &mut kind, &mut length),
                status::OK
            );
            assert_eq!((kind, length), (1, expected.len() as u64));
            let mut response = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_frame_copy(frame, &source, ptr::null(), &mut response),
                status::OK
            );
            let response = Box::from_raw(response);
            assert_eq!(response.operation, 600);
            assert_eq!(response.blobs.as_slice(), std::slice::from_ref(&expected));
            let mut actual: Vec<u8> = Vec::new();
            assert_eq!(
                sigma_py_v1_frame_write(
                    frame,
                    &source,
                    ptr::null(),
                    Some(sink),
                    (&raw mut actual).cast()
                ),
                status::OK
            );
            assert_eq!(actual, expected);
            assert!(scope.counts().is_empty());
            assert!(scope.physical_counts().is_empty());
            drop(source);
            assert_eq!(
                sigma_py_v1_frame_info(frame, &mut kind, &mut length),
                status::OK
            );
            assert_eq!(length, expected.len() as u64);
            let changed = Source::bytes(b"25").unwrap();
            let mut response = ptr::dangling_mut();
            assert_eq!(
                sigma_py_v1_frame_copy(frame, &changed, ptr::null(), &mut response),
                ARGUMENT
            );
            assert!(response.is_null());
            let source = Source::bytes(b"24").unwrap();
            let called = Cell::new(false);
            assert_eq!(
                sigma_py_v1_frame_write(
                    frame,
                    &source,
                    ptr::null(),
                    Some(bad_sink),
                    (&raw const called).cast_mut().cast()
                ),
                status::CALLBACK
            );
            assert!(called.get());
            length = 99;
            assert_eq!(
                sigma_py_v1_frame_info(frame, ptr::null_mut(), &mut length),
                ARGUMENT
            );
            assert_eq!(length, 0);
            sigma_py_v1_frame_free(frame);
            sigma_py_v1_frame_free(ptr::null_mut());
        }
    }

    #[test]
    fn branch_keeps_cached_bytes_after_state_free_and_rejects_mismatched_metadata() {
        for suite in [Suite::Deep, Suite::DeepVector] {
            let context =
                ContextHandle(Context::for_suite(suite, b"branch ffi", b"", b"").unwrap());
            let source = BytesSource::new(b"24".to_vec());
            let prepared =
                prepare_input(&context.0, &source, None, &CancellationToken::new()).unwrap();
            let history = history_seed(&context.0, prepared.binding()).unwrap();
            let binding = RoundBinding::new(prepared.binding().clone(), history);
            let vector = suite == Suite::DeepVector;
            let length = if vector {
                context.0.fields().joint_algorithms.len() * 64
            } else {
                usize::from(context.0.fields().state_size)
            };
            let value = vec![0x67; length];
            let layout = derive_history_layout(&context.0, &binding, 0, length as u64).unwrap();
            let binding_wire = binding.to_bytes().unwrap();
            let layout_wire = layout.to_bytes().unwrap();
            let expected_state =
                OwnedFrameSpec::state(context.0.clone(), binding, layout, 0, value.clone(), vector)
                    .unwrap();
            let algorithm = context.0.fields().joint_algorithms[0];
            let expected = OwnedFrameSpec::branch(&context.0, 0, 0, algorithm, &expected_state)
                .unwrap()
                .to_bytes(None)
                .unwrap();
            let mut state = ptr::null_mut();
            let mut branch = ptr::null_mut();
            // The owned wire buffers and stack context remain live throughout calls.
            unsafe {
                assert_eq!(
                    sigma_py_v1_frame_state_new(
                        if vector { 3 } else { 2 },
                        &context,
                        &argument(&binding_wire),
                        &argument(&layout_wire),
                        0,
                        &argument(&value),
                        &mut state
                    ),
                    status::OK
                );
                let scope = count_primitives();
                assert_eq!(
                    sigma_py_v1_frame_branch_new(
                        &context,
                        0,
                        0,
                        algorithm.into(),
                        state,
                        &mut branch
                    ),
                    status::OK
                );
                let mut failed = ptr::dangling_mut();
                assert_eq!(
                    sigma_py_v1_frame_branch_new(
                        &context,
                        1,
                        0,
                        algorithm.into(),
                        state,
                        &mut failed
                    ),
                    ARGUMENT
                );
                assert!(failed.is_null());
                sigma_py_v1_frame_free(state);
                let mut response = ptr::null_mut();
                assert_eq!(
                    sigma_py_v1_frame_copy(branch, ptr::null(), ptr::null(), &mut response),
                    status::OK
                );
                assert_eq!(Box::from_raw(response).blobs, [expected]);
                assert!(scope.counts().is_empty());
                assert!(scope.physical_counts().is_empty());
                sigma_py_v1_frame_free(branch);
            }
        }
    }
}
