//! Owned immutable results. All field bytes are frozen before publication.

use sigma_core::{
    Suite,
    instrumentation::{OracleInput, PrimitiveCount},
    outputs::{Digest, ExplicitAuditEvidence, digest_from_evaluation, verify_prepared},
    rounds::trajectory::Evaluation,
    spec::ids::AlgorithmId,
};

use crate::status::{self, ARGUMENT, FfiResult, RANGE, STATE};

pub(crate) const FLAG_TRACE: u32 = 1;
pub(crate) const FLAG_COUNTS: u32 = 2;
pub(crate) const FLAG_CAPTURE: u32 = 4;
pub(crate) const FLAG_AUDIT: u32 = 8;

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct ResultInfo {
    pub suite: u16,
    pub target_round: u64,
    pub state_count: u64,
    pub message_bytes: u64,
    pub flags: u32,
}

struct FrozenTrace {
    init_plan: Vec<u8>,
    histories: Vec<Vec<u8>>,
    states: Vec<Vec<u8>>,
    plans: Vec<Vec<u8>>,
    branches: Option<Vec<Vec<Vec<u8>>>>,
    source_id: [u8; 32],
}

struct FrozenFields {
    wire: Vec<u8>,
    context: Vec<u8>,
    header: Vec<u8>,
    window: Vec<u8>,
    parameters: Vec<u8>,
    binding: Option<Vec<u8>>,
    audit_wire: Option<Vec<u8>>,
    trace: Option<FrozenTrace>,
}

pub(crate) struct ResultData {
    digest: Digest,
    evaluation: Option<Evaluation>,
    explicit: Option<ExplicitAuditEvidence>,
    fields: FrozenFields,
    counts: Option<Vec<PrimitiveCount>>,
    capture: Option<Vec<OracleInput>>,
}

impl ResultData {
    pub(crate) fn evaluation(&self) -> FfiResult<&Evaluation> {
        self.evaluation.as_ref().ok_or(STATE)
    }
    pub(crate) fn digest(&self) -> &Digest {
        &self.digest
    }
    pub(crate) fn explicit(&self) -> Option<&ExplicitAuditEvidence> {
        self.explicit.as_ref()
    }

    pub(crate) fn evaluated(evaluation: Evaluation, audit: bool) -> FfiResult<Self> {
        let digest = digest_from_evaluation(&evaluation).map_err(status::core)?;
        let explicit = audit
            .then(|| {
                ExplicitAuditEvidence::new(digest.clone(), evaluation.prepared().binding().clone())
            })
            .transpose()
            .map_err(status::core)?;
        Self::new(digest, Some(evaluation), explicit)
    }

    pub(crate) fn evaluated_for_python(evaluation: Evaluation, audit: bool) -> FfiResult<Self> {
        // Python evaluate exposes an Evaluation; its caller requests Digest later.
        sigma_core::instrumentation::without_compatibility(|| Self::evaluated(evaluation, audit))
    }

    pub(crate) fn inspect(kind: u32, wire: &[u8]) -> FfiResult<Self> {
        match kind {
            1 => Self::new(Digest::from_bytes(wire).map_err(status::core)?, None, None),
            2 => {
                let explicit = ExplicitAuditEvidence::from_bytes(wire).map_err(status::core)?;
                Self::new(explicit.digest().clone(), None, Some(explicit))
            }
            _ => Err(ARGUMENT),
        }
    }

