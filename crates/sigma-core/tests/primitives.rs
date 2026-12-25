use std::{
    borrow::Cow,
    cell::Cell,
    panic::{AssertUnwindSafe, catch_unwind},
};

use sha2::{Digest, Sha256};
use sigma_core::{
    Error, Result,
    crypto::primitives::MAX_SHAKE_READER_BYTES,
    crypto::{HashAccumulator, ShakeReader, domain_tag, hash_bytes},
    instrumentation::{
        PrimitiveCount, PrimitiveCounters, capture_active, capture_oracle_inputs, count_primitives,
        counters_active,
    },
    rounds::control::{CancellableSource, CancellationToken, check_cancellation},
    sources::{BytesSource, CanonicalSource, MAX_SOURCE_CHUNK_SIZE, SourceChunks, replay},
    spec::{
        ids::{AlgorithmId, DomainId},
        transcript::{TranscriptSink, TranscriptWriter, encode_transcript},
    },
};

fn unhex(value: &str) -> Vec<u8> {
    value
        .as_bytes()
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect()
}

#[test]
fn anchored_python_vectors_and_primitive_boundaries() -> Result<()> {
    let mut cases = 0;
    for line in include_str!("fixtures/primitives-base.tsv")
        .lines()
        .filter(|line| !line.starts_with('#'))
    {
        let fields: Vec<_> = line.split('\t').collect();
        let domain = DomainId::try_from(fields[2].parse::<u16>().unwrap())?;
        let payload = unhex(fields[3]);
        let expected = unhex(fields[4]);
        match fields[0] {
            "hash" => {
                let algorithm = AlgorithmId::try_from(fields[1].parse::<u16>().unwrap())?;
                assert_eq!(
                    hash_bytes(algorithm, domain, &payload)?.as_slice(),
                    expected,
                    "{line}"
                );
                let mut accumulator = HashAccumulator::new(algorithm, domain)?;
                for byte in &payload {
                    accumulator.update(std::slice::from_ref(byte))?;
                }
                accumulator.update(b"")?;
                assert_eq!(accumulator.digest()?.as_slice(), expected, "{line}");
                assert!(matches!(accumulator.digest(), Err(Error::InvalidState(_))));
                assert!(matches!(
                    accumulator.update(b"later"),
                    Err(Error::InvalidState(_))
                ));
            }
            "boundary" => {
                let algorithm = AlgorithmId::try_from(fields[1].parse::<u16>().unwrap())?;
                for width in [1, payload.len()] {
                    let capture = capture_oracle_inputs(4096);
                    let accumulator = HashAccumulator::new(algorithm, domain)?;
                    let mut writer = TranscriptWriter::new(accumulator, domain)?;
                    writer.write_field(1, payload.len() as u64, payload.chunks(width).map(Ok))?;
                    writer.finish()?;
                    let actual = writer.into_inner()?.digest()?;
                    assert_eq!(actual.as_slice(), expected, "{line}");
                    let mut native = domain_tag(domain).to_vec();
                    native.extend(encode_transcript(domain, [(1, payload.as_slice())])?);
                    assert_eq!(capture.records().len(), 1);
                    assert_eq!(capture.records()[0].data, native);
                }
            }
            "shake" => {
                let length: usize = fields[1].parse().unwrap();
                let mut whole = ShakeReader::new(domain, &payload)?;
                let output = whole.read(length)?;
                assert_eq!(Sha256::digest(&output).as_slice(), expected, "{line}");
                let mut fragmented = ShakeReader::new(domain, &payload)?;
                let mut split = Vec::new();
                assert!(fragmented.read(0)?.is_empty());
                assert_eq!(fragmented.buffered_bytes(), 0);
                assert!(matches!(
                    fragmented.read(MAX_SHAKE_READER_BYTES + 1),
                    Err(Error::InvalidInput(_))
                ));
                while split.len() < length {
                    split.extend(fragmented.read((length - split.len()).min(37))?);
                }
                assert_eq!(split, output);
                assert!(fragmented.read(0)?.is_empty());
                if length == MAX_SHAKE_READER_BYTES {
                    assert!(matches!(fragmented.read(1), Err(Error::LimitExceeded(_))));
                    assert!(fragmented.read(0)?.is_empty());
                }
            }
            "transcript" => assert_eq!(
                encode_transcript(domain, [(1, b"A".as_slice()), (2, b"BC".as_slice())])?,
                expected
            ),
            other => panic!("unknown case: {other}"),
        }
        cases += 1;
    }
    assert_eq!(cases, 150);
    Ok(())
}

