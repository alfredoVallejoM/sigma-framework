//! Explicit wire numbers, kept separate for each identifier space.

use crate::{Error, Result};

macro_rules! identifiers {
    ($name:ident { $($variant:ident = $value:expr),+ $(,)? }) => {
        #[derive(Clone, Copy, Debug, Eq, Hash, Ord, PartialEq, PartialOrd)]
        #[repr(u16)]
        pub enum $name { $($variant = $value),+ }

        impl TryFrom<u16> for $name {
            type Error = Error;
            fn try_from(value: u16) -> Result<Self> {
                match value {
                    $($value => Ok(Self::$variant),)+
                    _ => Err(Error::Decode(concat!("unknown ", stringify!($name)))),
                }
            }
        }

        impl From<$name> for u16 {
            fn from(value: $name) -> Self { value as u16 }
        }
    };
}

identifiers!(Suite { Wide = 0x0321, Deep = 0x0323, DeepVector = 0x0324 });
identifiers!(EvidenceId { ExplicitAudit = 0x0302 });
identifiers!(AlgorithmId { Sha512 = 0x0001, Sha3_512 = 0x0002, Blake2b512 = 0x0003, Shake256_512 = 0x0004 });
identifiers!(InputProfileId { CanonicalBytes = 0x0301 });
identifiers!(AnchorProfileId { StreamWide = 0x0301 });
identifiers!(RoundProfileId { WideOnce = 0x0301, Deep = 0x0302, DeepVector = 0x0303 });
identifiers!(OutputProfileId { ImplicitJ = 0x0301, ExplicitBinding = 0x0302 });
identifiers!(CardinalityProfileId { ByteLength = 0x0301 });
identifiers!(JointProfileId { Vector = 0x0301 });
identifiers!(LayoutProfileId { Shake256Rejection = 0x0301, Shake256HistoryRejection = 0x0321 });
identifiers!(TrajectoryProfileId { BindingDerived = 0x0301, HistoryFeedback = 0x0321 });
identifiers!(BindingFieldId { Anchor = 0x0301, Cardinality = 0x0302, LengthSignature = 0x0303, JointSignature = 0x0304 });
identifiers!(RoundBindingFieldId { Anchor = 0x0301, Cardinality = 0x0302, LengthSignature = 0x0303, JointSignature = 0x0304, History = 0x0305 });
identifiers!(LayoutKind { Init = 0x0301, Round = 0x0302 });
identifiers!(DomainId {
    AnchorBranch = 0x0301,
    AnchorEnd = 0x0302,
    LengthSignature = 0x0303,
    JointSignature = 0x0304,
    ParameterDerivation = 0x0305,
    LayoutInit = 0x0306,
    LayoutRound = 0x0307,
    InitFrame = 0x0308,
    RoundFrame = 0x0309,
    BindingField = 0x030A,
    PublicHeader = 0x030B,
    Evidence = 0x030C,
    DeepBranchFrame = 0x030D,
    VectorRoundFrame = 0x030E,
    ExplicitEvidence = 0x030F,
    DeepFold = 0x0310,
    SignedCommitment = 0x0311,
    KdfBinding = 0x0312,
    KdfFinalKey = 0x0313,
    PowChallenge = 0x0314,
    PowNonce = 0x0315,
    PowPredicate = 0x0316,
    HistorySeed = 0x0317,
    HistoryStep = 0x0318,
    HistoryLayoutRound = 0x0319,
    HistoryRoundFrame = 0x031A,
    HistoryVectorRoundFrame = 0x031B,
    HistoryDeepBranchFrame = 0x031C,
    HistoryDeepFold = 0x031D,
    HistoryBindingField = 0x031F,
});

pub const ALGORITHM_OUTPUT_SIZE: usize = 64;
