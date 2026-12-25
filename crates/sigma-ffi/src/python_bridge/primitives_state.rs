//! Stateful primitive/transcript adapters; foreign chunks are copied one at a time.

use std::ffi::c_void;

use sigma_core::{
    Error,
    crypto::{HashAccumulator, ShakeReader},
    spec::{
        ids::{AlgorithmId, DomainId},
        transcript::{TranscriptSink, TranscriptWriter},
    },
};

use super::{BytesArg, Response, owned};
use crate::{
    buffer,
    handles::Mutable,
    status::{self, ARGUMENT, Status},
};

enum Primitive {
    Hash(HashAccumulator),
    Shake(ShakeReader),
}
pub(super) struct PrimitiveHandle(Mutable<Primitive>);

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_primitive_new(
    kind: u32,
    algorithm: u16,
    domain: u16,
    seed: *const u8,
    length: usize,
    out: *mut *mut PrimitiveHandle,
) -> Status {
    status::boundary(|| {
        // Every borrowed input remains live until construction finishes.
        unsafe {
            buffer::publish(out, || {
                let domain = DomainId::try_from(domain).map_err(|_| ARGUMENT)?;
                let seed = buffer::input(seed, length)?;
                let state = match kind {
                    1 if seed.is_empty() => Primitive::Hash(
                        HashAccumulator::new(
                            AlgorithmId::try_from(algorithm).map_err(|_| ARGUMENT)?,
                            domain,
                        )
                        .map_err(status::core)?,
                    ),
                    2 if algorithm == 0 => {
                        Primitive::Shake(ShakeReader::new(domain, seed).map_err(status::core)?)
                    }
                    _ => return Err(ARGUMENT),
                };
                Ok(PrimitiveHandle(Mutable::new(state)))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_primitive_call(
    handle: *mut PrimitiveHandle,
    operation: u32,
    amount: u64,
    data: *const u8,
    length: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The exclusive output is clear before taking the state lease.
        unsafe {
            buffer::publish(out, || {
                let data = buffer::input(data, length)?;
                buffer::handle(handle)?
                    .0
                    .change(|state| match (state, operation) {
                        (Primitive::Hash(value), 1) if amount == 0 => {
                            value.update(data).map_err(status::core)?;
                            Ok(Response::new(Vec::new(), Vec::new()))
                        }
                        (Primitive::Hash(value), 2) if amount == 0 && data.is_empty() => Ok(
                            Response::blob(value.digest().map_err(status::core)?.to_vec()),
                        ),
                        (Primitive::Shake(value), 3) if data.is_empty() => Ok(Response::blob(
                            value.read(super::size(amount)?).map_err(status::core)?,
                        )),
                        (Primitive::Shake(value), 4) if amount == 0 && data.is_empty() => {
                            Ok(Response::scalar(value.buffered_bytes() as u64))
                        }
                        _ => Err(ARGUMENT),
                    })
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_primitive_free(handle: *mut PrimitiveHandle) {
    // The caller returns sole ownership after all state calls have completed.
    unsafe { buffer::free(handle) }
}

pub(super) type WriteFn = unsafe extern "C" fn(*mut c_void, *const u8, usize) -> Status;
pub(super) type NextFn = unsafe extern "C" fn(*mut c_void, *mut BytesArg, *mut u8) -> Status;

pub(super) struct ForeignSink {
    pub(super) write: WriteFn,
    pub(super) user: *mut c_void,
}
impl TranscriptSink for ForeignSink {
    fn update(&mut self, data: &[u8]) -> sigma_core::Result<()> {
        // The caller retains write/user and does not retain this borrowed slice.
        if unsafe { (self.write)(self.user, data.as_ptr(), data.len()) } == status::OK {
            Ok(())
        } else {
            Err(Error::Callback("transcript sink callback failed"))
        }
    }
}

pub(super) struct TranscriptHandle(pub(super) Mutable<TranscriptWriter<ForeignSink>>);

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_transcript_info(
    handle: *mut TranscriptHandle,
    last_tag: *mut u16,
) -> Status {
    status::boundary(|| {
        // The output scalar is exclusive and no callback runs in this query.
        let last_tag = unsafe { buffer::zero(last_tag)? };
        unsafe { buffer::handle(handle)? }.0.change(|writer| {
            *last_tag = writer.writable_last_tag().map_err(status::core)?;
            Ok(())
        })
    })
}

pub(super) struct ForeignChunks {
    pub(super) next: NextFn,
    pub(super) user: *mut c_void,
    pub(super) finished: bool,
}
impl Iterator for ForeignChunks {
    type Item = sigma_core::Result<Vec<u8>>;
    fn next(&mut self) -> Option<Self::Item> {
        if self.finished {
            return None;
        }
        let mut bytes = BytesArg {
            data: std::ptr::null(),
            length: 0,
        };
        let mut eof = 0;
        // The callback lends its chunk until the next callback; copying here
        // avoids extending a foreign borrow across iterator advancement.
        let status = unsafe { (self.next)(self.user, &mut bytes, &mut eof) };
        let result = if status != status::OK || eof > 1 || (eof == 1 && bytes.length != 0) {
            Err(Error::Callback("transcript chunk callback failed"))
        } else if eof == 1 {
            self.finished = true;
            return None;
        } else {
            // The synchronous callback guarantees valid initialized bytes.
            unsafe { buffer::input(bytes.data, bytes.length) }
                .map_err(|_| Error::Callback("invalid transcript callback chunk"))
                .and_then(|bytes| {
                    owned(bytes).map_err(|_| Error::LimitExceeded("transcript chunk allocation"))
                })
        };
        if result.is_err() {
            self.finished = true;
        }
        Some(result)
    }
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_transcript_new(
    domain: u16,
    write: Option<WriteFn>,
    user: *mut c_void,
    out: *mut *mut TranscriptHandle,
) -> Status {
    status::boundary(|| {
        // Borrowed callback/user remain live through transcript_free.
        unsafe {
            buffer::publish(out, || {
                let domain = DomainId::try_from(domain).map_err(|_| ARGUMENT)?;
                let sink = ForeignSink {
                    write: write.ok_or(ARGUMENT)?,
                    user,
                };
                let writer = TranscriptWriter::new(sink, domain).map_err(status::core)?;
                Ok(TranscriptHandle(Mutable::new(writer)))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_transcript_field(
    handle: *mut TranscriptHandle,
    tag: u16,
    length: u64,
    next: Option<NextFn>,
    user: *mut c_void,
) -> Status {
    status::boundary(|| {
        let next = next.ok_or(ARGUMENT)?;
        // The handle is exclusively leased, including while callbacks run.
        unsafe { buffer::handle(handle)? }.0.change(|writer| {
            writer
                .write_field(
                    tag,
                    length,
                    ForeignChunks {
                        next,
                        user,
                        finished: false,
                    },
                )
                .map_err(status::core)
        })
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_transcript_finish(
    handle: *mut TranscriptHandle,
) -> Status {
    status::boundary(|| {
        // The synchronous state lease rejects foreign reentry.
        unsafe { buffer::handle(handle)? }
            .0
            .change(|writer| writer.finish().map_err(status::core))
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_transcript_free(handle: *mut TranscriptHandle) {
    // No callbacks run during destruction; caller returns sole ownership.
    unsafe { buffer::free(handle) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::ptr;

    #[test]
    fn primitive_states_preserve_cursor_and_single_finalization() {
        let mut handle = ptr::null_mut();
        let mut response = ptr::null_mut();
        // All pointers refer to disjoint live allocations, freed once below.
        unsafe {
            assert_eq!(
                sigma_py_v1_primitive_new(1, 1, 0x0308, ptr::null(), 0, &mut handle),
                status::OK
            );
            for byte in b"abc" {
                assert_eq!(
                    sigma_py_v1_primitive_call(handle, 1, 0, byte, 1, &mut response),
                    status::OK
                );
                buffer::free(response);
            }
            assert_eq!(
                sigma_py_v1_primitive_call(handle, 2, 0, ptr::null(), 0, &mut response),
                status::OK
            );
            let output = (&*response).blobs[0].clone();
            buffer::free(response);
            assert_eq!(
                output,
                sigma_core::crypto::hash_bytes(AlgorithmId::Sha512, DomainId::InitFrame, b"abc")
                    .unwrap()
            );
            assert_eq!(
                sigma_py_v1_primitive_call(handle, 2, 0, ptr::null(), 0, &mut response),
                status::STATE
            );
            assert!(response.is_null());
            sigma_py_v1_primitive_free(handle);
            assert_eq!(
                sigma_py_v1_primitive_new(2, 0, 0x0308, b"seed".as_ptr(), 4, &mut handle),
                status::OK
            );
            let mut output = Vec::new();
            for size in [0, 1, 71, 3] {
                assert_eq!(
                    sigma_py_v1_primitive_call(handle, 3, size, ptr::null(), 0, &mut response),
                    status::OK
                );
                output.extend_from_slice(&(&*response).blobs[0]);
                buffer::free(response);
            }
            assert_eq!(
                output,
                ShakeReader::new(DomainId::InitFrame, b"seed")
                    .unwrap()
                    .read(75)
                    .unwrap()
            );
            sigma_py_v1_primitive_free(handle);
            sigma_py_v1_primitive_free(ptr::null_mut());
        }
    }

    struct Sink {
        chunks: Vec<Vec<u8>>,
        fail: bool,
    }
    unsafe extern "C" fn write(user: *mut c_void, data: *const u8, length: usize) -> Status {
        // The test lends this sink and each data slice for this synchronous call.
        let sink = unsafe { &mut *user.cast::<Sink>() };
        if sink.fail {
            return status::CALLBACK;
        }
        sink.chunks
            .push(unsafe { buffer::input(data, length) }.unwrap().to_vec());
        status::OK
    }
    unsafe extern "C" fn next(user: *mut c_void, data: *mut BytesArg, eof: *mut u8) -> Status {
        // The borrowed counter and outputs are disjoint live test allocations.
        let count = unsafe { &mut *user.cast::<usize>() };
        unsafe {
            *data = BytesArg {
                data: b"xy".as_ptr(),
                length: if *count == 0 { 2 } else { 0 },
            };
            *eof = u8::from(*count != 0);
        }
        *count += 1;
        status::OK
    }

    #[test]
    fn transcript_streams_exact_chunks_and_cannot_recover_after_partial_failure() {
        let mut sink = Sink {
            chunks: Vec::new(),
            fail: false,
        };
        let mut writer = ptr::null_mut();
        let mut count = 0usize;
        // Callbacks and user allocations outlive the writer and never unwind.
        unsafe {
            assert_eq!(
                sigma_py_v1_transcript_new(
                    0x0308,
                    Some(write),
                    ptr::from_mut(&mut sink).cast(),
                    &mut writer
                ),
                status::OK
            );
            assert_eq!(
                sigma_py_v1_transcript_field(
                    writer,
                    1,
                    2,
                    Some(next),
                    ptr::from_mut(&mut count).cast()
                ),
                status::OK
            );
            assert_eq!(
                sink.chunks,
                [
                    b"SIGMA3TR\0\x03".to_vec(),
                    b"\x03\x08".to_vec(),
                    b"\0\x01\0\0\0\0\0\0\0\x02".to_vec(),
                    b"xy".to_vec()
                ]
            );
            sink.fail = true;
            assert_eq!(
                sigma_py_v1_transcript_field(
                    writer,
                    2,
                    0,
                    Some(next),
                    ptr::from_mut(&mut count).cast()
                ),
                status::CALLBACK
            );
            assert_eq!(sigma_py_v1_transcript_finish(writer), status::STATE);
            sigma_py_v1_transcript_free(writer);
            sigma_py_v1_transcript_free(ptr::null_mut());
        }
    }
}