#[test]
fn transcript_validation_and_failed_writes_cannot_release_sink() -> Result<()> {
    let mut writer = TranscriptWriter::new(Vec::new(), DomainId::RoundFrame)?;
    assert!(matches!(
        writer.write_bytes(0, b"bad"),
        Err(Error::InvalidInput(_))
    ));
    writer.write_bytes(2, b"valid after rejected tag")?;
    assert!(writer.write_bytes(2, b"duplicate").is_err());
    assert!(writer.write_bytes(1, b"decreasing").is_err());
    writer.write_field(3, 0, std::iter::empty::<Result<&[u8]>>())?;
    writer.finish()?;
    assert!(writer.finish().is_err());
    assert!(writer.write_bytes(4, b"after finish").is_err());
    writer.into_inner()?;

    for chunks in [
        vec![],
        vec![Ok(b"xx".as_slice())],
        vec![
            Ok(b"x".as_slice()),
            Err(Error::InvalidInput("iterator failed")),
        ],
    ] {
        let mut writer = TranscriptWriter::new(Vec::new(), DomainId::RoundFrame)?;
        assert!(writer.write_field(1, 1, chunks).is_err());
        assert!(matches!(
            writer.write_bytes(2, b"later"),
            Err(Error::InvalidState(_))
        ));
        assert!(writer.finish().is_err());
        assert!(writer.into_inner().is_err());
    }

    struct FailingSink {
        written: usize,
    }
    impl TranscriptSink for FailingSink {
        fn update(&mut self, data: &[u8]) -> Result<()> {
            self.written += data.len();
            if self.written > 12 {
                return Err(std::io::Error::other("sink failed after partial write").into());
            }
            Ok(())
        }
    }
    let mut writer = TranscriptWriter::new(FailingSink { written: 0 }, DomainId::RoundFrame)?;
    assert!(matches!(writer.write_bytes(1, b"x"), Err(Error::Io(_))));
    assert!(writer.finish().is_err());
    assert!(writer.into_inner().is_err());

    let mut writer = TranscriptWriter::new(Vec::new(), DomainId::RoundFrame)?;
    assert!(
        catch_unwind(AssertUnwindSafe(|| writer.write_field(
            1,
            1,
            std::iter::from_fn(|| -> Option<Result<&[u8]>> { panic!("iterator unwound") })
        )))
        .is_err()
    );
    assert!(writer.finish().is_err());
    assert!(writer.into_inner().is_err());

    let mut writer = TranscriptWriter::new(Vec::new(), DomainId::RoundFrame)?;
    assert!(
        writer
            .write_field(1, u64::MAX, [Ok(b"x".as_slice())])
            .is_err()
    );
    assert!(writer.into_inner().is_err());
    assert!(
        TranscriptWriter::new(Vec::new(), DomainId::RoundFrame)?
            .into_inner()
            .is_err()
    );
    Ok(())
}

#[test]
fn compatible_and_physical_observations_are_separate_and_opt_in() -> Result<()> {
    assert!(!capture_active());
    assert!(!counters_active());
    let counters = count_primitives();
    let capture = capture_oracle_inputs(4096);
    let mut accumulator = HashAccumulator::new(AlgorithmId::Sha512, DomainId::JointSignature)?;
    accumulator.update(b"ab")?;
    accumulator.update(b"c")?;
    accumulator.digest()?;
    let mut reader = ShakeReader::new(DomainId::ParameterDerivation, b"xy")?;
    reader.read(1)?;
    reader.read(100)?;
    let counts = counters.counts();
    assert_eq!(
        (
            counts[0].calls,
            counts[0].input_bytes,
            counts[0].output_bytes
        ),
        (1, 13, 64)
    );
    assert_eq!(
        (
            counts[1].calls,
            counts[1].input_bytes,
            counts[1].output_bytes
        ),
        (2, 24, 192)
    );
    assert_eq!(counters.physical_counts(), counts);
    assert_eq!(capture.records().len(), 3);
    assert_eq!(capture.records()[1], capture.records()[2]);
    let before = capture.records();
    {
        let inner_counts = count_primitives();
        let inner_capture = capture_oracle_inputs(4096);
        hash_bytes(AlgorithmId::Sha512, DomainId::JointSignature, b"inner")?;
        assert_eq!(inner_counts.counts().len(), 1);
        assert_eq!(inner_capture.records().len(), 1);
    }
    assert_eq!(counters.counts(), counts);
    assert_eq!(capture.records(), before);
    std::thread::spawn(|| {
        assert!(!capture_active());
        assert!(!counters_active());
        let inner = count_primitives();
        hash_bytes(AlgorithmId::Sha512, DomainId::JointSignature, b"thread").unwrap();
        assert_eq!(inner.counts()[0].calls, 1);
    })
    .join()
    .unwrap();
    assert_eq!(counters.counts(), counts);
    assert!(
        catch_unwind(|| {
            let _counts = count_primitives();
            let _capture = capture_oracle_inputs(4096);
            panic!("scope unwound");
        })
        .is_err()
    );
    assert_eq!(counters.counts(), counts);
    assert_eq!(capture.records(), before);
    drop(reader);
    drop(capture);
    drop(counters);
    assert!(!capture_active());
    assert!(!counters_active());
    let outer_counts = count_primitives();
    let outer_capture = capture_oracle_inputs(4096);
    let inner_counts = count_primitives();
    let inner_capture = capture_oracle_inputs(4096);
    drop(outer_counts);
    drop(outer_capture);
    hash_bytes(
        AlgorithmId::Sha512,
        DomainId::JointSignature,
        b"out of order",
    )?;
    assert_eq!(inner_counts.counts()[0].calls, 1);
    assert_eq!(inner_capture.records().len(), 1);
    drop(inner_counts);
    drop(inner_capture);
    assert!(!capture_active());
    assert!(!counters_active());
    Ok(())
}

