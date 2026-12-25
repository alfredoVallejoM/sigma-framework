use sigma_core::{
    Context, Error, Result, Suite,
    binding::*,
    rounds::control::CancellationToken,
    sources::{BytesSource, CanonicalSource, SourceChunks},
    spec::{encoding::Cursor, ids::AlgorithmId},
    suites::registry::REFERENCE_ALGORITHMS,
};
use std::{borrow::Cow, cell::Cell};

fn context() -> Context {
    Context::for_suite(Suite::Wide, b"", b"", b"").unwrap()
}

#[test]
fn complete_binding_bytes_match_both_frozen_python_implementations() {
    let mut input = Cursor::new(include_bytes!("fixtures/binding-base.bin"));
    let count = input.read_uint(4).unwrap();
    assert_eq!(count, 27);
    for case in 0..count {
        let suite = Suite::try_from(input.read_uint(2).unwrap() as u16).unwrap();
        let size = input.read_uint(4).unwrap() as usize;
        let mut records = Vec::new();
        for _ in 0..9 {
            let length = input.read_uint(4).unwrap() as usize;
            records.push(input.take(length).unwrap());
        }
        let identity = input.take(32).unwrap();
        let context = Context::from_bytes(records[0]).unwrap();
        assert_eq!(context.fields().suite_id, suite);
        let message: Vec<u8> = (0..size).map(|index| (index * 37 + 11) as u8).collect();
        let source = BytesSource::new(message);
        let cancel = CancellationToken::new();
        let prepared = prepare_input(&context, &source, None, &cancel).unwrap();
        let binding = prepared.binding();
        let parameters = derive_trajectory_parameters(&context, binding).unwrap();
        let header = PublicTrajectoryHeader::new(
            *binding.cardinality(),
            binding.anchor().clone(),
            binding.length_signature().clone(),
            parameters,
        )
        .unwrap();
        let states = (0..parameters.state_count())
            .map(|position| {
                (0..context.fields().state_size)
                    .map(|index| (position * 13 + u64::from(index)) as u8)
                    .collect()
            })
            .collect();
        let window = TrajectoryWindow::new(parameters, states).unwrap();
        let actual = [
            binding.anchor().to_bytes().unwrap(),
            binding.cardinality().to_bytes().unwrap(),
            binding.length_signature().to_bytes().unwrap(),
            binding.joint_signature().to_bytes().unwrap(),
            binding.to_bytes().unwrap(),
            parameters.to_bytes().unwrap(),
            header.to_bytes().unwrap(),
            window.to_bytes().unwrap(),
        ];
        for (index, value) in actual.iter().enumerate() {
            assert_eq!(value, records[index + 1], "case{case},record{index}");
        }
        assert_eq!(prepared.source_sha256(), identity);
        type Recoder = fn(&[u8]) -> Result<Vec<u8>>;
        let recoders: [Recoder; 8] = [
            |wire| Anchor::from_bytes(wire)?.to_bytes(),
            |wire| CardinalityDescriptor::from_bytes(wire)?.to_bytes(),
            |wire| LengthSignature::from_bytes(wire)?.to_bytes(),
            |wire| JointSignature::from_bytes(wire)?.to_bytes(),
            |wire| PersistentBinding::from_bytes(wire)?.to_bytes(),
            |wire| TrajectoryParameters::from_bytes(wire)?.to_bytes(),
            |wire| PublicTrajectoryHeader::from_bytes(wire)?.to_bytes(),
            |wire| TrajectoryWindow::from_bytes(wire)?.to_bytes(),
        ];
        for (record, recode) in records[1..].iter().zip(recoders) {
            assert_eq!(recode(record).unwrap(), *record);
        }
        let (anchor, first_identity) = prepare_anchor(&context, &source, &cancel).unwrap();
        assert_eq!(anchor, binding.anchor().clone());
        assert_eq!(&first_identity, identity);
    }
    input.finish().unwrap();
}

struct ReplaySource {
    declared: u64,
    passes: Cell<usize>,
    lengths: Cell<usize>,
    data: Vec<Vec<Vec<u8>>>,
}
impl ReplaySource {
    fn new(declared: u64, data: Vec<Vec<Vec<u8>>>) -> Self {
        Self {
            declared,
            passes: Cell::new(0),
            lengths: Cell::new(0),
            data,
        }
    }
}
impl CanonicalSource for ReplaySource {
    fn byte_length(&self) -> Result<u64> {
        self.lengths.set(self.lengths.get() + 1);
        Ok(self.declared)
    }
    fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
        let pass = self.passes.get();
        self.passes.set(pass + 1);
        let data = &self.data[pass.min(self.data.len() - 1)];
        Ok(Box::new(
            data.iter().map(|value| Ok(Cow::Borrowed(value.as_slice()))),
        ))
    }
}

