//! Evaluation-owned native threads. Queues hold at most one task per worker.

use std::{
    panic::{AssertUnwindSafe, catch_unwind},
    sync::mpsc::{self, Receiver, RecvTimeoutError, SyncSender},
    thread::{self, JoinHandle},
    time::Duration,
};

use crate::{Error, Result, rounds::control::CancellationToken};

use super::{
    branches::{DeepBranchBackend, DeepBranchResult, DeepBranchTask},
    ipc::{ObservationRequest, WorkerRequest, WorkerResponse, evaluate_request, validate_response},
};

pub const MAX_DEEP_WORKERS: u16 = 64;

pub(crate) fn resolve_workers(workers: u16) -> Result<usize> {
    if workers > MAX_DEEP_WORKERS {
        return Err(Error::InvalidInput(
            "parallel worker count must be between 1 and 64",
        ));
    }
    Ok(if workers == 0 {
        thread::available_parallelism()
            .map_or(1, usize::from)
            .min(usize::from(MAX_DEEP_WORKERS))
    } else {
        usize::from(workers)
    })
}

#[derive(Clone, Debug)]
pub struct ThreadDeepBranchBackend {
    workers: usize,
}

impl ThreadDeepBranchBackend {
    pub fn new(workers: u16) -> Result<Self> {
        Ok(Self {
            workers: resolve_workers(workers)?,
        })
    }
    pub fn workers(&self) -> usize {
        self.workers
    }
}

impl Default for ThreadDeepBranchBackend {
    fn default() -> Self {
        Self::new(0).expect("automatic worker selection is valid")
    }
}

impl DeepBranchBackend for ThreadDeepBranchBackend {
    fn name(&self) -> &str {
        "thread"
    }
    fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        super::session::execute_once(self, tasks)
    }
}

pub(crate) type Executor =
    Box<dyn FnMut(&WorkerRequest, &CancellationToken) -> Result<WorkerResponse> + Send>;

struct Job {
    task_index: usize,
    request: WorkerRequest,
}
struct Completion {
    worker: usize,
    task_index: usize,
    response: Result<WorkerResponse>,
}

/// Also drives process pipes: every controller drains its response while others send.
pub(crate) struct WorkerPool {
    senders: Vec<SyncSender<Job>>,
    threads: Vec<JoinHandle<()>>,
    completed: Receiver<Completion>,
    stop: CancellationToken,
    next_request: u64,
    failed: bool,
}

impl WorkerPool {
    #[cfg(test)]
    pub(crate) fn worker_thread_ids(&self) -> Vec<std::thread::ThreadId> {
        self.threads
            .iter()
            .map(|worker| worker.thread().id())
            .collect()
    }

    pub(crate) fn native_threads(count: usize) -> Result<Self> {
        Self::new(
            (0..count)
                .map(|_| {
                    Box::new(|request: &WorkerRequest, stop: &CancellationToken| {
                        Ok(evaluate_request(request, stop))
                    }) as Executor
                })
                .collect(),
        )
    }

    pub(crate) fn new(executors: Vec<Executor>) -> Result<Self> {
        if executors.is_empty() || executors.len() > usize::from(MAX_DEEP_WORKERS) {
            return Err(Error::InvalidInput("invalid native pool size"));
        }
        let (completed_tx, completed) = mpsc::channel();
        let mut pool = Self {
            senders: Vec::new(),
            threads: Vec::new(),
            completed,
            stop: CancellationToken::new(),
            next_request: 0,
            failed: false,
        };
        for (worker, mut executor) in executors.into_iter().enumerate() {
            let (sender, jobs) = mpsc::sync_channel::<Job>(1);
            let completed = completed_tx.clone();
            let stop = pool.stop.clone();
            let handle = thread::Builder::new()
                .name(format!("sigma-branch-{worker}"))
                .spawn(move || {
                    while let Ok(job) = jobs.recv() {
                        if stop.cancelled() {
                            break;
                        }
                        let response = catch_unwind(AssertUnwindSafe(|| {
                            let response = executor(&job.request, &stop)?;
                            validate_response(&job.request, &response)?;
                            Ok(response)
                        }))
                        .unwrap_or(Err(Error::InvalidState("native worker panicked")));
                        if completed
                            .send(Completion {
                                worker,
                                task_index: job.task_index,
                                response,
                            })
                            .is_err()
                        {
                            break;
                        }
                    }
                })?;
            pool.senders.push(sender);
            pool.threads.push(handle);
        }
        Ok(pool)
    }

