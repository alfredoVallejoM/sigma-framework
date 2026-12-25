//! Functional entry points for the frozen low-level Python trajectory helpers.

use super::{
    BytesArg, Response, arguments,
    primitives_state::{ForeignChunks, ForeignSink, NextFn, TranscriptHandle, WriteFn},
    source_state::NativeSourceHandle,
    streaming::with_source,
};
use crate::{
    buffer,
    context::{self, CancelHandle, ContextHandle},
    exports::options_snapshot,
    handles::OptionsHandle,
    sources::Source,
    status::{self, ARGUMENT, FfiResult, Status},
};
use sigma_core::{
    binding::{
        PersistentBinding, PreparedBinding,
        history::{HistoryCommitment, RoundBinding},
    },
    instrumentation::without_compatibility,
    layout::{HistoryLayoutPlan, LayoutPlan},
    rounds::{control::CancellationToken, trajectory::compat},
    sources::{CanonicalSource, SourceChunks},
};
use std::{borrow::Cow, ffi::c_void};

fn prepared(blobs: &[&[u8]]) -> FfiResult<PreparedBinding> {
    let binding = PersistentBinding::from_bytes(blobs[0]).map_err(status::core)?;
    let identity = blobs[1].try_into().map_err(|_| ARGUMENT)?;
    Ok(PreparedBinding::new(binding, identity))
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_trajectory_source(
    kind: u32,
    context: *const ContextHandle,
    public: *const Source,
    private: *const NativeSourceHandle,
    cancel: *const CancelHandle,
    blobs: *const BytesArg,
    count: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| unsafe {
        // All owners, immutable blob arrays and output storage are disjoint.
        buffer::publish(out, || {
            let context = context::context(context)?;
            let token = CancellationToken::new();
            let token = context::cancellation(cancel)?.unwrap_or(&token);
            token.raise_if_cancelled().map_err(status::core)?;
            let a = arguments(std::ptr::null(), 0, blobs, count)?;
            with_source(public, private, |source| match kind {
                1 => {
                    a.exact(0, 0)?;
                    let setup = compat::base_setup(context, source, token).map_err(status::core)?;
                    Ok(Response::new(
                        Vec::new(),
                        vec![
                            setup.prepared.binding().to_bytes().map_err(status::core)?,
                            setup.prepared.source_sha256().to_vec(),
                            setup.parameters.to_bytes().map_err(status::core)?,
                            setup.init_layout.to_bytes().map_err(status::core)?,
                            setup.state,
                            setup.history.to_bytes().map_err(status::core)?,
                        ],
                    ))
                }
                2 => {
                    a.exact(0, 3)?;
                    let (prepared, layout) = without_compatibility(|| {
                        Ok::<_, status::Status>((
                            prepared(&a.blobs)?,
                            LayoutPlan::from_bytes(a.blobs[2]).map_err(status::core)?,
                        ))
                    })?;
                    compat::initial_state(context, &prepared, &layout, source)
                        .map(Response::blob)
                        .map_err(status::core)
                }
                _ => Err(ARGUMENT),
            })
        })
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_trajectory_step(
    kind: u32,
    context: *const ContextHandle,
    index: u64,
    blobs: *const BytesArg,
    count: usize,
    options: *const OptionsHandle,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| unsafe {
        // Native decoding is a boundary copy; each actual helper runs once.
        buffer::publish(out, || {
            let context = context::context(context)?;
            let a = arguments(std::ptr::null(), 0, blobs, count)?;
            a.exact(0, 4)?;
            match kind {
                1 => {
                    let (binding, layout) = without_compatibility(|| {
                        Ok::<_, status::Status>((
                            RoundBinding::from_bytes(a.blobs[0]).map_err(status::core)?,
                            HistoryLayoutPlan::from_bytes(a.blobs[2]).map_err(status::core)?,
                        ))
                    })?;
                    if !a.blobs[3].is_empty() || !options.is_null() {
                        return Err(ARGUMENT);
                    }
                    let tasks =
                        compat::history_deep_tasks(context, &binding, index, a.blobs[1], &layout)
                            .map_err(status::core)?;
                    let mut scalars = Vec::new();
                    let mut frames = Vec::new();
                    for task in tasks {
                        scalars.extend([
                            u64::from(task.position()),
                            u64::from(u16::from(task.algorithm())),
                            u64::from(u16::from(task.domain())),
                        ]);
                        frames.push(task.frame().to_vec());
                    }
                    Ok(Response::new(scalars, frames))
                }
                2 | 3 => {
                    let (prepared, history) = without_compatibility(|| {
                        Ok::<_, status::Status>((
                            prepared(&a.blobs)?,
                            HistoryCommitment::from_bytes(a.blobs[2]).map_err(status::core)?,
                        ))
                    })?;
                    if kind == 2 {
                        if !options.is_null() {
                            return Err(ARGUMENT);
                        }
                        let (layout, state, history) = compat::history_wide_transition(
                            context, &prepared, index, a.blobs[3], &history,
                        )
                        .map_err(status::core)?;
                        Ok(Response::new(
                            Vec::new(),
                            vec![
                                layout.to_bytes().map_err(status::core)?,
                                state,
                                history.to_bytes().map_err(status::core)?,
                            ],
                        ))
                    } else {
                        let options = options_snapshot(options)?;
                        let backend = options.resolve_backend_for_hasher()?;
                        let backend = backend
                            .as_deref()
                            .unwrap_or(&sigma_core::backends::SERIAL_DEEP_BRANCH_BACKEND);
                        let next = compat::history_deep_transition(
                            context, &prepared, index, a.blobs[3], &history, backend,
                        )
                        .map_err(status::core)?;
                        let mut blobs = vec![
                            next.layout.to_bytes().map_err(status::core)?,
                            next.state,
                            next.history.to_bytes().map_err(status::core)?,
                        ];
                        blobs.extend(next.branches);
                        Ok(Response::new(Vec::new(), blobs))
                    }
                }
                _ => Err(ARGUMENT),
            }
        })
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_write_message(
    writer: *mut TranscriptHandle,
    tag: u16,
    expected: u64,
    next: Option<NextFn>,
    next_user: *mut c_void,
    observer: Option<WriteFn>,
    user: *mut c_void,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| unsafe {
        // The source/writer leases survive every borrowed, synchronous callback.
        buffer::publish(out, || {
            let source = MessageChunks {
                next: next.ok_or(ARGUMENT)?,
                user: next_user,
                expected,
            };
            buffer::handle(writer)?.0.change(|writer| {
                let mut observer = observer.map(|write| ForeignSink { write, user });
                let identity = sigma_core::binding::prepare::write_message_transcript(
                    &source,
                    writer,
                    tag,
                    expected,
                    usize::MAX,
                    observer
                        .as_mut()
                        .map(|value| value as &mut dyn sigma_core::binding::prepare::MessageSink),
                    &CancellationToken::new(),
                )
                .map_err(status::core)?;
                Ok(Response::blob(identity.to_vec()))
            })
        })
    })
}

struct MessageChunks {
    next: NextFn,
    user: *mut c_void,
    expected: u64,
}

impl CanonicalSource for MessageChunks {
    fn byte_length(&self) -> sigma_core::Result<u64> {
        Ok(self.expected)
    }

    fn iter_chunks(&self, _chunk_size: usize) -> sigma_core::Result<SourceChunks<'_>> {
        // Python forwards the original chunk_size lazily, after the field header.
        Ok(Box::new(
            ForeignChunks {
                next: self.next,
                user: self.user,
                finished: false,
            }
            .map(|value| value.map(Cow::Owned)),
        ))
    }
}
