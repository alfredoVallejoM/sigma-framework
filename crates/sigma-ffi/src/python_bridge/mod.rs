//! Private Python compatibility ABI, independently versioned from sigma_v1.
//! Inputs are borrowed arrays; responses own frozen scalar/blob projections.

mod backend_direct;
mod backend_state;
mod codecs;
mod derivations;
mod frames_state;
pub(crate) mod invocation;
mod primitives_state;
mod python_evaluate;
mod raw_hash;
mod result_projection;
mod source_state;
mod source_util;
mod streaming;
#[cfg(test)]
mod tests;
mod trace_snapshot;
mod trajectory_compat;
mod values;

use crate::{
    buffer,
    status::{self, ARGUMENT, FfiResult, LIMIT, RANGE, Status},
};

#[repr(C)]
pub(crate) struct BytesArg {
    pub data: *const u8,
    pub length: usize,
}

pub(crate) struct Response {
    operation: u32,
    scalars: Vec<u64>,
    blobs: Vec<Vec<u8>>,
}

impl Response {
    fn new(scalars: Vec<u64>, blobs: Vec<Vec<u8>>) -> Self {
        Self {
            operation: 0,
            scalars,
            blobs,
        }
    }
    fn blob(value: Vec<u8>) -> Self {
        Self::new(Vec::new(), vec![value])
    }
    fn scalar(value: u64) -> Self {
        Self::new(vec![value], Vec::new())
    }
}

struct Arguments<'a> {
    scalars: &'a [u64],
    blobs: Vec<&'a [u8]>,
}
impl Arguments<'_> {
    fn exact(&self, scalars: usize, blobs: usize) -> FfiResult<()> {
        if self.scalars.len() != scalars || self.blobs.len() != blobs {
            Err(ARGUMENT)
        } else {
            Ok(())
        }
    }
    fn fields(&self, scalar_offset: usize, blob_offset: usize) -> FfiResult<Vec<(u16, &[u8])>> {
        let scalars = self.scalars.get(scalar_offset..).ok_or(ARGUMENT)?;
        let blobs = self.blobs.get(blob_offset..).ok_or(ARGUMENT)?;
        if scalars.len() != blobs.len() {
            return Err(ARGUMENT);
        }
        scalars
            .iter()
            .zip(blobs)
            .map(|(tag, value)| Ok((word(*tag)?, *value)))
            .collect()
    }
}

/// # Safety
/// Arrays and all nonempty blobs satisfy the immutable FFI borrowing contract.
unsafe fn arguments<'a>(
    scalars: *const u64,
    scalar_count: usize,
    blobs: *const BytesArg,
    blob_count: usize,
) -> FfiResult<Arguments<'a>> {
    if scalar_count > u16::MAX as usize || blob_count > u16::MAX as usize {
        return Err(LIMIT);
    }
    // Both descriptors and the payloads remain live until the native call returns.
    let scalars = unsafe { array(scalars, scalar_count)? };
    let descriptors = unsafe { array(blobs, blob_count)? };
    let mut blobs = Vec::new();
    blobs.try_reserve_exact(blob_count).map_err(|_| LIMIT)?;
    for value in descriptors {
        blobs.push(unsafe { buffer::input(value.data, value.length)? });
    }
    Ok(Arguments { scalars, blobs })
}

fn word(value: u64) -> FfiResult<u16> {
    u16::try_from(value).map_err(|_| RANGE)
}
fn size(value: u64) -> FfiResult<usize> {
    usize::try_from(value).map_err(|_| RANGE)
}
fn owned(value: &[u8]) -> FfiResult<Vec<u8>> {
    let mut result = Vec::new();
    result.try_reserve_exact(value.len()).map_err(|_| LIMIT)?;
    result.extend_from_slice(value);
    Ok(result)
}

/// # Safety
/// Nonempty array points to initialized, aligned values in one stable allocation.
unsafe fn array<'a, T>(pointer: *const T, length: usize) -> FfiResult<&'a [T]> {
    let bytes = length.checked_mul(std::mem::size_of::<T>()).ok_or(RANGE)?;
    if bytes > isize::MAX as usize || pointer.addr().checked_add(bytes).is_none() {
        return Err(RANGE);
    }
    if length == 0 {
        return Ok(&[]);
    }
    if pointer.is_null() || !pointer.is_aligned() {
        return Err(ARGUMENT);
    }
    // The FFI caller guarantees allocation, initialization and absence of mutation.
    Ok(unsafe { std::slice::from_raw_parts(pointer, length) })
}

#[unsafe(no_mangle)]
pub(crate) extern "C" fn sigma_py_v1_abi() -> u32 {
    1 << 16
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_call(
    operation: u32,
    scalars: *const u64,
    scalar_count: usize,
    blobs: *const BytesArg,
    blob_count: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The output slot is exclusive; input arrays and every blob stay immutable.
        unsafe {
            buffer::publish(out, || {
                let arguments = arguments(scalars, scalar_count, blobs, blob_count)?;
                let mut response = match operation {
                    1..=17 => codecs::execute(operation, &arguments),
                    100 | 101 => values::execute(operation, &arguments),
                    200..=210 => derivations::execute(operation, &arguments),
                    300 | 301 => values::metadata(operation, &arguments),
                    _ => Err(ARGUMENT),
                }?;
                response.operation = operation;
                Ok(response)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_info(
    response: *const Response,
    operation: *mut u32,
    scalars: *mut usize,
    blobs: *mut usize,
) -> Status {
    status::boundary(|| {
        // All valid outputs clear before propagating a different invalid output.
        let (operation, scalars, blobs) = unsafe {
            (
                buffer::zero(operation),
                buffer::zero(scalars),
                buffer::zero(blobs),
            )
        };
        let (operation, scalars, blobs) = (operation?, scalars?, blobs?);
        let value = unsafe { buffer::handle(response)? };
        *operation = value.operation;
        *scalars = value.scalars.len();
        *blobs = value.blobs.len();
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_scalar(
    response: *const Response,
    index: usize,
    value: *mut u64,
) -> Status {
    status::boundary(|| {
        // The immutable response remains owned by the caller through this query.
        let value = unsafe { buffer::zero(value)? };
        *value = *unsafe { buffer::handle(response)? }
            .scalars
            .get(index)
            .ok_or(RANGE)?;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_copy(
    response: *const Response,
    index: usize,
    destination: *mut u8,
    capacity: usize,
    needed: *mut usize,
) -> Status {
    status::boundary(|| {
        // Initialize before handle/index validation; copying never calls the engine.
        unsafe {
            buffer::zero(needed)?;
        }
        let bytes = unsafe { buffer::handle(response)? }
            .blobs
            .get(index)
            .ok_or(RANGE)?;
        unsafe { buffer::copy(bytes, destination, capacity, needed) }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_free(response: *mut Response) {
    // Reclaim unique ownership; null is accepted and no callbacks run.
    unsafe { buffer::free(response) }
}