    fn dispatch(
        &mut self,
        worker: usize,
        index: usize,
        round: u64,
        task: &DeepBranchTask,
        observations: ObservationRequest,
    ) -> Result<()> {
        let request = self.next_request;
        self.next_request = request
            .checked_add(1)
            .ok_or(Error::LimitExceeded("native request identifier overflow"))?;
        self.senders[worker]
            .send(Job {
                task_index: index,
                request: WorkerRequest {
                    request,
                    round,
                    task: task.clone(),
                    observations,
                },
            })
            .map_err(|_| Error::InvalidState("native worker channel closed"))
    }

    pub(crate) fn execute(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
        observations: &[ObservationRequest],
        cancellation: &CancellationToken,
    ) -> Result<Vec<WorkerResponse>> {
        if self.failed || self.stop.cancelled() {
            return Err(Error::InvalidState("native pool is closed"));
        }
        let result = self.execute_inner(round, tasks, observations, cancellation);
        if result.is_err() {
            self.failed = true;
            self.stop.cancel();
        }
        result
    }

    fn execute_inner(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
        observations: &[ObservationRequest],
        cancellation: &CancellationToken,
    ) -> Result<Vec<WorkerResponse>> {
        cancellation.raise_if_cancelled()?;
        if tasks.is_empty() || tasks.len() != observations.len() {
            return Err(Error::InvalidInput("invalid native task batch"));
        }
        let initial = self.senders.len().min(tasks.len());
        let mut next = initial;
        for worker in 0..initial {
            self.dispatch(worker, worker, round, &tasks[worker], observations[worker])?;
        }
        let mut responses: Vec<Option<WorkerResponse>> = (0..tasks.len()).map(|_| None).collect();
        let mut remaining = tasks.len();
        while remaining != 0 {
            cancellation.raise_if_cancelled()?;
            let completion = match self.completed.recv_timeout(Duration::from_millis(10)) {
                Ok(completion) => completion,
                Err(RecvTimeoutError::Timeout) => continue,
                Err(RecvTimeoutError::Disconnected) => {
                    return Err(Error::InvalidState("native response channel closed"));
                }
            };
            if completion.worker >= initial
                || completion.task_index >= tasks.len()
                || responses[completion.task_index].is_some()
            {
                return Err(Error::InvalidState(
                    "duplicate or unexpected native response",
                ));
            }
            let response = completion.response?;
            responses[completion.task_index] = Some(WorkerResponse {
                result: Ok(response.result?),
                ..response
            });
            remaining -= 1;
            if next < tasks.len() {
                self.dispatch(
                    completion.worker,
                    next,
                    round,
                    &tasks[next],
                    observations[next],
                )?;
                next += 1;
            }
        }
        cancellation.raise_if_cancelled()?;
        Ok(responses
            .into_iter()
            .map(|item| item.expect("all native responses received"))
            .collect())
    }
    pub(crate) fn close(&mut self) -> Result<()> {
        self.stop.cancel();
        self.senders.clear();
        let mut result = Ok(());
        for thread in self.threads.drain(..) {
            if thread.join().is_err() && result.is_ok() {
                result = Err(Error::InvalidState(
                    "native worker thread failed during close",
                ));
            }
        }
        result
    }
}

