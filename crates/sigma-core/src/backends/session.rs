//! One lazy scheduling session per evaluation, never shared across evaluations.

use std::any::Any;

use crate::{
    Result, error::backend_error, instrumentation::ParallelObservations,
    rounds::control::CancellationToken,
};

use super::{
    branches::{
        DeepBranchBackend, DeepBranchResult, DeepBranchTask, SerialDeepBranchBackend,
        validate_results, validate_tasks,
    },
    process::{ProcessDeepBranchBackend, ProcessPool},
    thread::{ThreadDeepBranchBackend, WorkerPool},
};

enum Executor<'a> {
    Serial(&'a dyn DeepBranchBackend),
    Threads {
        workers: usize,
        pool: Option<WorkerPool>,
    },
    Processes {
        backend: ProcessDeepBranchBackend,
        pool: Option<ProcessPool>,
    },
    External(&'a dyn DeepBranchBackend),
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
            Executor::Threads {
                workers: threads.workers(),
                pool: None,
            }
        } else if let Some(processes) = native.downcast_ref::<ProcessDeepBranchBackend>() {
            Executor::Processes {
                backend: processes.clone(),
                pool: None,
            }
        } else {
            Executor::External(backend)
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
            Executor::External(backend) => {
                let results = backend.execute(tasks)?;
                self.cancellation.raise_if_cancelled()?;
                validate_results(tasks, results, false)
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
        self.cancellation.raise_if_cancelled()?;
        let observations = ParallelObservations::reserve(tasks)?;
        let requests = observations.requests(tasks)?;
        let responses = match &mut self.executor {
            Executor::Threads { workers, pool } => {
                if pool.is_none() {
                    *pool = Some(WorkerPool::native_threads((*workers).min(tasks.len()))?);
                }
                pool.as_mut().expect("initialized threads").execute(
                    round,
                    tasks,
                    &requests,
                    self.cancellation,
                )?
            }
            Executor::Processes { backend, pool } => {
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
                    self.cancellation,
                )?
            }
            _ => unreachable!("parallel batch requires a native parallel executor"),
        };
        let mut results = Vec::with_capacity(responses.len());
        for response in responses {
            let mut result = response.result?;
            result.set_observations(response.observations);
            results.push(result);
        }
        self.cancellation.raise_if_cancelled()?;
        Ok((results, observations))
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
            Executor::Serial(backend) | Executor::External(backend) => backend.execute(tasks),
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
            Executor::Threads { pool, .. } => pool.take().map_or(Ok(()), |mut pool| pool.close()),
            Executor::Processes { pool, .. } => pool.take().map_or(Ok(()), |mut pool| pool.close()),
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
