use std::{
    io::{self, Read, Write},
    path::Path,
};

use sigma_core::{
    Context, Error, Suite,
    outputs::digest::digest_from_evaluation,
    rounds::{control::CancellationToken, evaluate::evaluate_bytes},
    sources::{
        CanonicalSource, FileOptions, MmapFileSource, SourcePolicy, SpoolingStreamSource,
        StableFileSource, digest_file, evaluate_reader,
    },
};

fn collect(source: &dyn CanonicalSource, chunk_size: usize) -> sigma_core::Result<Vec<u8>> {
    let mut result = Vec::new();
    for chunk in source.iter_chunks(chunk_size)? {
        result.extend_from_slice(&chunk?);
    }
    Ok(result)
}

fn context(suite: Suite) -> Context {
    Context::for_suite(suite, b"", b"", b"").unwrap()
}

#[test]
fn file_routes_match_bytes_for_empty_and_multichunk_inputs() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("input");
    for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
        let context = context(suite);
        for data in [Vec::new(), b"ab\0c".to_vec(), vec![0x67; (1 << 20) + 1]] {
            std::fs::write(&path, &data).unwrap();
            let expected = digest_from_evaluation(
                &evaluate_bytes(&context, &data, None, None, false).unwrap(),
            )
            .unwrap();
            for snapshot in [false, true] {
                for use_mmap in [false, true] {
                    let actual = digest_file(
                        &context,
                        &path,
                        FileOptions { snapshot, use_mmap },
                        None,
                        None,
                    )
                    .unwrap();
                    assert_eq!(
                        actual,
                        expected,
                        "{suite:?},{} bytes,{snapshot},{use_mmap}",
                        data.len()
                    );
                }
            }
        }
    }
}

#[test]
fn stable_file_detects_changes_and_mmap_retains_its_private_snapshot() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("input");
    std::fs::write(&path, b"abcdef").unwrap();
    let mut stable = StableFileSource::new(&path).unwrap();
    let mut mapped = MmapFileSource::new(&path).unwrap();
    assert_eq!(collect(&stable, 2).unwrap(), b"abcdef");
    // Replace the pathname, preserving the old inode's contents.
    let replacement = directory.path().join("replacement");
    std::fs::write(&replacement, b"uvwxyz").unwrap();
    std::fs::rename(replacement, &path).unwrap();
    assert!(matches!(collect(&stable, 2), Err(Error::SourceChanged(_))));
    assert_eq!(collect(&mapped, 2).unwrap(), b"abcdef");
    assert_eq!(collect(&mapped, 1).unwrap(), b"abcdef");
    stable.close();
    mapped.close();
    assert!(matches!(stable.byte_length(), Err(Error::SourceClosed(_))));
    assert!(matches!(mapped.iter_chunks(1), Err(Error::SourceClosed(_))));
    stable.close();
    mapped.close();
    assert!(matches!(
        StableFileSource::new(directory.path()),
        Err(Error::InvalidInput(_))
    ));
    assert!(matches!(
        StableFileSource::new(directory.path().join("missing")),
        Err(Error::Io(_))
    ));
}

#[test]
fn stable_file_detects_controlled_mutation_during_a_replay() {
    let directory = tempfile::tempdir().unwrap();
    let path = directory.path().join("input");
    std::fs::write(&path, b"abcdefgh").unwrap();
    let source = StableFileSource::new(&path).unwrap();
    let mut chunks = source.iter_chunks(2).unwrap();
    assert_eq!(chunks.next().unwrap().unwrap().as_ref(), b"ab");
    std::fs::OpenOptions::new()
        .append(true)
        .open(&path)
        .unwrap()
        .write_all(b"x")
        .unwrap();
    assert!(chunks.any(|chunk| matches!(chunk, Err(Error::SourceChanged(_)))));
}

struct PartialReader {
    data: io::Cursor<Vec<u8>>,
    requested: Vec<usize>,
    maximum: usize,
}
impl Read for PartialReader {
    fn read(&mut self, data: &mut [u8]) -> io::Result<usize> {
        self.requested.push(data.len());
        let length = data.len().min(self.maximum);
        self.data.read(&mut data[..length])
    }
}