#[test]
fn preparation_makes_two_replays_and_observes_only_the_second() {
    let source = ReplaySource::new(
        4,
        vec![
            vec![b"a".to_vec(), b"bcd".to_vec()],
            vec![b"ab".to_vec(), b"cd".to_vec()],
        ],
    );
    let mut observed = Vec::new();
    let prepared = prepare_input(
        &context(),
        &source,
        Some(&mut observed),
        &CancellationToken::new(),
    )
    .unwrap();
    assert_eq!(source.passes.get(), 2);
    assert_eq!(source.lengths.get(), 1);
    assert_eq!(observed, b"abcd");
    let expected = prepare_input(
        &context(),
        &BytesSource::new(b"abcd".to_vec()),
        None,
        &CancellationToken::new(),
    )
    .unwrap();
    assert_eq!(prepared, expected);
}

#[test]
fn changed_short_empty_and_oversized_sources_never_emit_a_binding() {
    let sources = [
        ReplaySource::new(4, vec![vec![b"AAAA".to_vec()], vec![b"BBBB".to_vec()]]),
        ReplaySource::new(4, vec![vec![b"abc".to_vec()]]),
        ReplaySource::new(4, vec![vec![b"abcde".to_vec()]]),
        ReplaySource::new(1, vec![vec![vec![], b"x".to_vec()]]),
        ReplaySource::new((1 << 20) + 1, vec![vec![vec![0; (1 << 20) + 1]]]),
        ReplaySource::new(u64::MAX, vec![vec![]]),
    ];
    for source in sources {
        assert!(matches!(
            prepare_input(&context(), &source, None, &CancellationToken::new()),
            Err(Error::SourceChanged(_))
        ));
    }
}

#[test]
fn early_cancellation_does_not_consult_the_source() {
    let source = ReplaySource::new(0, vec![vec![]]);
    let cancel = CancellationToken::new();
    cancel.cancel();
    assert!(matches!(
        prepare_input(&context(), &source, None, &cancel),
        Err(Error::Cancelled)
    ));
    assert_eq!(source.passes.get(), 0);
    assert_eq!(source.lengths.get(), 0);
}

#[test]
fn source_io_error_keeps_its_category() {
    struct Broken;
    impl CanonicalSource for Broken {
        fn byte_length(&self) -> Result<u64> {
            Ok(1)
        }
        fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
            Ok(Box::new(std::iter::once(Err(Error::Io(
                std::io::Error::other("source sentinel"),
            )))))
        }
    }
    assert!(matches!(
        prepare_input(&context(), &Broken, None, &CancellationToken::new()),
        Err(Error::Io(_))
    ));
}

#[test]
fn observer_errors_and_cancellation_remain_distinct_from_source_mismatch() {
    struct Sink {
        cancel: CancellationToken,
        fail: bool,
        calls: usize,
    }
    impl MessageSink for Sink {
        fn update(&mut self, _: &[u8]) -> Result<()> {
            self.calls += 1;
            if self.fail {
                Err(Error::Io(std::io::Error::other("observer sentinel")))
            } else {
                self.cancel.cancel();
                Ok(())
            }
        }
    }
    for fail in [false, true] {
        let source = ReplaySource::new(2, vec![vec![b"a".to_vec(), b"b".to_vec()]]);
        let cancel = CancellationToken::new();
        let mut sink = Sink {
            cancel: cancel.clone(),
            fail,
            calls: 0,
        };
        let result = prepare_input(&context(), &source, Some(&mut sink), &cancel);
        if fail {
            assert!(matches!(result, Err(Error::Io(_))));
        } else {
            assert!(matches!(result, Err(Error::Cancelled)));
        }
        assert_eq!(sink.calls, 1);
        assert_eq!(source.passes.get(), 2);
    }
}

