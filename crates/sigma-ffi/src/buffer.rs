use crate::status::{ARGUMENT, BUFFER, FfiResult, RANGE};

/// # Safety
/// Nonempty input points to stable initialized bytes in one allocation for `'a`.
pub unsafe fn input<'a>(pointer: *const u8, length: usize) -> FfiResult<&'a [u8]> {
    if length > isize::MAX as usize || pointer.addr().checked_add(length).is_none() {
        return Err(RANGE);
    }
    if length == 0 {
        return Ok(&[]);
    }
    if pointer.is_null() {
        return Err(ARGUMENT);
    }
    // The FFI caller owns the allocation; its lifetime and exclusivity are the contract.
    Ok(unsafe { std::slice::from_raw_parts(pointer, length) })
}

/// # Safety
/// The pointer is a valid exclusive output or handle of the indicated type.
pub unsafe fn output<'a, T>(pointer: *mut T) -> FfiResult<&'a mut T> {
    if pointer.is_null() || !pointer.is_aligned() {
        return Err(ARGUMENT);
    }
    // Null and alignment are checked; validity and exclusive access belong to the caller.
    Ok(unsafe { &mut *pointer })
}

/// # Safety
/// The pointer denotes a live handle with shared access for the returned lifetime.
pub unsafe fn handle<'a, T>(pointer: *const T) -> FfiResult<&'a T> {
    if pointer.is_null() || !pointer.is_aligned() {
        return Err(ARGUMENT);
    }
    // The FFI caller guarantees a live allocation and absence of conflicting mutation.
    Ok(unsafe { &*pointer })
}

/// # Safety
/// Nonnull pointers were returned by this library and have not already been freed.
pub unsafe fn free<T>(pointer: *mut T) {
    if !pointer.is_null() {
        let _ = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            // Ownership is transferred back exactly once by the caller.
            drop(unsafe { Box::from_raw(pointer) });
        }));
    }
}

/// # Safety
/// The mandatory output is exclusive and disjoint from all inputs used by build.
pub unsafe fn publish<T>(out: *mut *mut T, build: impl FnOnce() -> FfiResult<T>) -> FfiResult<()> {
    // Validate and clear the caller's slot before any allocation or callback.
    let out = unsafe { output(out)? };
    *out = std::ptr::null_mut();
    let value = build()?;
    *out = Box::into_raw(Box::new(value));
    Ok(())
}

/// # Safety
/// The scalar output is a valid exclusive allocation of T.
pub unsafe fn zero<'a, T: Default>(pointer: *mut T) -> FfiResult<&'a mut T> {
    // The exported caller supplies its mandatory scalar allocation.
    let value = unsafe { output(pointer)? };
    *value = T::default();
    Ok(value)
}

/// # Safety
/// `needed` is exclusive and valid; nonnull destination owns `capacity` writable
/// bytes, disjoint from the source and all scalar outputs.
pub unsafe fn copy(
    bytes: &[u8],
    destination: *mut u8,
    capacity: usize,
    needed: *mut usize,
) -> FfiResult<()> {
    // The caller supplies the mandatory aligned scalar output.
    let needed = unsafe { output(needed)? };
    *needed = 0;
    if capacity > isize::MAX as usize || destination.addr().checked_add(capacity).is_none() {
        return Err(RANGE);
    }
    if destination.is_null() {
        if capacity != 0 {
            return Err(ARGUMENT);
        }
        *needed = bytes.len();
        return Ok(());
    }
    *needed = bytes.len();
    if capacity < bytes.len() {
        return Err(BUFFER);
    }
    if !bytes.is_empty() {
        // Capacity and numeric range are checked; caller guarantees allocation and no overlap.
        unsafe {
            std::ptr::copy_nonoverlapping(bytes.as_ptr(), destination, bytes.len());
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn query_short_buffer_and_exact_copy_preserve_the_contract() {
        let mut needed = 99;
        let mut destination = [0xa5; 6];
        // All pointers refer to disjoint live allocations for the entire calls.
        unsafe {
            assert!(copy(b"abc", std::ptr::null_mut(), 0, &mut needed).is_ok());
            assert_eq!(needed, 3);
            assert_eq!(
                copy(b"abc", destination.as_mut_ptr(), 2, &mut needed),
                Err(BUFFER)
            );
            assert_eq!(destination, [0xa5; 6]);
            assert_eq!(needed, 3);
            assert!(copy(b"abc", destination.as_mut_ptr(), 6, &mut needed).is_ok());
            assert_eq!(&destination, b"abc\xa5\xa5\xa5");
            assert_eq!(
                copy(b"abc", std::ptr::null_mut(), 1, &mut needed),
                Err(ARGUMENT)
            );
            assert_eq!(needed, 0);
            assert!(input(std::ptr::null(), 0).unwrap().is_empty());
            assert_eq!(input(std::ptr::null(), 1), Err(ARGUMENT));
            assert_eq!(input(std::ptr::null(), usize::MAX), Err(RANGE));
        }
    }
}