    fn new(
        digest: Digest,
        evaluation: Option<Evaluation>,
        explicit: Option<ExplicitAuditEvidence>,
    ) -> FfiResult<Self> {
        let binding = if let Some(evidence) = &explicit {
            Some(evidence.binding().to_bytes().map_err(status::core)?)
        } else if let Some(evaluation) = evaluation.as_ref().filter(|value| value.trace().is_some())
        {
            Some(
                evaluation
                    .prepared()
                    .binding()
                    .to_bytes()
                    .map_err(status::core)?,
            )
        } else {
            None
        };
        let trace = evaluation
            .as_ref()
            .and_then(|evaluation| evaluation.trace().map(|trace| (evaluation, trace)))
            .map(|(evaluation, trace)| {
                Ok::<_, sigma_core::Error>(FrozenTrace {
                    init_plan: trace.init_layout().to_bytes()?,
                    histories: trace
                        .histories()
                        .iter()
                        .map(|value| value.to_bytes())
                        .collect::<sigma_core::Result<_>>()?,
                    states: trace.states().to_vec(),
                    plans: trace
                        .round_layouts()
                        .iter()
                        .map(|value| value.to_bytes())
                        .collect::<sigma_core::Result<_>>()?,
                    branches: (evaluation.context().fields().suite_id != Suite::Wide)
                        .then(|| trace.branch_outputs().to_vec()),
                    source_id: *evaluation.prepared().source_sha256(),
                })
            })
            .transpose()
            .map_err(status::core)?;
        let fields = FrozenFields {
            wire: digest.to_bytes().map_err(status::core)?,
            context: digest.context().to_bytes().map_err(status::core)?,
            header: digest.header().to_bytes().map_err(status::core)?,
            window: digest.window().to_bytes().map_err(status::core)?,
            parameters: digest
                .header()
                .parameters()
                .to_bytes()
                .map_err(status::core)?,
            binding,
            audit_wire: explicit
                .as_ref()
                .map(|value| value.to_bytes())
                .transpose()
                .map_err(status::core)?,
            trace,
        };
        Ok(Self {
            digest,
            evaluation,
            explicit,
            fields,
            counts: None,
            capture: None,
        })
    }

    /// Attach observations only after evaluated() has performed all requested
    /// digest/envelope construction inside the caller's observation scopes.
    pub(crate) fn with_observations(
        mut self,
        counts: Option<Vec<PrimitiveCount>>,
        capture: Option<Vec<OracleInput>>,
    ) -> Self {
        self.counts = counts.map(|mut values| {
            values.sort_by_key(|value| (value.algorithm, value.domain));
            values
        });
        self.capture = capture;
        self
    }

    pub(crate) fn info(&self) -> ResultInfo {
        let parameters = self.digest.header().parameters();
        ResultInfo {
            suite: self.digest.context().fields().suite_id.into(),
            target_round: parameters.target_round(),
            state_count: parameters.state_count(),
            message_bytes: self.digest.header().cardinality().byte_length(),
            flags: (u32::from(self.fields.trace.is_some()) * FLAG_TRACE)
                | (u32::from(self.counts.is_some()) * FLAG_COUNTS)
                | (u32::from(self.capture.is_some()) * FLAG_CAPTURE)
                | (u32::from(self.explicit.is_some()) * FLAG_AUDIT),
        }
    }

    pub(crate) fn field(&self, selector: u32, index: u64, branch: u32) -> FfiResult<&[u8]> {
        match selector {
            1 => scalar(&self.fields.wire, index, branch),
            2 => scalar(&self.fields.context, index, branch),
            3 => scalar(&self.fields.header, index, branch),
            4 => scalar(&self.fields.window, index, branch),
            5 => scalar(self.fields.binding.as_deref().ok_or(STATE)?, index, branch),
            6 => indexed(
                &self.fields.trace.as_ref().ok_or(STATE)?.histories,
                index,
                branch,
            ),
            7 => indexed(
                &self.fields.trace.as_ref().ok_or(STATE)?.states,
                index,
                branch,
            ),
            8 => scalar(
                &self.fields.trace.as_ref().ok_or(STATE)?.init_plan,
                index,
                branch,
            ),
            9 => indexed(
                &self.fields.trace.as_ref().ok_or(STATE)?.plans,
                index,
                branch,
            ),
            10 => {
                let branches = self
                    .fields
                    .trace
                    .as_ref()
                    .ok_or(STATE)?
                    .branches
                    .as_ref()
                    .ok_or(STATE)?;
                let round = branches
                    .get(usize::try_from(index).map_err(|_| RANGE)?)
                    .ok_or(RANGE)?;
                round
                    .get(usize::try_from(branch).map_err(|_| RANGE)?)
                    .map(Vec::as_slice)
                    .ok_or(RANGE)
            }
            11 => scalar(
                self.fields.audit_wire.as_deref().ok_or(STATE)?,
                index,
                branch,
            ),
            12 => {
                let inputs = self.capture.as_ref().ok_or(STATE)?;
                if branch != 0 {
                    return Err(RANGE);
                }
                Ok(&inputs
                    .get(usize::try_from(index).map_err(|_| RANGE)?)
                    .ok_or(RANGE)?
                    .data)
            }
            13 => scalar(&self.fields.parameters, index, branch),
            14 => scalar(
                &self.fields.trace.as_ref().ok_or(STATE)?.source_id,
                index,
                branch,
            ),
            _ => Err(ARGUMENT),
        }
    }

