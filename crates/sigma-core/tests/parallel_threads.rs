use sigma_core::{
    Context, Error, Suite,
    backends::{
        DeepBranchBackend, DeepBranchResult, DeepBranchTask, SERIAL_DEEP_BRANCH_BACKEND,
        ThreadDeepBranchBackend, execute_deep_tasks,
    },
    rounds::{control::CancellationToken, evaluate::evaluate_bytes},
    spec::ids::{AlgorithmId, DomainId},
};

#[test]
fn native_threads_match_all_retained_serial_values() {
    for suite in [Suite::Deep, Suite::DeepVector] {
        let context = Context::for_suite(suite, b"native parallel conformance", &[], &[]).unwrap();
        let expected = evaluate_bytes(
            &context,
            b"same source, fresh pool per evaluation",
            None,
            None,
            true,
        )
        .unwrap();
        for workers in [0, 1, 2, 4, 64] {
            let backend = ThreadDeepBranchBackend::new(workers).unwrap();
            let actual = evaluate_bytes(
                &context,
                b"same source, fresh pool per evaluation",
                Some(&backend),
                None,
                true,
            )
            .unwrap();
            assert_eq!(actual, expected, "suite {suite:?}, workers {workers}");
            let again = evaluate_bytes(
                &context,
                b"same source, fresh pool per evaluation",
                Some(&backend),
                None,
                true,
            )
            .unwrap();
            assert_eq!(again, expected);
        }
    }
}

#[test]
fn direct_backend_accepts_large_generic_frames_and_wide_rejects_selection() {
    let task = DeepBranchTask::new(
        0,
        AlgorithmId::Shake256_512,
        vec![0x5a; (1 << 20) + 71],
        DomainId::HistoryDeepBranchFrame,
    )
    .unwrap();
    let expected =
        execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, std::slice::from_ref(&task)).unwrap();
    let backend = ThreadDeepBranchBackend::new(2).unwrap();
    assert_eq!(
        backend.execute(std::slice::from_ref(&task)).unwrap()[0].value(),
        expected[0]
    );
    assert_eq!(execute_deep_tasks(&backend, &[task]).unwrap(), expected);
    let context = Context::for_suite(Suite::Wide, b"reject parallel", &[], &[]).unwrap();
    assert!(matches!(
        evaluate_bytes(&context, b"unused", Some(&backend), None, false),
        Err(Error::InvalidInput(_))
    ));
    let token = CancellationToken::new();
    token.cancel();
    let deep = Context::for_suite(Suite::Deep, b"cancel before pool", &[], &[]).unwrap();
    assert!(matches!(
        evaluate_bytes(&deep, b"unused", Some(&backend), Some(&token), false),
        Err(Error::Cancelled)
    ));
}

#[test]
fn simultaneous_evaluations_keep_sessions_independent() {
    let workers = (0..4)
        .map(|index| {
            std::thread::spawn(move || {
                let context = Context::for_suite(Suite::DeepVector, &[index], &[], &[]).unwrap();
                let backend = ThreadDeepBranchBackend::new(2).unwrap();
                let expected =
                    evaluate_bytes(&context, b"independent evaluation", None, None, false).unwrap();
                let actual = evaluate_bytes(
                    &context,
                    b"independent evaluation",
                    Some(&backend),
                    None,
                    false,
                )
                .unwrap();
                assert_eq!(actual, expected);
            })
        })
        .collect::<Vec<_>>();
    for worker in workers {
        worker.join().unwrap();
    }
}

#[test]
fn external_parallel_names_never_grant_native_trust() {
    struct Impostor(&'static str);
    impl DeepBranchBackend for Impostor {
        fn name(&self) -> &str {
            self.0
        }
        fn execute(&self, tasks: &[DeepBranchTask]) -> sigma_core::Result<Vec<DeepBranchResult>> {
            tasks
                .iter()
                .map(|task| DeepBranchResult::new(task.position(), vec![0; 64]))
                .collect()
        }
    }
    let task = DeepBranchTask::new(
        0,
        AlgorithmId::Sha512,
        vec![7; 10],
        DomainId::HistoryDeepBranchFrame,
    )
    .unwrap();
    for name in ["serial", "thread", "process"] {
        assert!(execute_deep_tasks(&Impostor(name), std::slice::from_ref(&task)).is_err());
    }
}
