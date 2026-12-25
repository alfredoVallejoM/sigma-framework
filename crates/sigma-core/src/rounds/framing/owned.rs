//! Owned, validated frame specifications for synchronous language bindings.

use super::*;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
#[repr(u32)]
pub enum FrameKind {
    Init = 1,
    Round = 2,
    Vector = 3,
    Branch = 4,
    Fold = 5,
}

#[derive(Clone, Debug)]
struct OwnedState {
    context: Context,
    binding: RoundBinding,
    layout: HistoryLayoutPlan,
    round_index: u64,
    state: Vec<u8>,
    vector: bool,
    wire: Vec<u8>,
}

impl OwnedState {
    fn view(&self) -> StateFrame<'_> {
        // These private fields were validated together once at construction.
        if self.vector {
            StateFrame::Vector(VectorRoundFrame {
                context: &self.context,
                binding: &self.binding,
                layout: &self.layout,
                round_index: self.round_index,
                vector: &self.state,
            })
        } else {
            StateFrame::Scalar(RoundFrame {
                context: &self.context,
                binding: &self.binding,
                layout: &self.layout,
                round_index: self.round_index,
                state: &self.state,
            })
        }
    }
}

#[derive(Clone, Debug)]
enum FrameData {
    Init {
        context: Context,
        prepared: PreparedBinding,
        layout: LayoutPlan,
        encoded_length: u64,
    },
    State(OwnedState),
    Wire(Vec<u8>),
}

#[derive(Clone, Debug)]
pub struct OwnedFrameSpec {
    kind: FrameKind,
    data: FrameData,
}

impl OwnedFrameSpec {
    pub fn init(
        context: Context,
        prepared: PreparedBinding,
        layout: LayoutPlan,
        source: &dyn CanonicalSource,
    ) -> Result<Self> {
        let encoded_length =
            InitFrame::new(&context, &prepared, &layout, source)?.encoded_length()?;
        Ok(Self {
            kind: FrameKind::Init,
            data: FrameData::Init {
                context,
                prepared,
                layout,
                encoded_length,
            },
        })
    }

    pub fn state(
        context: Context,
        binding: RoundBinding,
        layout: HistoryLayoutPlan,
        round_index: u64,
        state: Vec<u8>,
        vector: bool,
    ) -> Result<Self> {
        let wire = if vector {
            VectorRoundFrame::new(&context, &binding, &layout, round_index, &state)?.to_bytes()?
        } else {
            RoundFrame::new(&context, &binding, &layout, round_index, &state)?.to_bytes()?
        };
        Ok(Self {
            kind: if vector {
                FrameKind::Vector
            } else {
                FrameKind::Round
            },
            data: FrameData::State(OwnedState {
                context,
                binding,
                layout,
                round_index,
                state,
                vector,
                wire,
            }),
        })
    }

    pub fn branch(
        context: &Context,
        round_index: u64,
        branch_index: usize,
        algorithm: AlgorithmId,
        state: &Self,
    ) -> Result<Self> {
        let FrameData::State(state) = &state.data else {
            return Err(Error::InvalidInput(
                "state_frame must be a scalar or vector round frame",
            ));
        };
        let wire =
            DeepBranchFrame::new(context, round_index, branch_index, algorithm, state.view())?
                .to_bytes()?;
        Ok(Self {
            kind: FrameKind::Branch,
            data: FrameData::Wire(wire),
        })
    }

    pub fn fold(context: &Context, round_index: u64, branches: &[Vec<u8>]) -> Result<Self> {
        let wire = DeepFoldFrame::new(context, round_index, branches)?.to_bytes()?;
        Ok(Self {
            kind: FrameKind::Fold,
            data: FrameData::Wire(wire),
        })
    }

    pub fn kind(&self) -> FrameKind {
        self.kind
    }

    pub fn encoded_length(&self) -> u64 {
        match &self.data {
            FrameData::Init { encoded_length, .. } => *encoded_length,
            FrameData::State(state) => state.wire.len() as u64,
            FrameData::Wire(wire) => wire.len() as u64,
        }
    }

    pub fn write_to<S: TranscriptSink + ?Sized>(
        &self,
        source: Option<&dyn CanonicalSource>,
        sink: &mut S,
    ) -> Result<()> {
        match &self.data {
            FrameData::Init {
                context,
                prepared,
                layout,
                ..
            } => {
                let source = source.ok_or(Error::InvalidInput("init frame requires a source"))?;
                InitFrame {
                    context,
                    prepared,
                    layout,
                    source,
                }
                .write_to(sink)
            }
            FrameData::State(state) => sink.update(&state.wire),
            FrameData::Wire(wire) => sink.update(wire),
        }
    }