#[test]
fn capture_follows_the_active_scope_when_primitive_objects_outlive_it() -> Result<()> {
    let mut uncaptured = HashAccumulator::new(AlgorithmId::Sha512, DomainId::JointSignature)?;
    let outer = capture_oracle_inputs(4096);
    let mut accumulator = HashAccumulator::new(AlgorithmId::Sha512, DomainId::JointSignature)?;
    accumulator.update(b"message")?;
    let mut reader = ShakeReader::new(DomainId::ParameterDerivation, b"seed")?;
    let inner = capture_oracle_inputs(4096);
    uncaptured.digest()?;
    assert!(inner.records().is_empty());
    accumulator.digest()?;
    assert!(outer.records().is_empty());
    assert_eq!(outer.retained_bytes(), 14);
    assert_eq!(inner.records().len(), 1);
    reader.read(1)?;
    drop(outer);
    reader.read(100)?;
    assert_eq!(inner.records().len(), 3);
    assert_eq!(inner.records()[1], inner.records()[2]);
    drop(inner);
    assert!(!capture_active());
    reader.read(200)?;
    drop(reader);
    assert!(!capture_active());
    Ok(())
}

#[test]
fn capture_budget_is_aggregate_and_failed_updates_preserve_prefix() -> Result<()> {
    let capture = capture_oracle_inputs(25);
    let mut first = HashAccumulator::new(AlgorithmId::Sha512, DomainId::JointSignature)?;
    let second = HashAccumulator::new(AlgorithmId::Sha512, DomainId::JointSignature)?;
    assert_eq!(capture.retained_bytes(), 20);
    assert!(matches!(
        first.update(b"123456"),
        Err(Error::LimitExceeded(_))
    ));
    assert_eq!(capture.retained_bytes(), 20);
    drop(second);
    assert_eq!(capture.retained_bytes(), 10);
    first.update(b"abc")?;
    let actual = first.digest()?;
    assert_eq!(capture.retained_bytes(), 13);
    assert_eq!(
        capture.records()[0].data,
        [domain_tag(DomainId::JointSignature).as_slice(), b"abc"].concat()
    );
    drop(capture);
    assert_eq!(
        actual,
        hash_bytes(AlgorithmId::Sha512, DomainId::JointSignature, b"abc")?
    );
    let _capture = capture_oracle_inputs(9);
    assert!(matches!(
        HashAccumulator::new(AlgorithmId::Sha512, DomainId::JointSignature),
        Err(Error::LimitExceeded(_))
    ));
    drop(_capture);
    let capture = capture_oracle_inputs(23);
    let mut reader = ShakeReader::new(DomainId::ParameterDerivation, b"xy")?;
    assert!(matches!(reader.read(1), Err(Error::LimitExceeded(_))));
    assert!(matches!(reader.read(0), Err(Error::InvalidState(_))));
    assert!(capture.records().is_empty());
    assert_eq!(capture.retained_bytes(), 12);
    drop(reader);
    assert_eq!(capture.retained_bytes(), 0);
    Ok(())
}

