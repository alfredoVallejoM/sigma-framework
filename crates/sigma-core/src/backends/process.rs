//! Native children with explicit executable identity and no inherited environment.

use std::{
    path::{Path, PathBuf},
    process::{Child, Command, Stdio},
};

use crate::{Error, Result, rounds::control::CancellationToken};

use super::{
    branches::{DeepBranchBackend, DeepBranchResult, DeepBranchTask},
    ipc::{ObservationRequest, WorkerResponse, read_handshake, read_response, write_request},
    thread::{Executor, WorkerPool, resolve_workers},
};

#[derive(Clone, Debug)]
pub struct ProcessDeepBranchBackend {
    workers: usize,
    worker_path: PathBuf,
}

impl ProcessDeepBranchBackend {
    /// The caller supplies the installed native worker; PATH is never searched.
    pub fn new(workers: u16, worker_path: impl AsRef<Path>) -> Result<Self> {
        let workers = resolve_workers(workers)?;
        let path = worker_path.as_ref();
        if !path.is_absolute() {
            return Err(Error::InvalidInput("native worker path must be absolute"));
        }
        let worker_path = path.canonicalize()?;
        if !worker_path.metadata()?.is_file() {
            return Err(Error::InvalidInput(
                "native worker path must be a regular file",
            ));
        }
        Ok(Self {
            workers,
            worker_path,
        })
    }
    pub fn workers(&self) -> usize {
        self.workers
    }
    pub fn worker_path(&self) -> &Path {
        &self.worker_path
    }
}

impl DeepBranchBackend for ProcessDeepBranchBackend {
    fn name(&self) -> &str {
        "process"
    }
    fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        super::session::execute_once(self, tasks)
    }
}

pub(crate) struct ProcessPool {
    controllers: Option<WorkerPool>,
    children: Vec<Child>,
    failed: bool,
}

impl ProcessPool {
    pub(crate) fn new(backend: &ProcessDeepBranchBackend, count: usize) -> Result<Self> {
        let mut pool = Self {
            controllers: None,
            children: Vec::new(),
            failed: true,
        };
        let mut executors = Vec::new();
        for _ in 0..count {
            let mut command = Command::new(&backend.worker_path);
            command
                .env_clear()
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::null());
            // A native worker needs no caller state, Python runtime, or search path.
            command.current_dir(
                backend
                    .worker_path
                    .parent()
                    .ok_or(Error::InvalidInput("invalid worker path"))?,
            );
            let child = command.spawn()?;
            pool.children.push(child);
            let child = pool.children.last_mut().expect("spawned child");
            let mut input = child
                .stdin
                .take()
                .ok_or(Error::InvalidState("worker stdin unavailable"))?;
            let mut output = child
                .stdout
                .take()
                .ok_or(Error::InvalidState("worker stdout unavailable"))?;
            let mut initialized = false;
            executors.push(Box::new(
                move |request: &super::ipc::WorkerRequest, _: &CancellationToken| {
                    if !initialized {
                        read_handshake(&mut output)?;
                        initialized = true;
                    }
                    write_request(&mut input, request)?;
                    read_response(&mut output, request)
                },
            ) as Executor);
        }
        pool.controllers = Some(WorkerPool::new(executors)?);
        pool.failed = false;
        Ok(pool)
    }

    pub(crate) fn execute(
        &mut self,
        round: u64,
        tasks: &[DeepBranchTask],
        observations: &[ObservationRequest],
        cancellation: &CancellationToken,
    ) -> Result<Vec<WorkerResponse>> {
        let result = self
            .controllers
            .as_mut()
            .ok_or(Error::InvalidState("native process pool is closed"))?
            .execute(round, tasks, observations, cancellation);
        if result.is_err() {
            self.failed = true;
            self.kill_children();
        }
        result
    }

    fn kill_children(&mut self) {
        for child in &mut self.children {
            let _ = child.kill();
        }
    }

    pub(crate) fn close(&mut self) -> Result<()> {
        if self.failed {
            self.kill_children();
        }
        let controller_result = self
            .controllers
            .take()
            .map_or(Ok(()), |mut pool| pool.close());
        let mut result = controller_result;
        for mut child in self.children.drain(..) {
            match child.wait() {
                Ok(status) if status.success() || self.failed => (),
                Ok(_) if result.is_ok() => {
                    result = Err(Error::InvalidState("native worker exited unsuccessfully"))
                }
                Err(error) if result.is_ok() => result = Err(error.into()),
                _ => (),
            }
        }
        result
    }
}

impl Drop for ProcessPool {
    fn drop(&mut self) {
        // Any early return kills children before joining pipe readers.
        if self.controllers.is_some() || !self.children.is_empty() {
            self.failed = true;
            let _ = self.close();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn process_configuration_is_explicit_and_validated_before_spawn() {
        assert!(ProcessDeepBranchBackend::new(1, "sigma-worker").is_err());
        assert!(ProcessDeepBranchBackend::new(65, "/missing-worker").is_err());
        assert!(ProcessDeepBranchBackend::new(1, "/").is_err());
        assert!(ProcessDeepBranchBackend::new(1, "/missing-sigma-worker").is_err());
    }
}