    pub fn to_bytes(&self, source: Option<&dyn CanonicalSource>) -> Result<Vec<u8>> {
        if self.kind == FrameKind::Init && self.encoded_length() > MAX_MATERIALIZED_FRAME {
            return Err(Error::LimitExceeded(
                "init frame is too large to materialize",
            ));
        }
        let mut wire = Vec::new();
        self.write_to(source, &mut wire)?;
        Ok(wire)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{
        Suite,
        binding::{history::history_seed, prepare::prepare_input},
        instrumentation::count_primitives,
        rounds::control::CancellationToken,
        sources::BytesSource,
    };

    #[test]
    fn owned_init_validates_once_and_queries_never_replay_or_hash() {
        let context = Context::for_suite(Suite::Deep, b"owned frame", b"", b"").unwrap();
        let source = BytesSource::new(b"24".to_vec());
        let prepared = prepare_input(&context, &source, None, &CancellationToken::new()).unwrap();
        let layout = derive_layout(&context, prepared.binding(), LayoutKind::Init, 0, 2).unwrap();
        let expected = InitFrame::new(&context, &prepared, &layout, &source)
            .unwrap()
            .to_bytes()
            .unwrap();
        let owned = OwnedFrameSpec::init(context, prepared, layout, &source).unwrap();
        let scope = count_primitives();
        for _ in 0..3 {
            assert_eq!(owned.encoded_length(), expected.len() as u64);
        }
        assert_eq!(owned.to_bytes(Some(&source)).unwrap(), expected);
        assert!(scope.counts().is_empty());
        assert!(scope.physical_counts().is_empty());
        let changed = BytesSource::new(b"25".to_vec());
        assert!(matches!(
            owned.to_bytes(Some(&changed)),
            Err(Error::SourceChanged(_))
        ));
    }

    #[test]
    fn owned_state_branch_and_fold_reuse_typed_validation_without_hashing_queries() {
        for suite in [Suite::Deep, Suite::DeepVector] {
            let context = Context::for_suite(suite, b"owned state", b"", b"").unwrap();
            let source = BytesSource::new(b"24".to_vec());
            let prepared =
                prepare_input(&context, &source, None, &CancellationToken::new()).unwrap();
            let history = history_seed(&context, prepared.binding()).unwrap();
            let binding = RoundBinding::new(prepared.binding().clone(), history);
            let vector = suite == Suite::DeepVector;
            let length = if vector {
                context.fields().joint_algorithms.len() * 64
            } else {
                usize::from(context.fields().state_size)
            };
            let state = vec![0x67; length];
            let layout = derive_history_layout(&context, &binding, 0, length as u64).unwrap();
            let expected = if vector {
                StateFrame::Vector(
                    VectorRoundFrame::new(&context, &binding, &layout, 0, &state).unwrap(),
                )
            } else {
                StateFrame::Scalar(RoundFrame::new(&context, &binding, &layout, 0, &state).unwrap())
            };
            let expected_wire = expected.to_bytes().unwrap();
            let expected_branch = DeepBranchFrame::new(
                &context,
                0,
                0,
                context.fields().joint_algorithms[0],
                expected,
            )
            .unwrap()
            .to_bytes()
            .unwrap();
            let owned =
                OwnedFrameSpec::state(context.clone(), binding, layout, 0, state, vector).unwrap();
            let scope = count_primitives();
            assert_eq!(owned.to_bytes(None).unwrap(), expected_wire);
            let branch = OwnedFrameSpec::branch(
                &context,
                0,
                0,
                context.fields().joint_algorithms[0],
                &owned,
            )
            .unwrap();
            assert_eq!(branch.to_bytes(None).unwrap(), expected_branch);
            assert!(
                OwnedFrameSpec::branch(
                    &context,
                    1,
                    0,
                    context.fields().joint_algorithms[0],
                    &owned
                )
                .is_err()
            );
            if !vector {
                let values = vec![vec![0x43; 64]; context.fields().joint_algorithms.len()];
                let expected = DeepFoldFrame::new(&context, 0, &values)
                    .unwrap()
                    .to_bytes()
                    .unwrap();
                assert_eq!(
                    OwnedFrameSpec::fold(&context, 0, &values)
                        .unwrap()
                        .to_bytes(None)
                        .unwrap(),
                    expected
                );
            }
            assert!(scope.counts().is_empty());
            assert!(scope.physical_counts().is_empty());
        }
    }
}