#[test]
fn counters_reject_overflow_and_merge_in_numeric_order() -> Result<()> {
    let mut counters = PrimitiveCounters::default();
    let item = PrimitiveCount {
        algorithm: AlgorithmId::Sha512,
        domain: DomainId::JointSignature,
        calls: u64::MAX,
        input_bytes: 13,
        output_bytes: 64,
    };
    counters.merge(&[item])?;
    assert!(matches!(
        counters.merge(&[item]),
        Err(Error::LimitExceeded(_))
    ));
    assert_eq!(counters.counts(), vec![item]);
    Ok(())
}

struct TestSource {
    declared: u64,
    chunks: Vec<Vec<u8>>,
    calls: Cell<usize>,
}

impl CanonicalSource for TestSource {
    fn byte_length(&self) -> Result<u64> {
        Ok(self.declared)
    }
    fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
        self.calls.set(self.calls.get() + 1);
        Ok(Box::new(
            self.chunks
                .iter()
                .map(|chunk| Ok(Cow::Borrowed(chunk.as_slice()))),
        ))
    }
}

fn collect(source: &dyn CanonicalSource, chunk_size: usize) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    for chunk in replay(source, chunk_size)? {
        output.extend_from_slice(&chunk?);
    }
    Ok(output)
}

#[test]
fn byte_sources_replay_with_borrowed_chunks_and_validate_external_sources() -> Result<()> {
    let source = BytesSource::new(b"abcdef".to_vec());
    for width in [1, 2, 6, MAX_SOURCE_CHUNK_SIZE] {
        assert_eq!(collect(&source, width)?, b"abcdef");
        assert_eq!(collect(&source, width)?, b"abcdef");
    }
    assert!(matches!(
        source.iter_chunks(1)?.next().unwrap()?,
        Cow::Borrowed(_)
    ));
    assert!(source.iter_chunks(0).is_err());
    assert!(source.iter_chunks(MAX_SOURCE_CHUNK_SIZE + 1).is_err());
    assert!(collect(&BytesSource::new(Vec::new()), 1)?.is_empty());
    for (declared, chunks) in [
        (1, vec![]),
        (1, vec![b"".to_vec()]),
        (1, vec![b"xx".to_vec()]),
        (0, vec![b"x".to_vec()]),
        (u64::MAX, vec![b"x".to_vec()]),
    ] {
        let source = TestSource {
            declared,
            chunks,
            calls: Cell::new(0),
        };
        assert!(matches!(collect(&source, 1), Err(Error::SourceChanged(_))));
        assert_eq!(source.calls.get(), 1);
    }
    let source = TestSource {
        declared: 2,
        chunks: vec![b"xx".to_vec()],
        calls: Cell::new(0),
    };
    let mut chunks = replay(&source, 1)?;
    assert!(matches!(
        chunks.next().unwrap(),
        Err(Error::SourceChanged(_))
    ));
    assert!(chunks.next().is_none());
    let mut writer = TranscriptWriter::new(Vec::new(), DomainId::InitFrame)?;
    let owned = vec![
        Ok(Cow::Owned::<[u8]>(b"ab".to_vec())),
        Ok(Cow::Borrowed(b"cd".as_slice())),
    ];
    writer.write_field(1, 4, owned)?;
    writer.finish()?;
    assert_eq!(
        writer.into_inner()?,
        encode_transcript(DomainId::InitFrame, [(1, b"abcd".as_slice())])?
    );
    Ok(())
}

#[test]
fn replay_releases_iterator_resources_and_preserves_the_borrowed_owner() -> Result<()> {
    struct TrackedIterator<'a> {
        released: &'a Cell<usize>,
        items: std::vec::IntoIter<Result<Cow<'a, [u8]>>>,
    }
    impl<'a> Iterator for TrackedIterator<'a> {
        type Item = Result<Cow<'a, [u8]>>;
        fn next(&mut self) -> Option<Self::Item> {
            self.items.next()
        }
    }
    impl Drop for TrackedIterator<'_> {
        fn drop(&mut self) {
            self.released.set(self.released.get() + 1);
        }
    }
    struct TrackedSource<'a> {
        released: &'a Cell<usize>,
        fail: bool,
    }
    impl CanonicalSource for TrackedSource<'_> {
        fn byte_length(&self) -> Result<u64> {
            Ok(1)
        }
        fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
            let item = if self.fail {
                Err(std::io::Error::other("source failed").into())
            } else {
                Ok(Cow::Owned(b"x".to_vec()))
            };
            Ok(Box::new(TrackedIterator {
                released: self.released,
                items: vec![item].into_iter(),
            }))
        }
    }
    let released = Cell::new(0);
    let source = TrackedSource {
        released: &released,
        fail: false,
    };
    assert_eq!(collect(&source, 1)?, b"x");
    assert_eq!(released.get(), 1);
    drop(replay(&source, 1)?);
    assert_eq!(released.get(), 2);
    assert_eq!(source.byte_length()?, 1);
    let token = CancellationToken::new();
    let cancellable = CancellableSource::new(&source, &token);
    let chunks = replay(&cancellable, 1)?;
    token.cancel();
    assert!(matches!(
        chunks.collect::<Result<Vec<_>>>(),
        Err(Error::Cancelled)
    ));
    assert_eq!(released.get(), 3);
    assert_eq!(collect(&source, 1)?, b"x");
    assert_eq!(released.get(), 4);
    let faulty = TrackedSource {
        released: &released,
        fail: true,
    };
    assert!(matches!(collect(&faulty, 1), Err(Error::Io(_))));
    assert_eq!(released.get(), 5);
    Ok(())
}