    pub(crate) fn counts_len(&self) -> FfiResult<usize> {
        Ok(self.counts.as_ref().ok_or(STATE)?.len())
    }
    pub(crate) fn count(&self, index: usize) -> FfiResult<PrimitiveCount> {
        self.counts
            .as_ref()
            .ok_or(STATE)?
            .get(index)
            .copied()
            .ok_or(RANGE)
    }
    pub(crate) fn capture_len(&self) -> FfiResult<usize> {
        Ok(self.capture.as_ref().ok_or(STATE)?.len())
    }
    pub(crate) fn capture_algorithm(&self, index: usize) -> FfiResult<AlgorithmId> {
        self.capture
            .as_ref()
            .ok_or(STATE)?
            .get(index)
            .map(|value| value.algorithm)
            .ok_or(RANGE)
    }
    pub(crate) fn verify_prepared(&self, wire: &[u8]) -> FfiResult<bool> {
        let evaluation = self.evaluation.as_ref().ok_or(STATE)?;
        let digest = Digest::from_bytes(wire).map_err(status::core)?;
        verify_prepared(evaluation, &digest).map_err(status::core)
    }
    pub(crate) fn validate_trace(&self) -> FfiResult<()> {
        let evaluation = self
            .evaluation
            .as_ref()
            .filter(|value| value.trace().is_some())
            .ok_or(STATE)?;
        evaluation.validate_trace().map_err(status::core)
    }
}

fn scalar(value: &[u8], index: u64, branch: u32) -> FfiResult<&[u8]> {
    if index != 0 || branch != 0 {
        return Err(RANGE);
    }
    Ok(value)
}

