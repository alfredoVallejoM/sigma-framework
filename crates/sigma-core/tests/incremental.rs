use sigma_core::{
    Context, Error, Suite,
    outputs::digest::digest_from_evaluation,
    rounds::{control::CancellationToken, evaluate::evaluate_bytes},
    sources::{CanonicalSource, Hasher, IncrementalSpoolSource, SourcePolicy},
};

fn context(suite: Suite) -> Context {
    Context::for_suite(suite, b"", b"", b"").unwrap()
}

fn digest(context: &Context, bytes: &[u8]) -> sigma_core::outputs::digest::Digest {
    digest_from_evaluation(&evaluate_bytes(context, bytes, None, None, false).unwrap()).unwrap()
}

#[test]
fn checkpoints_are_repeatable_prefixes_and_finalization_consumes_once() {
    for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
        let context = context(suite);
        let mut hasher = Hasher::new(
            context.clone(),
            None,
            SourcePolicy {
                max_memory_bytes: 2,
                max_spool_bytes: 4,
                ..SourcePolicy::default()
            },
        )
        .unwrap();
        assert_eq!(hasher.offset().unwrap(), 0);
        let empty = hasher.checkpoint(None).unwrap();
        assert!(empty.provisional());
        assert_eq!(empty.offset(), 0);
        assert_eq!(empty.digest(), &digest(&context, b""));
        hasher.update(b"ab").unwrap();
        assert!(!hasher.rolled_to_disk().unwrap());
        let first = hasher.checkpoint(None).unwrap();
        assert_eq!(first, hasher.checkpoint(None).unwrap());
        assert_eq!(first.offset(), 2);
        assert_eq!(first.digest(), &digest(&context, b"ab"));
        hasher.update(b"\0c").unwrap();
        assert!(hasher.rolled_to_disk().unwrap());
        assert!(matches!(hasher.update(b"x"), Err(Error::LimitExceeded(_))));
        assert_eq!(hasher.offset().unwrap(), 4);
        assert_eq!(hasher.finalize(None).unwrap(), digest(&context, b"ab\0c"));
        assert!(matches!(hasher.finalize(None), Err(Error::InvalidState(_))));
        assert!(matches!(
            hasher.checkpoint(None),
            Err(Error::InvalidState(_))
        ));
        assert!(matches!(hasher.update(b""), Err(Error::InvalidState(_))));
        assert!(matches!(hasher.offset(), Err(Error::InvalidState(_))));
        assert!(matches!(
            hasher.rolled_to_disk(),
            Err(Error::InvalidState(_))
        ));
        hasher.close();
        hasher.close();
    }
}

#[test]
fn checkpoint_cancellation_preserves_state_and_finalize_cancellation_consumes() {
    let context = context(Suite::Deep);
    let mut hasher = Hasher::new(context.clone(), None, SourcePolicy::default()).unwrap();
    hasher.update(b"prefix").unwrap();
    let cancel = CancellationToken::new();
    cancel.cancel();
    assert!(matches!(
        hasher.checkpoint(Some(&cancel)),
        Err(Error::Cancelled)
    ));
    assert_eq!(hasher.offset().unwrap(), 6);
    assert_eq!(
        hasher.checkpoint(None).unwrap().digest(),
        &digest(&context, b"prefix")
    );
    hasher.update(b"x").unwrap();
    assert!(matches!(
        hasher.finalize(Some(&cancel)),
        Err(Error::Cancelled)
    ));
    assert!(matches!(hasher.finalize(None), Err(Error::InvalidState(_))));
    assert!(matches!(hasher.update(b"x"), Err(Error::InvalidState(_))));
}

#[test]
fn incremental_policies_and_source_states_match_the_frozen_contract() {
    let invalid = SourcePolicy {
        max_memory_bytes: 5,
        max_spool_bytes: 4,
        ..SourcePolicy::default()
    };
    assert!(matches!(
        IncrementalSpoolSource::new(invalid),
        Err(Error::InvalidInput(_))
    ));
    assert!(matches!(
        IncrementalSpoolSource::new(SourcePolicy {
            max_memory_bytes: 0,
            ..SourcePolicy::default()
        }),
        Err(Error::InvalidInput(_))
    ));
    let mut source = IncrementalSpoolSource::new(SourcePolicy {
        max_spool_bytes: 0,
        ..SourcePolicy::default()
    })
    .unwrap();
    assert!(matches!(source.byte_length(), Err(Error::InvalidState(_))));
    source.update(b"").unwrap();
    assert!(matches!(source.update(b"x"), Err(Error::LimitExceeded(_))));
    assert_eq!(source.current_length().unwrap(), 0);
    source.finalize().unwrap();
    assert_eq!(source.byte_length().unwrap(), 0);
    assert!(source.iter_chunks(1).unwrap().next().is_none());
    assert!(matches!(source.update(b""), Err(Error::InvalidState(_))));
    assert!(matches!(source.finalize(), Err(Error::InvalidState(_))));
    source.close();
    source.close();
    assert!(matches!(
        source.current_length(),
        Err(Error::SourceClosed(_))
    ));
    assert!(matches!(source.snapshot(), Err(Error::SourceClosed(_))));
}