impl Drop for WorkerPool {
    fn drop(&mut self) {
        let _ = self.close();
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::spec::ids::{AlgorithmId, DomainId};
    use std::{
        collections::HashSet,
        sync::{Arc, Mutex},
    };

    #[test]
    fn workers_are_validated_and_auto_is_bounded() {
        assert!((1..=64).contains(&ThreadDeepBranchBackend::default().workers()));
        assert_eq!(ThreadDeepBranchBackend::new(1).unwrap().workers(), 1);
        assert_eq!(ThreadDeepBranchBackend::new(64).unwrap().workers(), 64);
        assert!(ThreadDeepBranchBackend::new(65).is_err());
        assert!(ThreadDeepBranchBackend::new(u16::MAX).is_err());
    }

    #[test]
    fn pool_reuses_threads_orders_delivery_and_closes_explicitly() {
        let identities = Arc::new(Mutex::new(Vec::new()));
        let executors = (0..2)
            .map(|worker| {
                let identities = identities.clone();
                Box::new(move |request: &WorkerRequest, stop: &CancellationToken| {
                    identities.lock().unwrap().push(thread::current().id());
                    if worker == 0 {
                        thread::sleep(Duration::from_millis(2));
                    }
                    Ok(evaluate_request(request, stop))
                }) as Executor
            })
            .collect();
        let tasks = (0..8)
            .map(|position| {
                DeepBranchTask::new(
                    position,
                    AlgorithmId::Sha512,
                    vec![position as u8; 20],
                    DomainId::HistoryDeepBranchFrame,
                )
                .unwrap()
            })
            .collect::<Vec<_>>();
        let requests = vec![ObservationRequest::default(); tasks.len()];
        let cancellation = CancellationToken::new();
        let mut pool = WorkerPool::new(executors).unwrap();
        for round in 0..2 {
            let results = pool
                .execute(round, &tasks, &requests, &cancellation)
                .unwrap();
            assert!(
                results
                    .iter()
                    .enumerate()
                    .all(|(index, item)| usize::from(item.position) == index)
            );
            assert!(results.iter().all(|item| item.round == round));
        }
        assert_eq!(identities.lock().unwrap().len(), 16);
        assert_eq!(
            identities
                .lock()
                .unwrap()
                .iter()
                .collect::<HashSet<_>>()
                .len(),
            2
        );
        pool.close().unwrap();
        assert!(pool.threads.is_empty());
        assert!(pool.execute(2, &tasks, &requests, &cancellation).is_err());
    }

    #[test]
    fn native_failure_poisoning_cancels_pending_work_and_closes() {
        let mut pool = WorkerPool::new(vec![Box::new(|_, _| {
            Err(Error::InvalidState("test failure"))
        })])
        .unwrap();
        let tasks = [DeepBranchTask::new(
            0,
            AlgorithmId::Sha512,
            vec![1],
            DomainId::HistoryDeepBranchFrame,
        )
        .unwrap()];
        let requests = [ObservationRequest::default()];
        let cancellation = CancellationToken::new();
        assert!(pool.execute(0, &tasks, &requests, &cancellation).is_err());
        assert!(pool.execute(1, &tasks, &requests, &cancellation).is_err());
        pool.close().unwrap();
    }

    #[test]
    fn cancellation_wakes_waiter_and_closes_in_flight_controller() {
        use std::sync::atomic::{AtomicBool, Ordering};
        let started = Arc::new(AtomicBool::new(false));
        let signal = started.clone();
        let mut pool = WorkerPool::new(vec![Box::new(move |_, stop| {
            signal.store(true, Ordering::Release);
            while !stop.cancelled() {
                thread::yield_now();
            }
            Err(Error::Cancelled)
        })])
        .unwrap();
        let cancellation = CancellationToken::new();
        let cancel = cancellation.clone();
        let controller = thread::spawn(move || {
            while !started.load(Ordering::Acquire) {
                thread::yield_now();
            }
            cancel.cancel();
        });
        let tasks = [DeepBranchTask::new(
            0,
            AlgorithmId::Sha512,
            vec![1],
            DomainId::HistoryDeepBranchFrame,
        )
        .unwrap()];
        assert!(matches!(
            pool.execute(0, &tasks, &[ObservationRequest::default()], &cancellation),
            Err(Error::Cancelled)
        ));
        controller.join().unwrap();
        pool.close().unwrap();
    }
}
