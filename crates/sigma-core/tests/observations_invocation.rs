use std::panic::{AssertUnwindSafe, catch_unwind};

use sigma_core::{
    backends::{DeepBranchTask, ThreadDeepBranchBackend, execute_deep_tasks},
    crypto::{HashAccumulator, ShakeReader, hash_bytes},
    instrumentation::{
        CaptureScope, CounterScope, capture_active, capture_oracle_inputs, count_primitives,
        counters_active, with_observers, without_compatibility,
    },
    spec::ids::{AlgorithmId, DomainId},
};

fn hash() {
    hash_bytes(AlgorithmId::Sha512, DomainId::InitFrame, b"observer input").unwrap();
}

fn calls(scope: &CounterScope) -> u64 {
    scope.counts().iter().map(|row| row.calls).sum()
}

#[test]
fn detached_scopes_install_only_for_the_call_and_none_masks_outer_scopes() {
    let outer = count_primitives();
    let outer_capture = capture_oracle_inputs(4096);
    let inner = CounterScope::detached();
    let inner_capture = CaptureScope::detached(4096);
    hash();
    with_observers(Some(&inner), Some(&inner_capture), || {
        hash();
        with_observers(None, None, || {
            assert!(!counters_active());
            assert!(!capture_active());
            hash();
        });
        hash();
    });
    hash();
    assert_eq!(calls(&outer), 2);
    assert_eq!(calls(&inner), 2);
    assert_eq!(outer_capture.records().len(), 2);
    assert_eq!(inner_capture.records().len(), 2);
    drop(outer_capture);
    drop(outer);
    assert!(!counters_active());
    assert!(!capture_active());
    hash();
    assert_eq!(calls(&inner), 2);
}

#[test]
fn scope_restoration_survives_unwind_and_dropping_an_outer_scope_while_masked() {
    let outer = count_primitives();
    let inner = CounterScope::detached();
    assert!(
        catch_unwind(AssertUnwindSafe(|| with_observers(
            Some(&inner),
            None,
            || {
                hash();
                panic!("injected unwind");
            }
        )))
        .is_err()
    );
    hash();
    assert_eq!(calls(&outer), 1);
    assert_eq!(calls(&inner), 1);
    with_observers(None, None, || drop(outer));
    assert!(!counters_active());
    assert!(!capture_active());
    let escaped = with_observers(None, None, count_primitives);
    assert!(!counters_active());
    assert_eq!(calls(&escaped), 0);
    drop(escaped);
}

#[test]
fn suppression_preserves_actual_provider_ledger_and_restores_after_nested_unwind() {
    let counter = CounterScope::detached();
    let capture = CaptureScope::detached(4096);
    with_observers(Some(&counter), Some(&capture), || {
        hash();
        without_compatibility(|| {
            assert!(counters_active());
            assert!(!capture_active());
            hash();
            assert!(
                catch_unwind(|| without_compatibility(|| {
                    hash();
                    panic!("injected suppression unwind");
                }))
                .is_err()
            );
            hash();
        });
        hash();
    });
    assert_eq!(calls(&counter), 2);
    assert_eq!(
        counter
            .physical_counts()
            .iter()
            .map(|row| row.calls)
            .sum::<u64>(),
        5
    );
    assert_eq!(capture.records().len(), 2);
    assert!(!counters_active());
    assert!(!capture_active());
}

#[test]
fn suppression_filters_worker_compatibility_but_retains_worker_physical_counts() {
    let counter = CounterScope::detached();
    let capture = CaptureScope::detached(0);
    let tasks = (0..4)
        .map(|position| {
            DeepBranchTask::new(
                position,
                AlgorithmId::Sha512,
                b"native task".to_vec(),
                DomainId::DeepBranchFrame,
            )
            .unwrap()
        })
        .collect::<Vec<_>>();
    with_observers(Some(&counter), Some(&capture), || {
        without_compatibility(|| {
            execute_deep_tasks(&ThreadDeepBranchBackend::new(2).unwrap(), &tasks).unwrap();
        })
    });
    assert_eq!(calls(&counter), 0);
    assert_eq!(
        counter
            .physical_counts()
            .iter()
            .map(|row| row.calls)
            .sum::<u64>(),
        4
    );
    assert!(capture.records().is_empty());
    assert_eq!(capture.retained_bytes(), 0);
}

#[test]
fn accumulator_and_shake_cursor_retain_owner_between_calls_without_persistent_tls() {
    let counter = CounterScope::detached();
    let capture = CaptureScope::detached(4096);
    let mut accumulator = with_observers(Some(&counter), Some(&capture), || {
        HashAccumulator::new(AlgorithmId::Sha512, DomainId::InitFrame).unwrap()
    });
    let mut reader = with_observers(Some(&counter), Some(&capture), || {
        ShakeReader::new(DomainId::LayoutInit, b"seed").unwrap()
    });
    assert_eq!(capture.retained_bytes(), 24);
    assert!(!capture_active());
    with_observers(Some(&counter), Some(&capture), || {
        accumulator.update(b"abc").unwrap()
    });
    let digest = with_observers(Some(&counter), Some(&capture), || {
        accumulator.digest().unwrap()
    });
    assert_eq!(
        digest,
        hash_bytes(AlgorithmId::Sha512, DomainId::InitFrame, b"abc").unwrap()
    );
    let first = with_observers(Some(&counter), Some(&capture), || reader.read(63).unwrap());
    let second = with_observers(Some(&counter), Some(&capture), || reader.read(2).unwrap());
    let mut reference = ShakeReader::new(DomainId::LayoutInit, b"seed").unwrap();
    assert_eq!([first, second].concat(), reference.read(65).unwrap());
    assert_eq!(calls(&counter), 3);
    assert_eq!(capture.records().len(), 3);
    assert_eq!(capture.retained_bytes(), 55);
    drop(reader);
    assert_eq!(capture.retained_bytes(), 41);
    assert!(!counters_active());
    assert!(!capture_active());
}
