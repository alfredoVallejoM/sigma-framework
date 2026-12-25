use std::{any::Any, sync::Arc};

use subtle::ConstantTimeEq;

use crate::{
    Error, Result,
    crypto::primitives::hash_bytes,
    instrumentation::{OracleInput, PrimitiveCount},
    spec::ids::{ALGORITHM_OUTPUT_SIZE, AlgorithmId, DomainId},
};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct DeepBranchTask {
    position: u16,
    algorithm: AlgorithmId,
    frame: Arc<Vec<u8>>,
    domain: DomainId,
}

impl DeepBranchTask {
    pub fn new(
        position: u16,
        algorithm: AlgorithmId,
        frame: Vec<u8>,
        domain: DomainId,
    ) -> Result<Self> {
        if frame.is_empty() {
            return Err(Error::InvalidInput("branch frame must be non-empty"));
        }
        Ok(Self {
            position,
            algorithm,
            frame: Arc::new(frame),
            domain,
        })
    }

    pub fn position(&self) -> u16 {
        self.position
    }
    pub fn algorithm(&self) -> AlgorithmId {
        self.algorithm
    }
    pub fn frame(&self) -> &[u8] {
        &self.frame
    }
    pub fn domain(&self) -> DomainId {
        self.domain
    }
}

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct DeepBranchResult {
    position: u16,
    value: Vec<u8>,
    observations: super::ipc::TaskObservations,
}

impl DeepBranchResult {
    pub fn new(position: u16, value: Vec<u8>) -> Result<Self> {
        if value.is_empty() {
            return Err(Error::InvalidInput("branch value must be non-empty"));
        }
        Ok(Self {
            position,
            value,
            observations: super::ipc::TaskObservations::default(),
        })
    }

    pub fn position(&self) -> u16 {
        self.position
    }
    pub fn value(&self) -> &[u8] {
        &self.value
    }

    pub(crate) fn into_value(self) -> Vec<u8> {
        self.value
    }

    pub fn primitive_counts(&self) -> &[PrimitiveCount] {
        &self.observations.compatibility
    }
    pub fn physical_counts(&self) -> &[PrimitiveCount] {
        &self.observations.physical
    }
    pub fn oracle_inputs(&self) -> &[OracleInput] {
        &self.observations.inputs
    }

    pub(crate) fn set_observations(&mut self, observations: super::ipc::TaskObservations) {
        self.observations = observations;
    }
    pub(crate) fn take_observations(&mut self) -> super::ipc::TaskObservations {
        std::mem::take(&mut self.observations)
    }
}

pub trait DeepBranchBackend: Any {
    fn name(&self) -> &str;
    fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>>;
}

type SchedulerOperation = dyn Fn(&[DeepBranchTask]) -> Result<Vec<DeepBranchResult>>;

/// Compatibility accounting adapter for the original Python scheduler boundary.
/// Its results are always recomputed, just like every other external backend.
#[doc(hidden)]
pub struct BuiltinSchedulerBackend {
    operation: Box<SchedulerOperation>,
}

impl BuiltinSchedulerBackend {
    pub fn new(
        operation: impl Fn(&[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> + 'static,
    ) -> Self {
        Self {
            operation: Box::new(operation),
        }
    }
}

impl DeepBranchBackend for BuiltinSchedulerBackend {
    fn name(&self) -> &str {
        "python-builtin-scheduler"
    }
    fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        (self.operation)(tasks)
    }
}

#[derive(Clone, Copy, Debug, Default)]
pub struct SerialDeepBranchBackend;

impl DeepBranchBackend for SerialDeepBranchBackend {
    fn name(&self) -> &str {
        "serial"
    }

    fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        tasks.iter().map(evaluate_task).collect()
    }
}

pub static SERIAL_DEEP_BRANCH_BACKEND: SerialDeepBranchBackend = SerialDeepBranchBackend;

fn evaluate_task(task: &DeepBranchTask) -> Result<DeepBranchResult> {
    DeepBranchResult::new(
        task.position,
        hash_bytes(task.algorithm, task.domain, &task.frame)?.to_vec(),
    )
}

pub fn execute_deep_tasks(
    backend: &dyn DeepBranchBackend,
    tasks: &[DeepBranchTask],
) -> Result<Vec<Vec<u8>>> {
    Ok(super::session::execute_validated_once(backend, tasks)?
        .into_iter()
        .map(|result| result.value)
        .collect())
}