fn indexed(values: &[Vec<u8>], index: u64, branch: u32) -> FfiResult<&[u8]> {
    if branch != 0 {
        return Err(RANGE);
    }
    values
        .get(usize::try_from(index).map_err(|_| RANGE)?)
        .map(Vec::as_slice)
        .ok_or(RANGE)
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        Context,
        instrumentation::{capture_oracle_inputs, count_primitives},
        rounds::evaluate::evaluate_bytes,
        spec::ids::DomainId,
    };

    fn evaluation(suite: Suite, trace: bool) -> Evaluation {
        let context = Context::for_suite(suite, b"result ownership", b"", b"").unwrap();
        evaluate_bytes(&context, b"ab\0c", None, None, trace).unwrap()
    }

    #[test]
    fn provenance_availability_and_indices_follow_the_abi() {
        let result = ResultData::evaluated(evaluation(Suite::Wide, false), false).unwrap();
        assert_eq!(result.info().flags, 0);
        assert_eq!(result.info().message_bytes, 4);
        for selector in [1, 2, 3, 4, 13] {
            assert!(!result.field(selector, 0, 0).unwrap().is_empty());
        }
        for selector in [5, 6, 7, 8, 9, 10, 11, 12, 14] {
            assert_eq!(result.field(selector, 0, 0), Err(STATE));
        }
        assert_eq!(result.field(99, 0, 0), Err(ARGUMENT));
        assert_eq!(result.field(1, 1, 0), Err(RANGE));
        assert_eq!(result.field(1, 0, 1), Err(RANGE));
        assert_eq!(result.field(5, u64::MAX, u32::MAX), Err(STATE));
        assert!(
            result
                .verify_prepared(result.field(1, 0, 0).unwrap())
                .unwrap()
        );
        assert_eq!(result.validate_trace(), Err(STATE));
        assert_eq!(result.counts_len(), Err(STATE));
        assert_eq!(result.capture_len(), Err(STATE));
        let inspected = ResultData::inspect(1, result.field(1, 0, 0).unwrap()).unwrap();
        assert_eq!(inspected.verify_prepared(&[]), Err(STATE));
        assert_eq!(inspected.validate_trace(), Err(STATE));
        assert_eq!(inspected.info(), result.info());
        assert!(matches!(ResultData::inspect(0, &[]), Err(ARGUMENT)));
    }

    #[test]
    fn trace_audit_and_observations_are_independent_owned_fields() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let evaluation = evaluation(suite, true);
            let rounds =
                evaluation.parameters().target_round() + evaluation.parameters().state_count() - 1;
            let expected_wire = digest_from_evaluation(&evaluation)
                .unwrap()
                .to_bytes()
                .unwrap();
            let result = ResultData::evaluated(evaluation, true)
                .unwrap()
                .with_observations(
                    Some(vec![PrimitiveCount {
                        algorithm: AlgorithmId::Sha512,
                        domain: DomainId::InitFrame,
                        calls: 1,
                        input_bytes: 10,
                        output_bytes: 64,
                    }]),
                    Some(vec![OracleInput {
                        algorithm: AlgorithmId::Sha3_512,
                        data: b"owned input".to_vec(),
                    }]),
                );
            assert_eq!(result.info().flags, 15);
            assert_eq!(result.field(1, 0, 0).unwrap(), expected_wire);
            assert_eq!(result.field(14, 0, 0).unwrap().len(), 32);
            assert!(result.validate_trace().is_ok());
            assert!(result.verify_prepared(&expected_wire).unwrap());
            for index in 0..=rounds {
                assert!(!result.field(6, index, 0).unwrap().is_empty());
                assert!(!result.field(7, index, 0).unwrap().is_empty());
            }
            assert_eq!(result.field(7, rounds + 1, 0), Err(RANGE));
            for index in 0..rounds {
                assert!(!result.field(9, index, 0).unwrap().is_empty());
            }
            assert_eq!(result.field(9, rounds, 0), Err(RANGE));
            if suite == Suite::Wide {
                assert_eq!(result.field(10, 0, 0), Err(STATE));
            } else {
                for branch in 0..4 {
                    assert_eq!(result.field(10, rounds - 1, branch).unwrap().len(), 64);
                }
                assert_eq!(result.field(10, 0, 4), Err(RANGE));
            }
            assert_eq!(result.counts_len(), Ok(1));
            assert_eq!(result.count(1), Err(RANGE));
            assert_eq!(result.capture_len(), Ok(1));
            assert_eq!(result.capture_algorithm(0), Ok(AlgorithmId::Sha3_512));
            assert_eq!(result.capture_algorithm(1), Err(RANGE));
            assert_eq!(result.field(12, 0, 0).unwrap(), b"owned input");
            let inspected = ResultData::inspect(2, result.field(11, 0, 0).unwrap()).unwrap();
            assert_eq!(inspected.info().flags, FLAG_AUDIT);
            assert_eq!(inspected.field(1, 0, 0).unwrap(), expected_wire);
            assert_eq!(
                inspected.field(5, 0, 0).unwrap(),
                result.field(5, 0, 0).unwrap()
            );
            assert_eq!(inspected.field(14, 0, 0), Err(STATE));
            assert_eq!(inspected.verify_prepared(&expected_wire), Err(STATE));
        }
    }

    #[test]
    fn construction_observations_attach_late_and_copy_queries_do_no_primitive_work() {
        let counter = count_primitives();
        let capture = capture_oracle_inputs(8 << 20);
        let evaluation = evaluation(Suite::Deep, true);
        let before = counter.counts();
        let result = ResultData::evaluated(evaluation, true).unwrap();
        let after = counter.counts();
        let parameters = |values: &[PrimitiveCount]| {
            values
                .iter()
                .filter(|value| value.domain == DomainId::ParameterDerivation)
                .map(|value| value.calls)
                .sum::<u64>()
        };
        assert_eq!(parameters(&after), parameters(&before) + 1);
        let result = result.with_observations(Some(after), Some(capture.records()));
        drop(capture);
        drop(counter);
        let counter = count_primitives();
        let capture = capture_oracle_inputs(0);
        for _ in 0..2 {
            for selector in [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14] {
                result.field(selector, 0, 0).unwrap();
            }
            result.info();
            result.counts_len().unwrap();
            result.count(0).unwrap();
            result.capture_len().unwrap();
            result.capture_algorithm(0).unwrap();
        }
        assert!(counter.counts().is_empty());
        assert!(counter.physical_counts().is_empty());
        assert!(capture.records().is_empty());
    }
}
