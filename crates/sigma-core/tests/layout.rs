use sha2::{Digest, Sha256};
use sigma_core::{
    Context, Error, Result,
    binding::{
        history::{HistoryCommitment, RoundBinding, history_seed, history_step},
        prepare::PreparedBinding,
        types::PersistentBinding,
    },
    layout::{
        HistoryLayoutPlacement, HistoryLayoutPlan, LayoutPlacement, LayoutPlan,
        derive_history_layout, derive_layout, history::ROUND_BINDING_FIELDS, history_placed_length,
        iter_placed_binding, iter_placed_round_binding, place_binding, place_round_binding,
        placed_binding_length, types::BINDING_FIELDS,
    },
    rounds::{
        control::{CancellableSource, CancellationToken},
        framing::{
            DeepBranchFrame, DeepFoldFrame, InitFrame, MAX_MATERIALIZED_FRAME, RoundFrame,
            StateFrame, VectorRoundFrame,
        },
    },
    sources::{BytesSource, CanonicalSource, SourceChunks},
    spec::{
        encoding::Cursor,
        ids::{LayoutKind, RoundProfileId},
        transcript::TranscriptSink,
    },
};
use std::{borrow::Cow, cell::Cell};

fn unhex(value: &str) -> Vec<u8> {
    value
        .as_bytes()
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect()
}
fn chunks(data: &[u8], width: usize) -> SourceChunks<'_> {
    Box::new(data.chunks(width).map(|part| Ok(Cow::Borrowed(part))))
}
fn join_chunks(chunks: impl Iterator<Item = Result<impl AsRef<[u8]>>>) -> Result<Vec<u8>> {
    let mut output = Vec::new();
    for chunk in chunks {
        output.extend_from_slice(chunk?.as_ref());
    }
    Ok(output)
}