#[test]
fn reader_spool_clamps_memory_and_enforces_exact_thresholds() {
    for size in [0, 1, 3, 4, 5] {
        let data = vec![0x61; size];
        let policy = SourcePolicy {
            max_memory_bytes: 4,
            max_spool_bytes: 5,
            read_size: 3,
            ..SourcePolicy::default()
        };
        let mut reader = PartialReader {
            data: io::Cursor::new(data.clone()),
            requested: Vec::new(),
            maximum: 2,
        };
        let mut source = SpoolingStreamSource::new(&mut reader, policy).unwrap();
        assert_eq!(source.byte_length().unwrap(), size as u64);
        assert_eq!(source.rolled_to_disk().unwrap(), size > 4);
        assert_eq!(collect(&source, 1).unwrap(), data);
        assert_eq!(collect(&source, 4).unwrap(), data);
        assert!(reader.requested.iter().all(|size| *size == 3));
        assert_eq!(reader.data.position(), size as u64);
        assert!(matches!(source.iter_chunks(0), Err(Error::InvalidInput(_))));
        assert!(matches!(
            source.iter_chunks((1 << 24) + 1),
            Err(Error::InvalidInput(_))
        ));
        source.close();
        source.close();
        assert!(source.closed());
        assert!(matches!(source.byte_length(), Err(Error::SourceClosed(_))));
    }
    let clamped = SourcePolicy {
        max_memory_bytes: 5,
        max_spool_bytes: 4,
        ..SourcePolicy::default()
    };
    let source = SpoolingStreamSource::new(&mut &b"abcd"[..], clamped).unwrap();
    assert!(!source.rolled_to_disk().unwrap());
    let zero = SourcePolicy {
        max_spool_bytes: 0,
        ..SourcePolicy::default()
    };
    assert_eq!(
        SpoolingStreamSource::new(&mut &b""[..], zero.clone())
            .unwrap()
            .byte_length()
            .unwrap(),
        0
    );
    assert!(matches!(
        SpoolingStreamSource::new(&mut &b"x"[..], zero),
        Err(Error::LimitExceeded(_))
    ));
    assert!(matches!(
        SpoolingStreamSource::new(
            &mut &b"abcdef"[..],
            SourcePolicy {
                max_spool_bytes: 5,
                ..SourcePolicy::default()
            }
        ),
        Err(Error::LimitExceeded(_))
    ));
    for policy in [
        SourcePolicy {
            max_memory_bytes: 0,
            ..SourcePolicy::default()
        },
        SourcePolicy {
            read_size: 0,
            ..SourcePolicy::default()
        },
        SourcePolicy {
            read_size: (1 << 24) + 1,
            ..SourcePolicy::default()
        },
    ] {
        assert!(matches!(
            SpoolingStreamSource::new(&mut &b""[..], policy),
            Err(Error::InvalidInput(_))
        ));
    }
}

struct Oversized;
impl Read for Oversized {
    fn read(&mut self, data: &mut [u8]) -> io::Result<usize> {
        Ok(data.len() + 1)
    }
}
struct Failing;
impl Read for Failing {
    fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::other("sentinel I/O"))
    }
}
struct InterruptedReader;
impl Read for InterruptedReader {
    fn read(&mut self, _: &mut [u8]) -> io::Result<usize> {
        Err(io::Error::from(io::ErrorKind::Interrupted))
    }
}
struct Cancelling {
    token: CancellationToken,
    fail: bool,
    calls: usize,
}
impl Read for Cancelling {
    fn read(&mut self, data: &mut [u8]) -> io::Result<usize> {
        self.calls += 1;
        self.token.cancel();
        if self.fail {
            Err(io::Error::other("sentinel I/O"))
        } else {
            data[0] = 7;
            Ok(1)
        }
    }
}