#[test]
fn binding_types_preserve_generic_limits_and_reject_cross_field_mismatches() {
    let cardinality = CardinalityDescriptor::new(u64::MAX);
    assert_eq!(
        CardinalityDescriptor::from_bytes(&cardinality.to_bytes().unwrap()).unwrap(),
        cardinality
    );
    for (target, count, valid) in [
        (0, 1, true),
        (1_000_000, 64, true),
        (1_000_001, 1, false),
        (0, 0, false),
        (0, 65, false),
    ] {
        assert_eq!(TrajectoryParameters::new(target, count).is_ok(), valid);
    }
    let generic = TrajectoryParameters::new(0, 64).unwrap();
    let window = TrajectoryWindow::new(generic, vec![vec![0; 4096]; 64]).unwrap();
    assert_eq!(
        TrajectoryWindow::from_bytes(&window.to_bytes().unwrap()).unwrap(),
        window
    );
    assert!(TrajectoryWindow::new(generic, vec![vec![0; 4097]; 64]).is_err());
    assert!(
        TrajectoryWindow::new(
            TrajectoryParameters::new(0, 2).unwrap(),
            vec![vec![0], vec![0, 1]]
        )
        .is_err()
    );
    assert!(TrajectoryWindow::new(TrajectoryParameters::new(0, 1).unwrap(), vec![vec![]]).is_err());
    let joint = JointSignature::new(vec![AlgorithmId::Sha512], vec![vec![0; 64]]).unwrap();
    assert_eq!(
        JointSignature::from_bytes(&joint.to_bytes().unwrap()).unwrap(),
        joint
    );
    assert!(JointSignature::new(vec![AlgorithmId::Sha512; 2], vec![vec![0; 64]; 2]).is_err());
    assert!(JointSignature::new(vec![AlgorithmId::Sha512], vec![vec![0; 63]]).is_err());
    assert!(Anchor::new(Suite::Wide, 0, vec![AlgorithmId::Sha512], vec![vec![0; 64]]).is_err());
    let anchor = Anchor::new(
        Suite::Wide,
        0,
        REFERENCE_ALGORITHMS.to_vec(),
        vec![vec![0; 64]; 4],
    )
    .unwrap();
    let length = LengthSignature::new(CardinalityDescriptor::new(0), vec![0; 64]).unwrap();
    assert!(
        PersistentBinding::new(
            anchor.clone(),
            CardinalityDescriptor::new(1),
            length.clone(),
            joint.clone()
        )
        .is_err()
    );
    assert!(
        PersistentBinding::new(
            anchor.clone(),
            CardinalityDescriptor::new(0),
            length.clone(),
            joint
        )
        .is_err()
    );
    assert!(
        PublicTrajectoryHeader::new(
            CardinalityDescriptor::new(0),
            anchor,
            length,
            TrajectoryParameters::new(0, 1).unwrap()
        )
        .is_err()
    );
}

struct Reader {
    data: Vec<u8>,
    offset: usize,
}
impl ByteReader for Reader {
    fn read(&mut self, length: usize) -> Result<Vec<u8>> {
        let end = (self.offset + length).min(self.data.len());
        let value = self.data[self.offset..end].to_vec();
        self.offset = end;
        Ok(value)
    }
}

#[test]
fn parameter_cursor_rejection_singleton_multibyte_and_u64_boundaries_match() {
    let mut reader = Reader {
        data: vec![255, 0, 255, 1],
        offset: 0,
    };
    assert_eq!(sample_uniform(&mut reader, 2, 32).unwrap(), 2);
    assert_eq!(sample_uniform(&mut reader, 2, 4).unwrap(), 3);
    assert_eq!(reader.offset, 4);
    let mut singleton = Reader {
        data: vec![255],
        offset: 0,
    };
    assert_eq!(sample_uniform(&mut singleton, 91, 91).unwrap(), 91);
    assert_eq!(singleton.offset, 1);
    let mut multibyte = Reader {
        data: vec![1, 44],
        offset: 0,
    };
    assert_eq!(sample_uniform(&mut multibyte, 0, 256).unwrap(), 43);
    let mut maximum = Reader {
        data: vec![255; 8],
        offset: 0,
    };
    assert_eq!(sample_uniform(&mut maximum, 0, u64::MAX).unwrap(), u64::MAX);
    let mut short = Reader {
        data: vec![],
        offset: 0,
    };
    assert!(sample_uniform(&mut short, 0, 1).is_err());
    assert!(sample_uniform(&mut short, 3, 2).is_err());
}