#[test]
fn frozen_history_layout_and_all_frame_bytes_match_python() -> Result<()> {
    let mut counts = [0usize; 3];
    for line in include_str!("fixtures/layout-base.tsv")
        .lines()
        .filter(|line| !line.starts_with('#'))
    {
        let fields: Vec<_> = line.split('\t').collect();
        match fields[0] {
            "frame" => {
                counts[0] += 1;
                let context = Context::from_bytes(&unhex(fields[2]))?;
                let binding = PersistentBinding::from_bytes(&unhex(fields[3]))?;
                let prepared =
                    PreparedBinding::new(binding.clone(), unhex(fields[4]).try_into().unwrap());
                let message = unhex(fields[5]);
                let state = unhex(fields[6]);
                let initial = LayoutPlan::from_bytes(&unhex(fields[7]))?;
                assert_eq!(initial.to_bytes()?, unhex(fields[7]));
                assert_eq!(
                    derive_layout(
                        &context,
                        &binding,
                        LayoutKind::Init,
                        0,
                        message.len() as u64
                    )?,
                    initial,
                    "{}",
                    fields[1]
                );
                let source = BytesSource::new(message);
                let frame = InitFrame::new(&context, &prepared, &initial, &source)?;
                assert_eq!(frame.to_bytes()?, unhex(fields[8]), "{}", fields[1]);
                assert_eq!(frame.encoded_length()?, unhex(fields[8]).len() as u64);
                let seed = history_seed(&context, &binding)?;
                assert_eq!(seed.to_bytes()?, unhex(fields[9]));
                let index = fields[10].parse::<u64>().unwrap();
                let mut actual_history = seed;
                for prior in 0..index {
                    actual_history = history_step(
                        &context,
                        &binding,
                        &actual_history,
                        prior,
                        &vec![prior as u8 + 1; context.fields().state_size as usize],
                    )?;
                }
                let history = HistoryCommitment::from_bytes(&unhex(fields[11]))?;
                assert_eq!(actual_history, history);
                assert_eq!(history.to_bytes()?, unhex(fields[11]));
                let effective = RoundBinding::new(binding.clone(), history.clone());
                assert_eq!(effective.to_bytes()?, unhex(fields[12]));
                assert_eq!(RoundBinding::from_bytes(&unhex(fields[12]))?, effective);
                let plan = HistoryLayoutPlan::from_bytes(&unhex(fields[13]))?;
                assert_eq!(
                    derive_history_layout(&context, &effective, index, state.len() as u64)?,
                    plan
                );
                assert_eq!(plan.to_bytes()?, unhex(fields[13]));
                let state_frame = if context.fields().round_profile == RoundProfileId::DeepVector {
                    StateFrame::Vector(VectorRoundFrame::new(
                        &context, &effective, &plan, index, &state,
                    )?)
                } else {
                    StateFrame::Scalar(RoundFrame::new(&context, &effective, &plan, index, &state)?)
                };
                assert_eq!(state_frame.to_bytes()?, unhex(fields[14]));
                assert_eq!(
                    history_step(&context, &binding, &history, index, &state)?.to_bytes()?,
                    unhex(fields[15])
                );
                if !fields[16].is_empty() {
                    let branches: Vec<_> = fields[16].split(';').collect();
                    for (position, algorithm) in
                        context.fields().joint_algorithms.iter().enumerate()
                    {
                        assert_eq!(
                            DeepBranchFrame::new(
                                &context,
                                index,
                                position,
                                *algorithm,
                                state_frame.clone()
                            )?
                            .to_bytes()?,
                            unhex(branches[position])
                        );
                    }
                }
                if !fields[17].is_empty() {
                    let branches: Vec<_> = (0..4).map(|position| vec![position + 3; 64]).collect();
                    assert_eq!(
                        DeepFoldFrame::new(&context, index, &branches)?.to_bytes()?,
                        unhex(fields[17])
                    );
                }
            }
            "placement" => {
                counts[1] += 1;
                let binding = PersistentBinding::from_bytes(&unhex(fields[2]))?;
                let base = unhex(fields[3]);
                let plan = LayoutPlan::from_bytes(&unhex(fields[4]))?;
                assert_eq!(place_binding(&base, &binding, &plan)?, unhex(fields[5]));
                assert_eq!(
                    placed_binding_length(&binding, &plan)?,
                    unhex(fields[5]).len() as u64
                );
                let effective = RoundBinding::from_bytes(&unhex(fields[6]))?;
                let history_plan = HistoryLayoutPlan::from_bytes(&unhex(fields[7]))?;
                assert_eq!(
                    place_round_binding(&base, &effective, &history_plan)?,
                    unhex(fields[8])
                );
                assert_eq!(
                    history_placed_length(&effective, &history_plan)?,
                    unhex(fields[8]).len() as u64
                );
                for width in [1, 2, 3] {
                    assert_eq!(
                        join_chunks(iter_placed_binding(chunks(&base, width), &binding, &plan)?)?,
                        unhex(fields[5])
                    );
                    assert_eq!(
                        join_chunks(iter_placed_round_binding(
                            chunks(&base, width),
                            &effective,
                            &history_plan
                        )?)?,
                        unhex(fields[8])
                    );
                    let owned: SourceChunks<'_> =
                        Box::new(base.chunks(width).map(|part| Ok(Cow::Owned(part.to_vec()))));
                    assert_eq!(
                        join_chunks(iter_placed_binding(owned, &binding, &plan)?)?,
                        unhex(fields[5])
                    );
                }
            }
            "canonical" => {
                counts[2] += 1;
                let context = Context::from_bytes(&unhex(fields[1]))?;
                let binding = PersistentBinding::from_bytes(&unhex(fields[2]))?;
                let base = unhex(fields[3]);
                let plan = derive_layout(
                    &context,
                    &binding,
                    LayoutKind::Round,
                    fields[4].parse().unwrap(),
                    base.len() as u64,
                )?;
                assert_eq!(plan.to_bytes()?, unhex(fields[5]));
                assert_eq!(place_binding(&base, &binding, &plan)?, unhex(fields[6]));
            }
            "large" => {}
            other => panic!("unknown layout fixture {other}"),
        }
    }
    assert_eq!(counts, [36, 9, 6]);
    Ok(())
}

struct PatternSource {
    length: usize,
    calls: Cell<usize>,
    width: usize,
}
impl CanonicalSource for PatternSource {
    fn byte_length(&self) -> Result<u64> {
        Ok(self.length as u64)
    }
    fn iter_chunks(&self, maximum: usize) -> Result<SourceChunks<'_>> {
        self.calls.set(self.calls.get() + 1);
        let width = self.width.min(maximum);
        Ok(Box::new((0..self.length).step_by(width).map(
            move |start| {
                Ok(Cow::Owned(
                    (start..(start + width).min(self.length))
                        .map(|position| (position % 256) as u8)
                        .collect(),
                ))
            },
        )))
    }
}
struct DigestSink {
    hash: Sha256,
    length: u64,
    max_chunk: usize,
}
impl TranscriptSink for DigestSink {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        self.hash.update(data);
        self.length += data.len() as u64;
        self.max_chunk = self.max_chunk.max(data.len());
        Ok(())
    }
}