#[test]
fn reader_errors_and_cancellation_remain_distinct_and_borrowed() {
    let context = context(Suite::Wide);
    assert!(
        matches!(evaluate_reader(&context, &mut InterruptedReader, SourcePolicy::default(), None, None, false), Err(Error::Io(error)) if error.kind() == io::ErrorKind::Interrupted)
    );
    assert!(matches!(
        SpoolingStreamSource::new(&mut Oversized, SourcePolicy::default()),
        Err(Error::LimitExceeded(_))
    ));
    assert!(matches!(
        evaluate_reader(
            &context,
            &mut Failing,
            SourcePolicy::default(),
            None,
            None,
            false
        ),
        Err(Error::Io(_))
    ));
    let token = CancellationToken::new();
    let mut reader = Cancelling {
        token: token.clone(),
        fail: false,
        calls: 0,
    };
    assert!(matches!(
        evaluate_reader(
            &context,
            &mut reader,
            SourcePolicy::default(),
            None,
            Some(&token),
            false
        ),
        Err(Error::Cancelled)
    ));
    assert_eq!(reader.calls, 1);
    assert!(matches!(
        evaluate_reader(
            &context,
            &mut reader,
            SourcePolicy::default(),
            None,
            Some(&token),
            false
        ),
        Err(Error::Cancelled)
    ));
    assert_eq!(reader.calls, 1);
    let token = CancellationToken::new();
    let mut reader = Cancelling {
        token: token.clone(),
        fail: true,
        calls: 0,
    };
    assert!(matches!(
        evaluate_reader(
            &context,
            &mut reader,
            SourcePolicy::default(),
            None,
            Some(&token),
            false
        ),
        Err(Error::Io(_))
    ));
    let mut reader = io::Cursor::new(b"ab\0c".to_vec());
    let evaluation = evaluate_reader(
        &context,
        &mut reader,
        SourcePolicy::default(),
        None,
        None,
        false,
    )
    .unwrap();
    assert_eq!(
        digest_from_evaluation(&evaluation).unwrap(),
        digest_from_evaluation(&evaluate_bytes(&context, b"ab\0c", None, None, false).unwrap())
            .unwrap()
    );
    reader.set_position(0);
    assert_eq!(reader.read(&mut [0; 1]).unwrap(), 1);
    let token = CancellationToken::new();
    token.cancel();
    assert!(matches!(
        digest_file(
            &context,
            Path::new("nonexistent-sentinel"),
            FileOptions::default(),
            None,
            Some(&token)
        ),
        Err(Error::Cancelled)
    ));
}

#[test]
fn replay_leases_fail_without_panicking_and_cleanup_on_error() {
    let directory = tempfile::tempdir().unwrap();
    let policy = SourcePolicy {
        max_memory_bytes: 1,
        max_spool_bytes: 4,
        temp_dir: Some(directory.path().to_owned()),
        ..SourcePolicy::default()
    };
    let mut source = SpoolingStreamSource::new(&mut &b"abcd"[..], policy.clone()).unwrap();
    let chunks = source.iter_chunks(2).unwrap();
    assert_eq!(source.byte_length().unwrap(), 4);
    assert!(matches!(source.iter_chunks(2), Err(Error::InvalidState(_))));
    drop(chunks);
    assert_eq!(collect(&source, 2).unwrap(), b"abcd");
    source.close();
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 0);
    assert!(matches!(
        SpoolingStreamSource::new(&mut &b"abcde"[..], policy),
        Err(Error::LimitExceeded(_))
    ));
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 0);
}

#[test]
fn shared_cursor_spool_replays_share_the_original_seek_cursor() {
    use sigma_core::sources::IncrementalSpoolSource;
    for max_memory_bytes in [1, 64] {
        let policy = SourcePolicy {
            max_memory_bytes,
            ..SourcePolicy::default()
        };
        let source = SpoolingStreamSource::new(&mut &b"abcdef"[..], policy.clone()).unwrap();
        let mut first = source.shared_cursor_chunks(2).unwrap();
        assert_eq!(first.next().unwrap().unwrap().as_ref(), b"ab");
        assert_eq!(
            collect(&source.shared_cursor_replay(), 3).unwrap(),
            b"abcdef"
        );
        assert!(matches!(first.next(), Some(Err(Error::SourceChanged(_)))));
        assert!(first.next().is_none());

        let mut first = source.shared_cursor_chunks(2).unwrap();
        for expected in [b"ab", b"cd", b"ef"] {
            assert_eq!(first.next().unwrap().unwrap().as_ref(), expected);
        }
        let mut second = source.shared_cursor_chunks(2).unwrap();
        assert_eq!(second.next().unwrap().unwrap().as_ref(), b"ab");
        assert_eq!(first.next().unwrap().unwrap().as_ref(), b"cd");
        assert_eq!(first.next().unwrap().unwrap().as_ref(), b"ef");
        assert!(matches!(first.next(), Some(Err(Error::SourceChanged(_)))));
        drop(first);
        drop(second);

        let mut source = IncrementalSpoolSource::new(policy).unwrap();
        source.update(b"abcdef").unwrap();
        source.finalize().unwrap();
        let mut first = source.shared_cursor_chunks(2).unwrap();
        assert_eq!(first.next().unwrap().unwrap().as_ref(), b"ab");
        let snapshot = source.shared_cursor_snapshot().unwrap();
        assert_eq!(collect(&snapshot, 3).unwrap(), b"abcdef");
        assert!(matches!(first.next(), Some(Err(Error::SourceChanged(_)))));
        assert!(first.next().is_none());
    }
}