pub(crate) fn validate_tasks(tasks: &[DeepBranchTask]) -> Result<()> {
    if tasks.is_empty()
        || tasks
            .iter()
            .enumerate()
            .any(|(index, task)| usize::from(task.position) != index)
    {
        return Err(Error::InvalidInput(
            "branch task positions must be canonical",
        ));
    }
    Ok(())
}

pub(crate) fn validate_results(
    tasks: &[DeepBranchTask],
    mut results: Vec<DeepBranchResult>,
    trusted: bool,
) -> Result<Vec<DeepBranchResult>> {
    if results.len() != tasks.len() {
        return Err(Error::InvalidState(
            "backend returned incomplete component set",
        ));
    }
    results.sort_by_key(|result| result.position);
    for (index, result) in results.iter().enumerate() {
        if usize::from(result.position) != index {
            return Err(Error::InvalidState(
                "backend returned duplicate or unexpected component",
            ));
        }
        if result.value.len() != ALGORITHM_OUTPUT_SIZE {
            return Err(Error::InvalidState(
                "backend returned invalid component width",
            ));
        }
    }
    // Native trust comes from the concrete type; an extension cannot opt in by name.
    if !trusted {
        for (result, task) in results.iter().zip(tasks) {
            let expected = evaluate_task(task)?;
            if !bool::from(result.value.ct_eq(&expected.value)) {
                return Err(Error::InvalidState("backend returned incorrect component"));
            }
        }
    }
    Ok(results)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tasks() -> Vec<DeepBranchTask> {
        [
            AlgorithmId::Sha512,
            AlgorithmId::Sha3_512,
            AlgorithmId::Blake2b512,
            AlgorithmId::Shake256_512,
        ]
        .into_iter()
        .enumerate()
        .map(|(position, algorithm)| {
            DeepBranchTask::new(
                position as u16,
                algorithm,
                b"branch-test".to_vec(),
                DomainId::HistoryDeepBranchFrame,
            )
            .unwrap()
        })
        .collect()
    }

    struct Extension(u8);
    impl DeepBranchBackend for Extension {
        fn name(&self) -> &str {
            "serial"
        }
        fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
            let mut rows = SERIAL_DEEP_BRANCH_BACKEND.execute(tasks)?;
            match self.0 {
                0 => rows.reverse(),
                1 => {
                    rows.pop();
                }
                2 => rows[1] = rows[0].clone(),
                3 => rows[0].position = 42,
                4 => rows[0].value.truncate(1),
                5 => rows[0].value[0] ^= 1,
                _ => return Err(Error::InvalidState("external failure")),
            }
            Ok(rows)
        }
    }

    #[test]
    fn canonical_values_are_sorted_and_external_names_do_not_grant_trust() {
        let tasks = tasks();
        let expected = execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, &tasks).unwrap();
        assert_eq!(execute_deep_tasks(&Extension(0), &tasks).unwrap(), expected);
        for kind in 1..=6 {
            assert!(
                execute_deep_tasks(&Extension(kind), &tasks).is_err(),
                "extension {kind}"
            );
        }
    }

    #[test]
    fn scheduler_adapter_cannot_supply_unchecked_values() {
        let tasks = tasks();
        let forged = BuiltinSchedulerBackend::new(|tasks| {
            tasks
                .iter()
                .map(|task| DeepBranchResult::new(task.position(), vec![17; 64]))
                .collect()
        });
        assert!(execute_deep_tasks(&forged, &tasks).is_err());

        let expected = execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, &tasks).unwrap();
        let honest =
            BuiltinSchedulerBackend::new(|tasks| SERIAL_DEEP_BRANCH_BACKEND.execute(tasks));
        let counters = crate::instrumentation::count_primitives();
        let capture = crate::instrumentation::capture_oracle_inputs(4096);
        assert_eq!(execute_deep_tasks(&honest, &tasks).unwrap(), expected);
        assert_eq!(
            counters.counts().iter().map(|row| row.calls).sum::<u64>(),
            4
        );
        assert_eq!(
            counters
                .physical_counts()
                .iter()
                .map(|row| row.calls)
                .sum::<u64>(),
            8
        );
        assert_eq!(capture.records().len(), 4);
    }

    #[test]
    fn invalid_tasks_are_rejected_before_backend_execution() {
        assert!(execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, &[]).is_err());
        let mut tasks = tasks();
        tasks.swap(0, 1);
        assert!(execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, &tasks).is_err());
        assert!(
            DeepBranchTask::new(
                0,
                AlgorithmId::Sha512,
                vec![],
                DomainId::HistoryDeepBranchFrame
            )
            .is_err()
        );
    }
}
