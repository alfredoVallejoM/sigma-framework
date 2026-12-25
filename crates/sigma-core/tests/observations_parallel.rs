use std::{cell::RefCell, rc::Rc};

use sigma_core::{
    Context, Error, Suite,
    backends::{
        DeepBranchBackend, DeepBranchTask, SERIAL_DEEP_BRANCH_BACKEND, ThreadDeepBranchBackend,
        execute_deep_tasks,
    },
    instrumentation::{
        Phase, PhaseEvent, PhaseEventKind, PrimitiveCount, capture_oracle_inputs, count_primitives,
        observe_phases, phase,
    },
    rounds::evaluate::evaluate_bytes,
    spec::ids::{AlgorithmId, DomainId},
};

#[test]
fn parallel_counts_and_capture_match_serial_in_position_order() {
    for suite in [Suite::Deep, Suite::DeepVector] {
        let context = Context::for_suite(suite, b"observation conformance", &[], &[]).unwrap();
        let (expected, counts, physical, inputs) = {
            let counter = count_primitives();
            let capture = capture_oracle_inputs(8 << 20);
            let result =
                evaluate_bytes(&context, b"same captured transcript", None, None, false).unwrap();
            (
                result,
                counter.counts(),
                counter.physical_counts(),
                capture.records(),
            )
        };
        let backend = ThreadDeepBranchBackend::new(4).unwrap();
        let counter = count_primitives();
        let capture = capture_oracle_inputs(8 << 20);
        let result = evaluate_bytes(
            &context,
            b"same captured transcript",
            Some(&backend),
            None,
            false,
        )
        .unwrap();
        assert_eq!(result, expected);
        assert_eq!(counter.counts(), counts);
        assert_eq!(counter.physical_counts(), physical);
        assert_eq!(capture.records(), inputs);
    }
}

#[test]
fn aggregate_capture_is_reserved_before_any_parallel_dispatch() {
    let tasks = (0..4)
        .map(|position| {
            DeepBranchTask::new(
                position,
                AlgorithmId::Sha512,
                vec![7; 128],
                DomainId::HistoryDeepBranchFrame,
            )
            .unwrap()
        })
        .collect::<Vec<_>>();
    let backend = ThreadDeepBranchBackend::new(4).unwrap();
    let counter = count_primitives();
    let capture = capture_oracle_inputs(4 * (128 + 10) - 1);
    assert!(matches!(
        execute_deep_tasks(&backend, &tasks),
        Err(Error::LimitExceeded(_))
    ));
    assert_eq!(capture.retained_bytes(), 0);
    assert!(capture.records().is_empty());
    assert!(counter.counts().is_empty());
    assert!(counter.physical_counts().is_empty());
    drop(capture);
    let capture = capture_oracle_inputs(4 * (128 + 10));
    execute_deep_tasks(&backend, &tasks).unwrap();
    assert_eq!(capture.retained_bytes(), 4 * (128 + 10));
    assert_eq!(capture.records().len(), 4);
}

#[test]
fn nested_scopes_errors_and_concurrent_threads_restore_observers() {
    let task = DeepBranchTask::new(
        0,
        AlgorithmId::Sha512,
        vec![1; 16],
        DomainId::HistoryDeepBranchFrame,
    )
    .unwrap();
    let outer = count_primitives();
    let outer_capture = capture_oracle_inputs(26);
    {
        let inner = count_primitives();
        let inner_capture = capture_oracle_inputs(0);
        assert!(
            execute_deep_tasks(
                &ThreadDeepBranchBackend::new(1).unwrap(),
                std::slice::from_ref(&task)
            )
            .is_err()
        );
        assert!(inner.counts().is_empty());
        assert!(inner_capture.records().is_empty());
    }
    std::thread::spawn(|| {
        let counter = count_primitives();
        assert!(counter.counts().is_empty());
        assert!(!sigma_core::instrumentation::capture_active());
    })
    .join()
    .unwrap();
    execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, &[task]).unwrap();
    assert_eq!(outer.counts().iter().map(|item| item.calls).sum::<u64>(), 1);
    assert_eq!(outer_capture.records().len(), 1);
}

#[test]
fn optional_phase_events_are_typed_balanced_and_nested() {
    let events = Rc::new(RefCell::new(Vec::new()));
    let target = events.clone();
    let scope = observe_phases(move |event| target.borrow_mut().push(event));
    {
        let _outer = phase(Phase::Init);
        {
            let _inner = phase(Phase::Layout);
        }
    }
    assert_eq!(
        *events.borrow(),
        vec![
            PhaseEvent {
                phase: Phase::Init,
                kind: PhaseEventKind::Enter
            },
            PhaseEvent {
                phase: Phase::Layout,
                kind: PhaseEventKind::Enter
            },
            PhaseEvent {
                phase: Phase::Layout,
                kind: PhaseEventKind::Exit
            },
            PhaseEvent {
                phase: Phase::Init,
                kind: PhaseEventKind::Exit
            },
        ]
    );
    drop(scope);
    {
        let _inactive = phase(Phase::History);
    }
    assert_eq!(events.borrow().len(), 4);
}

#[test]
fn direct_parallel_execution_preserves_generic_positions_and_returns_unmerged_metadata() {
    let tasks = [7, 2, 7].map(|position| {
        DeepBranchTask::new(
            position,
            AlgorithmId::Sha512,
            vec![position as u8; 20],
            DomainId::HistoryDeepBranchFrame,
        )
        .unwrap()
    });
    let expected = SERIAL_DEEP_BRANCH_BACKEND.execute(&tasks).unwrap();
    let backend = ThreadDeepBranchBackend::new(2).unwrap();
    assert!(backend.execute(&[]).unwrap().is_empty());
    let counter = count_primitives();
    let capture = capture_oracle_inputs(3 * 30);
    let results = backend.execute(&tasks).unwrap();
    for (row, expected) in results.iter().zip(&expected) {
        assert_eq!(row.position(), expected.position());
        assert_eq!(row.value(), expected.value());
        assert_eq!(
            row.primitive_counts(),
            [PrimitiveCount {
                algorithm: AlgorithmId::Sha512,
                domain: DomainId::HistoryDeepBranchFrame,
                calls: 1,
                input_bytes: 30,
                output_bytes: 64
            }]
        );
        assert_eq!(row.physical_counts(), row.primitive_counts());
        assert_eq!(row.oracle_inputs().len(), 1);
        assert_eq!(row.oracle_inputs()[0].algorithm, AlgorithmId::Sha512);
        assert_eq!(&row.oracle_inputs()[0].data[..10], b"SIGMA3DS\x03\x1c");
        assert_eq!(
            &row.oracle_inputs()[0].data[10..],
            &[row.position() as u8; 20]
        );
    }
    assert!(counter.counts().is_empty());
    assert!(counter.physical_counts().is_empty());
    assert!(capture.records().is_empty());
    assert_eq!(capture.retained_bytes(), 0);
    assert!(execute_deep_tasks(&backend, &tasks).is_err());
}
