use sigma_core::{
    Context,
    binding::history::RoundBinding,
    outputs::digest::digest_from_evaluation,
    rounds::{evaluate::evaluate_bytes, framing::DeepFoldFrame},
    spec::ids::RoundProfileId,
};

struct Reader<'a> {
    remaining: &'a [u8],
}

impl<'a> Reader<'a> {
    fn count(&mut self) -> usize {
        let value = self
            .remaining
            .get(..4)
            .expect("truncated frozen fixture count");
        let count = u32::from_be_bytes(value.try_into().unwrap()) as usize;
        self.remaining = &self.remaining[4..];
        count
    }
    fn blob(&mut self) -> &'a [u8] {
        let length = self.count();
        let (value, rest) = self
            .remaining
            .split_at_checked(length)
            .expect("truncated frozen fixture bytes");
        self.remaining = rest;
        value
    }
    fn rows(&mut self) -> Vec<&'a [u8]> {
        let count = self.count();
        (0..count).map(|_| self.blob()).collect()
    }
}

#[test]
fn original_kats_and_all_279_window_shapes_match_exact_retained_bytes() {
    let data = include_bytes!("fixtures/trajectory-cases.bin");
    assert_eq!(&data[..8], b"SIGMATJ1");
    let mut reader = Reader {
        remaining: &data[8..],
    };
    assert_eq!(reader.count(), 282);
    let mut original_kats = 0;
    let mut windows = std::collections::BTreeSet::new();
    for _ in 0..282 {
        let case_id = std::str::from_utf8(reader.blob()).unwrap();
        let message = reader.blob();
        let context = Context::from_bytes(reader.blob()).unwrap();
        let binding = reader.blob();
        let parameters = reader.blob();
        let init_layout = reader.blob();
        let states = reader.rows();
        let histories = reader.rows();
        let layouts = reader.rows();
        let round_bindings = reader.rows();
        let branch_groups = reader.count();
        let branches = (0..branch_groups)
            .map(|_| reader.rows())
            .collect::<Vec<_>>();
        let folds = reader.rows();
        let header = reader.blob();
        let window = reader.blob();
        let digest = reader.blob();

        let evaluation = evaluate_bytes(&context, message, None, None, true)
            .unwrap_or_else(|error| panic!("{case_id}: {error}"));
        evaluation
            .validate_trace()
            .unwrap_or_else(|error| panic!("{case_id}: {error}"));
        let trace = evaluation.trace().expect("full trace requested");
        assert_eq!(
            evaluation.prepared().binding().to_bytes().unwrap(),
            binding,
            "{case_id}: binding"
        );
        assert_eq!(
            evaluation.parameters().to_bytes().unwrap(),
            parameters,
            "{case_id}: parameters"
        );
        assert_eq!(
            trace.init_layout().to_bytes().unwrap(),
            init_layout,
            "{case_id}: INIT layout"
        );
        assert_eq!(
            trace.states().iter().map(Vec::as_slice).collect::<Vec<_>>(),
            states,
            "{case_id}: states"
        );
        assert_eq!(
            trace
                .histories()
                .iter()
                .map(|value| value.to_bytes().unwrap())
                .collect::<Vec<_>>(),
            histories,
            "{case_id}: histories"
        );
        assert_eq!(
            trace
                .round_layouts()
                .iter()
                .map(|value| value.to_bytes().unwrap())
                .collect::<Vec<_>>(),
            layouts,
            "{case_id}: layouts"
        );
        let actual_bindings = trace.histories()[..trace.histories().len() - 1]
            .iter()
            .map(|history| {
                RoundBinding::new(evaluation.prepared().binding().clone(), history.clone())
                    .to_bytes()
                    .unwrap()
            })
            .collect::<Vec<_>>();
        assert_eq!(actual_bindings, round_bindings, "{case_id}: round bindings");
        if context.fields().round_profile == RoundProfileId::WideOnce {
            assert!(
                trace.branch_outputs().is_empty(),
                "{case_id}: no Wide branches"
            );
            assert!(
                branches.iter().all(Vec::is_empty),
                "{case_id}: reference Wide branches"
            );
        } else {
            let actual = trace
                .branch_outputs()
                .iter()
                .map(|group| group.iter().map(Vec::as_slice).collect::<Vec<_>>())
                .collect::<Vec<_>>();
            assert_eq!(actual, branches, "{case_id}: branch outputs");
        }
        let actual_folds = if context.fields().round_profile == RoundProfileId::Deep {
            trace
                .branch_outputs()
                .iter()
                .enumerate()
                .map(|(index, branches)| {
                    DeepFoldFrame::new(&context, index as u64, branches)
                        .unwrap()
                        .to_bytes()
                        .unwrap()
                })
                .collect::<Vec<_>>()
        } else {
            Vec::new()
        };
        assert_eq!(actual_folds, folds, "{case_id}: folds");
        assert_eq!(
            evaluation.header().to_bytes().unwrap(),
            header,
            "{case_id}: header"
        );
        assert_eq!(
            evaluation.window().to_bytes().unwrap(),
            window,
            "{case_id}: window"
        );
        assert_eq!(
            digest_from_evaluation(&evaluation)
                .unwrap()
                .to_bytes()
                .unwrap(),
            digest,
            "{case_id}: full digest"
        );

        let retained_window = evaluate_bytes(&context, message, None, None, false)
            .unwrap_or_else(|error| panic!("{case_id}: {error}"));
        assert!(
            retained_window.trace().is_none(),
            "{case_id}: window must not accumulate trace"
        );
        assert!(
            retained_window.validate_trace().is_err(),
            "{case_id}: no fabricated trace"
        );
        assert_eq!(
            retained_window.prepared(),
            evaluation.prepared(),
            "{case_id}: window preparation"
        );
        assert_eq!(
            digest_from_evaluation(&retained_window)
                .unwrap()
                .to_bytes()
                .unwrap(),
            digest,
            "{case_id}: window digest"
        );

        if case_id.starts_with("kat/") {
            original_kats += 1;
        } else {
            assert!(windows.insert((
                context.fields().suite_id as u16,
                evaluation.parameters().target_round(),
                evaluation.parameters().state_count()
            )));
        }
    }
    assert_eq!(original_kats, 3);
    assert_eq!(windows.len(), 279);
    for suite in [0x0321, 0x0323, 0x0324] {
        for target in 2..=32 {
            for count in 2..=4 {
                assert!(windows.contains(&(suite, target, count)));
            }
        }
    }
    assert!(
        reader.remaining.is_empty(),
        "frozen fixture must be fully consumed"
    );
}
