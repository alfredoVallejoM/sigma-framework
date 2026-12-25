//! One lazy scheduling session per evaluation, never shared across evaluations.

use std::any::Any;

use crate::{
    Result,
    error::backend_error,
    instrumentation::{ParallelObservations, without_compatibility},
    rounds::control::CancellationToken,
};

use super::{
    branches::{
        BuiltinSchedulerBackend, DeepBranchBackend, DeepBranchResult, DeepBranchTask,
        SerialDeepBranchBackend, validate_results, validate_tasks,
    },
    process::{ProcessDeepBranchBackend, ProcessPool},
    thread::{ThreadDeepBranchBackend, WorkerPool},
};

enum Executor<'a> {
    Serial(&'a dyn DeepBranchBackend),
    Parallel(ParallelExecutor),
    External {
        backend: &'a dyn DeepBranchBackend,
        compatibility_boundary: bool,
    },
}

// Pool ownership is shared by ordinary evaluations and the private Python session.
enum ParallelExecutor {
    Threads {
        workers: usize,
        pool: Option<WorkerPool>,
    },
    Processes {
        backend: ProcessDeepBranchBackend,
        pool: Option<ProcessPool>,
    },
}

pub(crate) struct BackendEvaluation<'a> {
    executor: Executor<'a>,
    cancellation: &'a CancellationToken,
}

impl<'a> BackendEvaluation<'a> {
    pub(crate) fn new(
        backend: &'a dyn DeepBranchBackend,
        cancellation: &'a CancellationToken,
    ) -> Self {
        let native: &dyn Any = backend;
        let executor = if native.is::<SerialDeepBranchBackend>() {
            Executor::Serial(backend)
        } else if let Some(threads) = native.downcast_ref::<ThreadDeepBranchBackend>() {
            Executor::Parallel(ParallelExecutor::Threads {
                workers: threads.workers(),
                pool: None,
            })
        } else if let Some(processes) = native.downcast_ref::<ProcessDeepBranchBackend>() {
            Executor::Parallel(ParallelExecutor::Processes {
                backend: processes.clone(),
                pool: None,
            })
        } else {
            Executor::External {
                backend,
                compatibility_boundary: native.is::<BuiltinSchedulerBackend>(),
            }
        };
        Self {
            executor,
            cancellation,
        }
    }

    pub(crate) fn execute(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
    ) -> Result<Vec<DeepBranchResult>> {
        validate_tasks(tasks)?;
        self.cancellation.raise_if_cancelled()?;
        self.execute_inner(round, tasks).map_err(backend_error)
    }

    fn execute_inner(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
    ) -> Result<Vec<DeepBranchResult>> {
        match &mut self.executor {
            Executor::Serial(backend) => validate_results(tasks, backend.execute(tasks)?, true),
            Executor::External {
                backend,
                compatibility_boundary,
            } => {
                let results = backend.execute(tasks)?;
                self.cancellation.raise_if_cancelled()?;
                let validate = || validate_results(tasks, results, false);
                if *compatibility_boundary {
                    // Preserve the Python view while counting real verification work.
                    without_compatibility(validate)
                } else {
                    validate()
                }
            }
            _ => {
                let (results, mut observations) = self.parallel_batch(round, tasks)?;
                let mut results = validate_results(tasks, results, true)?;
                self.cancellation.raise_if_cancelled()?;
                observations.merge(
                    results
                        .iter_mut()
                        .map(DeepBranchResult::take_observations)
                        .collect(),
                )?;
                Ok(results)
            }
        }
    }

    fn parallel_batch(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
    ) -> Result<(Vec<DeepBranchResult>, ParallelObservations)> {
        let Executor::Parallel(executor) = &mut self.executor else {
            unreachable!("parallel batch requires a native parallel executor");
        };
        executor.execute(round, tasks, self.cancellation)
    }

    fn execute_raw(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
    ) -> Result<Vec<DeepBranchResult>> {
        if tasks.is_empty() {
            return Ok(Vec::new());
        }
        match &self.executor {
            Executor::Serial(backend) | Executor::External { backend, .. } => {
                backend.execute(tasks)
            }
            _ => {
                let (results, _reservation) = self.parallel_batch(round, tasks)?;
                // Direct execute returns worker observations; only the wrapper merges them.
                Ok(results)
            }
        }
    }

    /// Explicit close lets successful evaluations report failed worker termination.
    pub(crate) fn finish(&mut self) -> Result<()> {
        let result = match &mut self.executor {
            Executor::Parallel(executor) => executor.finish(),
            _ => Ok(()),
        };
        result.map_err(backend_error)
    }
}

pub(crate) fn execute_once(
    backend: &dyn DeepBranchBackend,
    tasks: &[DeepBranchTask],
) -> Result<Vec<DeepBranchResult>> {
    let cancellation = CancellationToken::new();
    let mut session = BackendEvaluation::new(backend, &cancellation);
    let results = session.execute_raw(0, tasks).map_err(backend_error)?;
    session.finish()?;
    Ok(results)
}

pub(crate) fn execute_validated_once(
    backend: &dyn DeepBranchBackend,
    tasks: &[DeepBranchTask],
) -> Result<Vec<DeepBranchResult>> {
    let cancellation = CancellationToken::new();
    let mut session = BackendEvaluation::new(backend, &cancellation);
    let results = session.execute(0, tasks)?;
    session.finish()?;
    Ok(results)
}