#[test]
fn cancellation_is_monotonic_and_checks_before_and_after_user_reads() -> Result<()> {
    let token = CancellationToken::new();
    check_cancellation(None)?;
    let source = TestSource {
        declared: 1,
        chunks: vec![b"x".to_vec()],
        calls: Cell::new(0),
    };
    token.clone().cancel();
    let cancelled = CancellableSource::new(&source, &token);
    assert!(matches!(cancelled.byte_length(), Err(Error::Cancelled)));
    assert!(matches!(collect(&cancelled, 1), Err(Error::Cancelled)));
    assert_eq!(source.calls.get(), 0);
    assert!(token.cancelled());
    token.cancel();
    assert!(check_cancellation(Some(&token)).is_err());

    let token = CancellationToken::new();
    let cancellable = CancellableSource::new(&source, &token);
    let mut chunks = replay(&cancellable, 1)?;
    assert_eq!(chunks.next().unwrap()?.as_ref(), b"x");
    token.cancel();
    assert!(matches!(chunks.next().unwrap(), Err(Error::Cancelled)));
    assert!(chunks.next().is_none());
    drop(chunks);
    assert_eq!(collect(&source, 1)?, b"x");

    struct CancelsOnRead(CancellationToken);
    impl CanonicalSource for CancelsOnRead {
        fn byte_length(&self) -> Result<u64> {
            Ok(1)
        }
        fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
            Ok(Box::new(std::iter::once_with(|| {
                self.0.cancel();
                Ok(Cow::Borrowed(b"x".as_slice()))
            })))
        }
    }
    let token = CancellationToken::new();
    let source = CancelsOnRead(token.clone());
    let cancellable = CancellableSource::new(&source, &token);
    assert!(matches!(collect(&cancellable, 1), Err(Error::Cancelled)));
    Ok(())
}

#[test]
fn source_errors_keep_precedence_over_cancellation_from_the_same_read() -> Result<()> {
    struct FailsAndCancels {
        token: CancellationToken,
        kind: u8,
    }
    impl CanonicalSource for FailsAndCancels {
        fn byte_length(&self) -> Result<u64> {
            Ok(1)
        }
        fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
            Ok(Box::new(std::iter::once_with(|| {
                self.token.cancel();
                Err(match self.kind {
                    0 => Error::Io(std::io::Error::other("sentinel read failure")),
                    1 => Error::SourceChanged("sentinel source change"),
                    _ => Error::LimitExceeded("sentinel source limit"),
                })
            })))
        }
    }
    for kind in 0..3 {
        let token = CancellationToken::new();
        let source = FailsAndCancels {
            token: token.clone(),
            kind,
        };
        let cancellable = CancellableSource::new(&source, &token);
        let mut chunks = replay(&cancellable, 1)?;
        let error = chunks.next().unwrap().unwrap_err();
        assert!(match kind {
            0 => matches!(error, Error::Io(_)),
            1 => matches!(error, Error::SourceChanged(_)),
            _ => matches!(error, Error::LimitExceeded(_)),
        });
        assert!(token.cancelled());
        assert!(chunks.next().is_none());
    }
    Ok(())
}
#[test]
fn consuming_capture_transfers_records_and_restores_the_inactive_scope() {
    assert!(!capture_active());
    let capture = capture_oracle_inputs(4096);
    hash_bytes(AlgorithmId::Sha512, DomainId::InitFrame, b"owned input").unwrap();
    let retained = capture.retained_bytes();
    let records = capture.into_records();
    assert!(!capture_active());
    assert_eq!(records.len(), 1);
    assert_eq!(records[0].data.len(), retained);
    assert!(records[0].data.ends_with(b"owned input"));
}