#[test]
fn rollover_io_failure_poisoning_prevents_truncated_finalization() {
    let directory = tempfile::tempdir().unwrap();
    let mut source = IncrementalSpoolSource::new(SourcePolicy {
        max_memory_bytes: 2,
        max_spool_bytes: 5,
        temp_dir: Some(directory.path().join("missing")),
        ..SourcePolicy::default()
    })
    .unwrap();
    source.update(b"ab").unwrap();
    assert!(matches!(source.update(b"c"), Err(Error::Io(_))));
    assert!(matches!(
        source.current_length(),
        Err(Error::InvalidState(_))
    ));
    assert!(matches!(source.finalize(), Err(Error::InvalidState(_))));
    assert!(matches!(source.snapshot(), Err(Error::InvalidState(_))));
    source.close();
}

#[test]
fn evaluation_variants_return_trace_without_a_second_finalize() {
    let context = context(Suite::Wide);
    let mut hasher = Hasher::new(context.clone(), None, SourcePolicy::default()).unwrap();
    hasher.update(b"ab").unwrap();
    let (offset, prefix) = hasher.checkpoint_evaluation(None, true).unwrap();
    assert_eq!(offset, 2);
    assert!(prefix.trace().is_some());
    hasher.update(b"c").unwrap();
    let final_value = hasher.finalize_evaluation(None, true).unwrap();
    assert!(final_value.trace().is_some());
    assert_eq!(
        digest_from_evaluation(&final_value).unwrap(),
        digest(&context, b"abc")
    );
    assert!(matches!(
        hasher.finalize_evaluation(None, true),
        Err(Error::InvalidState(_))
    ));
}

struct CancellingBackend {
    token: CancellationToken,
}
impl sigma_core::backends::DeepBranchBackend for CancellingBackend {
    fn name(&self) -> &str {
        "cancellation-regression"
    }
    fn execute(
        &self,
        tasks: &[sigma_core::backends::DeepBranchTask],
    ) -> sigma_core::Result<Vec<sigma_core::backends::DeepBranchResult>> {
        self.token.cancel();
        sigma_core::backends::DeepBranchBackend::execute(
            &sigma_core::backends::SERIAL_DEEP_BRANCH_BACKEND,
            tasks,
        )
    }
}

#[test]
fn cancellation_inside_checkpoint_releases_copy_and_keeps_original_active() {
    let context = context(Suite::Deep);
    let token = CancellationToken::new();
    let backend = std::sync::Arc::new(CancellingBackend {
        token: token.clone(),
    });
    let mut hasher = Hasher::new(
        context.clone(),
        Some(backend),
        SourcePolicy {
            max_memory_bytes: 1,
            ..SourcePolicy::default()
        },
    )
    .unwrap();
    hasher.update(b"prefix").unwrap();
    assert!(matches!(
        hasher.checkpoint(Some(&token)),
        Err(Error::Cancelled)
    ));
    assert_eq!(hasher.offset().unwrap(), 6);
    hasher.update(b"x").unwrap();
    assert_eq!(hasher.finalize(None).unwrap(), digest(&context, b"prefixx"));

    let token = CancellationToken::new();
    let backend = std::sync::Arc::new(CancellingBackend {
        token: token.clone(),
    });
    let mut hasher = Hasher::new(context, Some(backend), SourcePolicy::default()).unwrap();
    hasher.update(b"prefix").unwrap();
    assert!(matches!(
        hasher.finalize(Some(&token)),
        Err(Error::Cancelled)
    ));
    assert!(matches!(hasher.offset(), Err(Error::InvalidState(_))));
}

#[cfg(target_os = "linux")]
fn private_disk_bytes(directory: &std::path::Path) -> u64 {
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
struct ResourceBackend {
    directory: std::path::PathBuf,
    peak: std::sync::Arc<std::sync::atomic::AtomicU64>,
}
#[cfg(target_os = "linux")]
impl sigma_core::backends::DeepBranchBackend for ResourceBackend {
    fn name(&self) -> &str {
        "private-storage-regression"
    }
    fn execute(
        &self,
        tasks: &[sigma_core::backends::DeepBranchTask],
    ) -> sigma_core::Result<Vec<sigma_core::backends::DeepBranchResult>> {
        self.peak.fetch_max(
            private_disk_bytes(&self.directory),
            std::sync::atomic::Ordering::Relaxed,
        );
        sigma_core::backends::DeepBranchBackend::execute(
            &sigma_core::backends::SERIAL_DEEP_BRANCH_BACKEND,
            tasks,
        )
    }
}

#[cfg(target_os = "linux")]
#[test]
fn checkpoint_measures_aggregate_private_disk_and_releases_both_spools() {
    let directory = tempfile::tempdir().unwrap();
    let peak = std::sync::Arc::new(std::sync::atomic::AtomicU64::new(0));
    let backend = std::sync::Arc::new(ResourceBackend {
        directory: directory.path().to_owned(),
        peak: peak.clone(),
    });
    let policy = SourcePolicy {
        max_memory_bytes: 2,
        max_spool_bytes: 8,
        temp_dir: Some(directory.path().to_owned()),
        ..SourcePolicy::default()
    };
    let mut hasher = Hasher::new(context(Suite::Deep), Some(backend), policy).unwrap();
    hasher.update(b"prefix").unwrap();
    assert_eq!(private_disk_bytes(directory.path()), 6);
    hasher.checkpoint(None).unwrap();
    assert_eq!(peak.load(std::sync::atomic::Ordering::Relaxed), 12);
    assert_eq!(private_disk_bytes(directory.path()), 6);
    hasher.finalize(None).unwrap();
    assert_eq!(private_disk_bytes(directory.path()), 0);
    assert_eq!(std::fs::read_dir(directory.path()).unwrap().count(), 0);
}
