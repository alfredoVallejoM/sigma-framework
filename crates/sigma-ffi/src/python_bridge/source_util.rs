//! Metadata projections and private named snapshots for Python compatibility.

use super::{
    Response,
    source_state::{NativeSourceHandle, native_path},
};
use crate::{
    buffer,
    context::{self, CancelHandle},
    status::{self, ARGUMENT, FfiResult, Status},
};
use sigma_core::sources::{file::path_content_digest, spool::NamedFileSnapshot};

pub(crate) struct FileSnapshotHandle(NamedFileSnapshot);

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_source_fingerprint(
    source: *const NativeSourceHandle,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The source is leased for this metadata-only synchronous projection.
        unsafe {
            buffer::publish(out, || {
                let values = buffer::handle(source)?.initial_stat_fingerprint()?;
                Ok(Response::new(
                    Vec::new(),
                    values
                        .into_iter()
                        .map(|value| value.to_string().into_bytes())
                        .collect(),
                ))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_path_content_digest(
    encoding: u32,
    path: *const u8,
    length: usize,
    expected_size: u64,
    outside: i32,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The path bytes remain immutable throughout opening and streaming.
        unsafe {
            buffer::publish(out, || {
                let path = native_path(encoding, buffer::input(path, length)?)?;
                let expected = match outside {
                    -1 => -1,
                    0 => i128::from(expected_size),
                    1 => i128::from(u64::MAX) + 1,
                    _ => return Err(ARGUMENT),
                };
                Ok(Response::blob(
                    path_content_digest(&path, expected)
                        .map_err(status::core)?
                        .to_vec(),
                ))
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_file_snapshot_new(
    encoding: u32,
    path: *const u8,
    length: usize,
    cancellation: *const CancelHandle,
    out: *mut *mut FileSnapshotHandle,
) -> Status {
    status::boundary(|| {
        // Path/cancellation are borrowed for construction; the snapshot is owned.
        unsafe {
            buffer::publish(out, || {
                let path = native_path(encoding, buffer::input(path, length)?)?;
                Ok(FileSnapshotHandle(
                    NamedFileSnapshot::new(&path, context::cancellation(cancellation)?)
                        .map_err(status::core)?,
                ))
            })
        }
    })
}

fn snapshot_path(snapshot: &FileSnapshotHandle) -> FfiResult<Response> {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::OsStrExt;
        Ok(Response::new(
            vec![1],
            vec![super::owned(snapshot.0.path().as_os_str().as_bytes())?],
        ))
    }
    #[cfg(windows)]
    {
        use std::os::windows::ffi::OsStrExt;
        let bytes = snapshot
            .0
            .path()
            .as_os_str()
            .encode_wide()
            .flat_map(u16::to_le_bytes)
            .collect();
        Ok(Response::new(vec![2], vec![bytes]))
    }
    #[cfg(not(any(unix, windows)))]
    {
        let _ = snapshot;
        Err(crate::status::UNSUPPORTED)
    }
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_file_snapshot_path(
    snapshot: *const FileSnapshotHandle,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // This projects the owned path without reopening or reading the file.
        unsafe { buffer::publish(out, || snapshot_path(buffer::handle(snapshot)?)) }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_py_v1_file_snapshot_free(snapshot: *mut FileSnapshotHandle) {
    // Drop removes the named file and its private directory; NULL is accepted.
    unsafe { buffer::free(snapshot) }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        fs,
        path::PathBuf,
        ptr,
        sync::atomic::{AtomicU64, Ordering},
    };

    struct Directory(PathBuf);
    impl Directory {
        fn new() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            loop {
                let path = std::env::temp_dir().join(format!(
                    "sigma-source-util-{}-{}",
                    std::process::id(),
                    NEXT.fetch_add(1, Ordering::Relaxed)
                ));
                match fs::create_dir(&path) {
                    Ok(()) => return Self(path),
                    Err(error) if error.kind() == std::io::ErrorKind::AlreadyExists => continue,
                    Err(error) => panic!("create test directory: {error}"),
                }
            }
        }
    }
    impl Drop for Directory {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[cfg(unix)]
    #[test]
    fn snapshot_path_is_owned_independent_and_removed_once() {
        use std::os::unix::ffi::OsStrExt;
        let directory = Directory::new();
        let input = directory.0.join("input.bin");
        fs::write(&input, b"before").unwrap();
        let path = input.as_os_str().as_bytes();
        // The path and handles remain live until each explicit free.
        unsafe {
            let mut snapshot = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_file_snapshot_new(
                    1,
                    path.as_ptr(),
                    path.len(),
                    ptr::null(),
                    &mut snapshot
                ),
                status::OK
            );
            let mut out = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_file_snapshot_path(snapshot, &mut out),
                status::OK
            );
            let response = Box::from_raw(out);
            let captured = native_path(response.scalars[0] as u32, &response.blobs[0]).unwrap();
            fs::write(&input, b"after!").unwrap();
            assert_eq!(fs::read(&captured).unwrap(), b"before");
            assert!(captured.parent().unwrap().is_dir());
            sigma_py_v1_file_snapshot_free(snapshot);
            assert!(!captured.exists());
            assert!(!captured.parent().unwrap().exists());
            sigma_py_v1_file_snapshot_free(ptr::null_mut());
        }
    }

    #[cfg(unix)]
    #[test]
    fn initial_fingerprint_is_frozen_without_reopening_original_path() {
        use super::super::source_state::{sigma_py_v1_source_file, sigma_py_v1_source_free};
        use std::os::unix::{ffi::OsStrExt, fs::MetadataExt};
        let directory = Directory::new();
        let input = directory.0.join("metadata.bin");
        for kind in [2, 3] {
            fs::write(&input, b"abc").unwrap();
            let metadata = input.metadata().unwrap();
            let expected = [
                i128::from(metadata.dev()),
                i128::from(metadata.ino()),
                i128::from(metadata.len()),
                i128::from(metadata.mtime()) * 1_000_000_000 + i128::from(metadata.mtime_nsec()),
                i128::from(metadata.ctime()) * 1_000_000_000 + i128::from(metadata.ctime_nsec()),
            ]
            .into_iter()
            .map(|value| value.to_string().into_bytes())
            .collect::<Vec<_>>();
            let path = input.as_os_str().as_bytes();
            // Metadata queries only borrow this source until explicit free.
            unsafe {
                let mut source = ptr::null_mut();
                assert_eq!(
                    sigma_py_v1_source_file(kind, 1, path.as_ptr(), path.len(), &mut source),
                    status::OK
                );
                fs::remove_file(&input).unwrap();
                let mut out = ptr::null_mut();
                assert_eq!(sigma_py_v1_source_fingerprint(source, &mut out), status::OK);
                let response = Box::from_raw(out);
                assert!(response.scalars.is_empty());
                assert_eq!(response.blobs, expected);
                sigma_py_v1_source_free(source);
            }
        }
    }

    #[cfg(unix)]
    #[test]
    fn operational_path_digest_checks_length_and_preserves_io_category() {
        use sigma_core::instrumentation::count_primitives;
        use std::os::unix::ffi::OsStrExt;
        let directory = Directory::new();
        let input = directory.0.join("digest.bin");
        fs::write(&input, b"abc").unwrap();
        let path = input.as_os_str().as_bytes();
        let counts = count_primitives();
        // The borrowed path is stable; each response is independently owned.
        unsafe {
            let mut out = ptr::null_mut();
            assert_eq!(
                sigma_py_v1_path_content_digest(1, path.as_ptr(), path.len(), 3, 0, &mut out),
                status::OK
            );
            let response = Box::from_raw(out);
            assert_eq!(
                response.blobs[0],
                [
                    0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea, 0x41, 0x41, 0x40, 0xde, 0x5d,
                    0xae, 0x22, 0x23, 0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17, 0x7a, 0x9c, 0xb4, 0x10,
                    0xff, 0x61, 0xf2, 0x00, 0x15, 0xad
                ]
            );
            for (size, outside) in [(2, 0), (4, 0), (0, -1), (0, 1)] {
                out = ptr::dangling_mut();
                assert_eq!(
                    sigma_py_v1_path_content_digest(
                        1,
                        path.as_ptr(),
                        path.len(),
                        size,
                        outside,
                        &mut out
                    ),
                    status::CHANGED
                );
                assert!(out.is_null());
            }
            fs::remove_file(&input).unwrap();
            assert_eq!(
                sigma_py_v1_path_content_digest(1, path.as_ptr(), path.len(), 3, 0, &mut out),
                status::IO
            );
            assert!(out.is_null());
        }
        assert!(counts.counts().is_empty());
        assert!(counts.physical_counts().is_empty());
    }
}