#[test]
fn init_streaming_obeys_materialization_boundary_and_reads_once() -> Result<()> {
    let mut cases = 0;
    for line in include_str!("fixtures/layout-base.tsv")
        .lines()
        .filter(|line| line.starts_with("large\t"))
    {
        cases += 1;
        let fields: Vec<_> = line.split('\t').collect();
        let context = Context::from_bytes(&unhex(fields[2]))?;
        let binding = PersistentBinding::from_bytes(&unhex(fields[3]))?;
        let prepared = PreparedBinding::new(binding, unhex(fields[4]).try_into().unwrap());
        let source = PatternSource {
            length: fields[5].parse().unwrap(),
            calls: Cell::new(0),
            width: 4093,
        };
        let plan = LayoutPlan::from_bytes(&unhex(fields[6]))?;
        let frame = InitFrame::new(&context, &prepared, &plan, &source)?;
        let expected_length: u64 = fields[7].parse().unwrap();
        assert_eq!(frame.encoded_length()?, expected_length);
        assert_eq!(source.calls.get(), 0);
        if expected_length > MAX_MATERIALIZED_FRAME {
            assert!(matches!(frame.to_bytes(), Err(Error::LimitExceeded(_))));
            assert_eq!(source.calls.get(), 0);
        }
        let mut sink = DigestSink {
            hash: Sha256::new(),
            length: 0,
            max_chunk: 0,
        };
        frame.write_to(&mut sink)?;
        assert_eq!(source.calls.get(), 1);
        assert_eq!(sink.length, expected_length);
        assert!(sink.max_chunk <= 4093);
        assert_eq!(sink.hash.finalize().as_slice(), unhex(fields[8]));
        if expected_length <= MAX_MATERIALIZED_FRAME {
            let bytes = frame.to_bytes()?;
            assert_eq!(bytes.len() as u64, expected_length);
            assert_eq!(Sha256::digest(&bytes).as_slice(), unhex(fields[8]));
            assert_eq!(source.calls.get(), 2);
        }
    }
    assert_eq!(cases, 9);
    Ok(())
}

#[test]
fn six_layout_and_history_parsers_match_frozen_python_acceptance() -> Result<()> {
    let mut cursor = Cursor::new(include_bytes!("fixtures/layout-parser-cases.bin"));
    let mut cases = 0;
    let mut accepted = 0;
    while cursor.remaining() > 0 {
        let kind = cursor.read_uint(1)?;
        let expected = cursor.read_uint(1)? != 0;
        let length = cursor.read_uint(4)? as usize;
        let bytes = cursor.take(length)?;
        let canonical_length = cursor.read_uint(4)? as usize;
        let canonical = cursor.take(canonical_length)?;
        let result = match kind {
            0 => HistoryCommitment::from_bytes(bytes).and_then(|value| value.to_bytes()),
            1 => RoundBinding::from_bytes(bytes).and_then(|value| value.to_bytes()),
            2 => LayoutPlacement::from_bytes(bytes).and_then(|value| value.to_bytes()),
            3 => LayoutPlan::from_bytes(bytes).and_then(|value| value.to_bytes()),
            4 => HistoryLayoutPlacement::from_bytes(bytes).and_then(|value| value.to_bytes()),
            5 => HistoryLayoutPlan::from_bytes(bytes).and_then(|value| value.to_bytes()),
            _ => panic!("unknown parser fixture"),
        };
        assert_eq!(result.is_ok(), expected, "parser case {cases}, kind {kind}");
        if let Ok(value) = result {
            accepted += 1;
            assert_eq!(value, canonical, "parser case {cases}");
        }
        cases += 1;
    }
    assert_eq!((cases, accepted), (3238, 766));
    Ok(())
}

fn small_case() -> Result<(Context, PreparedBinding, LayoutPlan, Vec<u8>)> {
    let fields: Vec<_> = include_str!("fixtures/layout-base.tsv")
        .lines()
        .find(|line| line.starts_with("frame\t0321/3/0\t"))
        .unwrap()
        .split('\t')
        .collect();
    Ok((
        Context::from_bytes(&unhex(fields[2]))?,
        PreparedBinding::new(
            PersistentBinding::from_bytes(&unhex(fields[3]))?,
            unhex(fields[4]).try_into().unwrap(),
        ),
        LayoutPlan::from_bytes(&unhex(fields[7]))?,
        unhex(fields[5]),
    ))
}