impl ParallelExecutor {
    fn execute(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
        cancellation: &CancellationToken,
    ) -> Result<(Vec<DeepBranchResult>, ParallelObservations)> {
        cancellation.raise_if_cancelled()?;
        let observations = ParallelObservations::reserve(tasks)?;
        let requests = observations.requests(tasks)?;
        let responses = match self {
            Self::Threads { workers, pool } => {
                if pool.is_none() {
                    *pool = Some(WorkerPool::native_threads((*workers).min(tasks.len()))?);
                }
                pool.as_mut().expect("initialized threads").execute(
                    round,
                    tasks,
                    &requests,
                    cancellation,
                )?
            }
            Self::Processes { backend, pool } => {
                if pool.is_none() {
                    *pool = Some(ProcessPool::new(
                        backend,
                        backend.workers().min(tasks.len()),
                    )?);
                }
                pool.as_mut().expect("initialized processes").execute(
                    round,
                    tasks,
                    &requests,
                    cancellation,
                )?
            }
        };
        let mut results = Vec::with_capacity(responses.len());
        for response in responses {
            let mut result = response.result?;
            result.set_observations(response.observations);
            results.push(result);
        }
        cancellation.raise_if_cancelled()?;
        Ok((results, observations))
    }

    fn finish(&mut self) -> Result<()> {
        match self {
            Self::Threads { pool, .. } => pool.take().map_or(Ok(()), |mut pool| pool.close()),
            Self::Processes { pool, .. } => pool.take().map_or(Ok(()), |mut pool| pool.close()),
        }
    }
}

/// Private compatibility adapter with fully owned lazy native pool state.
#[doc(hidden)]
pub struct ParallelBackendSession {
    executor: ParallelExecutor,
    cancellation: CancellationToken,
    closed: bool,
}

impl ParallelBackendSession {
    pub fn threads(workers: u16) -> Result<Self> {
        let backend = ThreadDeepBranchBackend::new(workers)?;
        Ok(Self {
            executor: ParallelExecutor::Threads {
                workers: backend.workers(),
                pool: None,
            },
            cancellation: CancellationToken::new(),
            closed: false,
        })
    }

    pub fn processes(workers: u16, worker: impl AsRef<std::path::Path>) -> Result<Self> {
        Ok(Self {
            executor: ParallelExecutor::Processes {
                backend: ProcessDeepBranchBackend::new(workers, worker)?,
                pool: None,
            },
            cancellation: CancellationToken::new(),
            closed: false,
        })
    }

    /// Raw execution deliberately preserves empty and repeated positions.
    pub fn execute_raw(&mut self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        if self.closed {
            return Err(crate::Error::InvalidState("backend session is closed"));
        }
        if tasks.is_empty() {
            return Ok(Vec::new());
        }
        let (results, _reservation) = self
            .executor
            .execute(0, tasks, &self.cancellation)
            .map_err(backend_error)?;
        Ok(results)
    }

    pub fn execute_canonical(&mut self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        if self.closed {
            return Err(crate::Error::InvalidState("backend session is closed"));
        }
        validate_tasks(tasks)?;
        let (results, mut observations) = self
            .executor
            .execute(0, tasks, &self.cancellation)
            .map_err(backend_error)?;
        let mut results = validate_results(tasks, results, true).map_err(backend_error)?;
        observations.merge(
            results
                .iter_mut()
                .map(DeepBranchResult::take_observations)
                .collect(),
        )?;
        Ok(results)
    }

    pub fn close(&mut self) -> Result<()> {
        if self.closed {
            return Ok(());
        }
        self.closed = true;
        self.executor.finish().map_err(backend_error)
    }
}

impl Drop for ParallelBackendSession {
    fn drop(&mut self) {
        let _ = self.close();
    }
}

#[cfg(test)]
mod owned_tests {
    use super::*;
    use crate::spec::ids::{AlgorithmId, DomainId};

    #[test]
    fn persistent_session_is_lazy_reuses_actual_workers_and_never_resurrects() {
        assert!(ParallelBackendSession::threads(65).is_err());
        let mut session = ParallelBackendSession::threads(2).unwrap();
        assert!(session.execute_raw(&[]).unwrap().is_empty());
        assert!(matches!(
            &session.executor,
            ParallelExecutor::Threads { pool: None, .. }
        ));
        let tasks: Vec<_> = [b"one".as_slice(), b"two".as_slice()]
            .into_iter()
            .map(|frame| {
                DeepBranchTask::new(
                    9,
                    AlgorithmId::Sha512,
                    frame.to_vec(),
                    crate::spec::ids::DomainId::HistoryDeepBranchFrame,
                )
                .unwrap()
            })
            .collect();
        let expected = SerialDeepBranchBackend.execute(&tasks).unwrap();
        let first = session.execute_raw(&tasks).unwrap();
        assert_eq!(first, expected);
        let worker_ids = match &session.executor {
            ParallelExecutor::Threads {
                pool: Some(pool), ..
            } => pool.worker_thread_ids(),
            _ => panic!("first batch did not start native threads"),
        };
        assert_eq!(worker_ids.len(), 2);
        let second = session.execute_raw(&tasks).unwrap();
        assert_eq!(second, expected);
        assert_eq!(
            second
                .iter()
                .map(DeepBranchResult::position)
                .collect::<Vec<_>>(),
            [9, 9]
        );
        let current_ids = match &session.executor {
            ParallelExecutor::Threads {
                pool: Some(pool), ..
            } => pool.worker_thread_ids(),
            _ => panic!("second batch lost its native pool"),
        };
        assert_eq!(worker_ids, current_ids);
        session.close().unwrap();
        session.close().unwrap();
        assert!(matches!(
            session.execute_raw(&tasks),
            Err(crate::Error::InvalidState(_))
        ));
        assert!(matches!(
            &session.executor,
            ParallelExecutor::Threads { pool: None, .. }
        ));
        // The raw contract allows a noncanonical domain/position combination too.
        assert_eq!(tasks[0].domain(), DomainId::HistoryDeepBranchFrame);
    }
}