#[cfg(target_os = "linux")]
fn private_disk_bytes(directory: &Path) -> u64 {
    std::fs::read_dir("/proc/self/fd")
        .unwrap()
        .filter_map(|entry| {
            let path = entry.ok()?.path();
            let destination = std::fs::read_link(&path).ok()?;
            if destination.starts_with(directory) {
                Some(std::fs::metadata(path).ok()?.len())
            } else {
                None
            }
        })
        .sum()
}

#[cfg(target_os = "linux")]
struct SnapshotResourceBackend {
    directory: std::path::PathBuf,
    peak: std::sync::Arc<std::sync::atomic::AtomicU64>,
    cancellation: Option<CancellationToken>,
}

#[cfg(target_os = "linux")]
impl sigma_core::backends::DeepBranchBackend for SnapshotResourceBackend {
    fn name(&self) -> &str {
        "snapshot-resource-regression"
    }
    fn execute(
        &self,
        tasks: &[sigma_core::backends::DeepBranchTask],
    ) -> sigma_core::Result<Vec<sigma_core::backends::DeepBranchResult>> {
        self.peak.fetch_max(
            private_disk_bytes(&self.directory),
            std::sync::atomic::Ordering::Relaxed,
        );
        if let Some(token) = &self.cancellation {
            token.cancel();
        }
        sigma_core::backends::DeepBranchBackend::execute(
            &sigma_core::backends::SERIAL_DEEP_BRANCH_BACKEND,
            tasks,
        )
    }
}

#[cfg(target_os = "linux")]
#[test]
fn file_snapshot_mmap_measures_aggregate_disk_and_cleans_success_and_cancellation() {
    const CHILD_DIRECTORY: &str = "SIGMA_SOURCE_RESOURCE_CHILD_DIRECTORY";
    if let Some(directory) = std::env::var_os(CHILD_DIRECTORY) {
        use std::sync::{
            Arc,
            atomic::{AtomicU64, Ordering},
        };
        let directory = std::path::PathBuf::from(directory);
        let mut input = tempfile::NamedTempFile::new_in(&directory).unwrap();
        input.write_all(&[0x67; 4097]).unwrap();
        // Keep only an owned pathname, so the input descriptor does not inflate
        // measurements of the two simultaneously live private snapshots.
        let path = input.into_temp_path();
        let context = context(Suite::Deep);
        let options = FileOptions {
            snapshot: true,
            use_mmap: true,
        };
        for cancel_during_backend in [false, true] {
            let peak = Arc::new(AtomicU64::new(0));
            let token = CancellationToken::new();
            let backend = SnapshotResourceBackend {
                directory: directory.clone(),
                peak: peak.clone(),
                cancellation: cancel_during_backend.then(|| token.clone()),
            };
            let result = digest_file(&context, &path, options, Some(&backend), Some(&token));
            if cancel_during_backend {
                assert!(matches!(result, Err(Error::Cancelled)));
            } else {
                assert!(result.is_ok());
            }
            assert_eq!(peak.load(Ordering::Relaxed), 2 * 4097);
            assert_eq!(private_disk_bytes(&directory), 0);
        }
        return;
    }
    // Set TMPDIR only in a fresh child. This neither changes a process-global
    // environment variable during concurrent tests nor requires unsafe code.
    let directory = tempfile::tempdir().unwrap();
    let result = std::process::Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "file_snapshot_mmap_measures_aggregate_disk_and_cleans_success_and_cancellation",
        ])
        .env("TMPDIR", directory.path())
        .env(CHILD_DIRECTORY, directory.path())
        .output()
        .unwrap();
    assert!(
        result.status.success(),
        "{}\n{}",
        String::from_utf8_lossy(&result.stdout),
        String::from_utf8_lossy(&result.stderr)
    );
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 0);
}