#[test]
fn init_rejects_substituted_identity_and_canonical_layout_before_reading() -> Result<()> {
    let (context, prepared, plan, message) = small_case()?;
    let source = BytesSource::new(vec![99; message.len()]);
    let frame = InitFrame::new(&context, &prepared, &plan, &source)?;
    assert!(matches!(frame.to_bytes(), Err(Error::SourceChanged(_))));
    let source = BytesSource::new(vec![99; message.len() + 1]);
    assert!(InitFrame::new(&context, &prepared, &plan, &source).is_err());
    let source = PatternSource {
        length: message.len(),
        calls: Cell::new(0),
        width: 1,
    };
    let mut changed = plan.placements().to_vec();
    changed[0] = LayoutPlacement::new(
        changed[0].field(),
        (changed[0].slot() + 1) % (message.len() as u64 + 1),
    );
    changed.sort_by_key(|item| (item.slot(), item.field()));
    let changed = LayoutPlan::new(LayoutKind::Init, 0, message.len() as u64, changed)?;
    assert!(InitFrame::new(&context, &prepared, &changed, &source).is_err());
    assert_eq!(source.calls.get(), 0);
    let wrong_context = Context::for_suite(
        context.fields().suite_id,
        b"different",
        b"fixed",
        b"rust/functional/layout",
    )?;
    assert!(
        derive_layout(
            &wrong_context,
            prepared.binding(),
            LayoutKind::Init,
            0,
            message.len() as u64
        )
        .is_err()
    );
    assert!(InitFrame::new(&wrong_context, &prepared, &plan, &source).is_err());
    assert_eq!(source.calls.get(), 0);
    let token = CancellationToken::new();
    token.cancel();
    let cancelled = CancellableSource::new(&source, &token);
    assert!(matches!(
        InitFrame::new(&context, &prepared, &plan, &cancelled),
        Err(Error::Cancelled)
    ));
    assert_eq!(source.calls.get(), 0);
    struct Fails;
    impl TranscriptSink for Fails {
        fn update(&mut self, _: &[u8]) -> Result<()> {
            Err(std::io::Error::other("sink failed").into())
        }
    }
    assert!(matches!(
        InitFrame::new(&context, &prepared, &plan, &source)?.write_to(&mut Fails),
        Err(Error::Io(_))
    ));
    assert_eq!(source.calls.get(), 0);
    Ok(())
}

#[test]
fn placement_invariants_limits_and_empty_chunk_asymmetry_match_python() -> Result<()> {
    let (_, prepared, _, message) = small_case()?;
    let binding = prepared.binding();
    let canonical: Vec<_> = BINDING_FIELDS
        .iter()
        .map(|field| LayoutPlacement::new(*field, 1))
        .collect();
    let plan = LayoutPlan::new(LayoutKind::Init, 0, message.len() as u64, canonical.clone())?;
    assert!(LayoutPlan::new(LayoutKind::Init, 1, 3, canonical.clone()).is_err());
    assert!(LayoutPlan::new(LayoutKind::Init, 0, 3, canonical[..3].to_vec()).is_err());
    let mut duplicate = canonical.clone();
    duplicate[0] = duplicate[1];
    assert!(LayoutPlan::new(LayoutKind::Init, 0, 3, duplicate).is_err());
    let mut unordered = canonical.clone();
    unordered.reverse();
    assert!(LayoutPlan::new(LayoutKind::Init, 0, 3, unordered).is_err());
    let outside = BINDING_FIELDS
        .iter()
        .map(|field| LayoutPlacement::new(*field, 4))
        .collect();
    assert!(LayoutPlan::new(LayoutKind::Init, 0, 3, outside).is_err());
    assert!(join_chunks(iter_placed_binding(chunks(b"x", 1), binding, &plan)?).is_err());
    assert!(join_chunks(iter_placed_binding(chunks(b"xxxx", 4), binding, &plan)?).is_err());
    let empty: SourceChunks<'_> = Box::new(std::iter::once(Ok(Cow::Borrowed(b"".as_slice()))));
    assert!(join_chunks(iter_placed_binding(empty, binding, &plan)?).is_err());
    let zero = LayoutPlan::new(
        LayoutKind::Init,
        0,
        0,
        BINDING_FIELDS
            .iter()
            .map(|field| LayoutPlacement::new(*field, 0))
            .collect(),
    )?;
    assert_eq!(
        place_binding(b"", binding, &zero)?.len() as u64,
        placed_binding_length(binding, &zero)?
    );
    let extreme = LayoutPlan::new(LayoutKind::Init, 0, u64::MAX, canonical)?;
    assert!(matches!(
        placed_binding_length(binding, &extreme),
        Err(Error::LimitExceeded(_))
    ));
    assert!(matches!(
        place_binding(&vec![0; (1 << 20) + 1], binding, &plan),
        Err(Error::LimitExceeded(_))
    ));

    let effective = RoundBinding::new(binding.clone(), HistoryCommitment::new(0, &[7; 64])?);
    let hplacements: Vec<_> = ROUND_BINDING_FIELDS
        .iter()
        .map(|field| HistoryLayoutPlacement::new(*field, 1))
        .collect();
    let hplan = HistoryLayoutPlan::new(0, 3, hplacements.clone())?;
    let empty_then_data: SourceChunks<'_> = Box::new(
        [
            Ok(Cow::Borrowed(b"".as_slice())),
            Ok(Cow::Borrowed(message.as_slice())),
            Ok(Cow::Borrowed(b"".as_slice())),
        ]
        .into_iter(),
    );
    assert_eq!(
        join_chunks(iter_placed_round_binding(
            empty_then_data,
            &effective,
            &hplan
        )?)?,
        place_round_binding(&message, &effective, &hplan)?
    );
    assert!(HistoryLayoutPlan::new(0, 3, hplacements[..4].to_vec()).is_err());
    let mut unordered = hplacements.clone();
    unordered.reverse();
    assert!(HistoryLayoutPlan::new(0, 3, unordered).is_err());
    let extreme = HistoryLayoutPlan::new(0, u64::MAX, hplacements.clone())?;
    assert!(matches!(
        history_placed_length(&effective, &extreme),
        Err(Error::LimitExceeded(_))
    ));
    let different_index = HistoryLayoutPlan::new(1, 3, hplacements)?;
    assert!(iter_placed_round_binding(chunks(&message, 1), &effective, &different_index).is_err());
    assert!(matches!(
        place_round_binding(&vec![0; (1 << 20) + 1], &effective, &hplan),
        Err(Error::LimitExceeded(_))
    ));
    Ok(())
}

#[test]
fn history_and_round_frames_reject_mismatched_dynamic_inputs() -> Result<()> {
    let (context, prepared, _, _) = small_case()?;
    let binding = prepared.binding();
    assert!(HistoryCommitment::new(0, &[0; 63]).is_err());
    let history = history_seed(&context, binding)?;
    assert!(history_step(&context, binding, &history, 1, &[0; 64]).is_err());
    assert!(history_step(&context, binding, &history, 0, &[0; 63]).is_err());
    assert!(
        history_step(
            &context,
            binding,
            &HistoryCommitment::new(u64::MAX, &[0; 64])?,
            u64::MAX,
            &[0; 64]
        )
        .is_err()
    );
    let effective = RoundBinding::new(binding.clone(), history);
    let layout = derive_history_layout(&context, &effective, 0, 64)?;
    assert!(derive_history_layout(&context, &effective, 1, 64).is_err());
    assert!(RoundFrame::new(&context, &effective, &layout, 1, &[0; 64]).is_err());
    assert!(RoundFrame::new(&context, &effective, &layout, 0, &[0; 63]).is_err());
    assert!(VectorRoundFrame::new(&context, &effective, &layout, 0, b"").is_err());
    assert!(VectorRoundFrame::new(&context, &effective, &layout, 0, &[0; 64]).is_err());
    let state = [0; 64];
    let frame = RoundFrame::new(&context, &effective, &layout, 0, &state)?;
    assert!(
        DeepBranchFrame::new(
            &context,
            0,
            0,
            context.fields().joint_algorithms[0],
            StateFrame::Scalar(frame.clone())
        )
        .is_err()
    );
    assert!(
        DeepBranchFrame::new(
            &context,
            0,
            4,
            context.fields().joint_algorithms[0],
            StateFrame::Scalar(frame)
        )
        .is_err()
    );
    assert!(DeepFoldFrame::new(&context, 0, &[]).is_err());
    let other = Context::for_suite(sigma_core::Suite::Deep, b"", b"", b"")?;
    assert!(history_seed(&other, binding).is_err());
    assert!(derive_history_layout(&other, &effective, 0, 64).is_err());
    Ok(())
}
