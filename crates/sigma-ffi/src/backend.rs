//! Synchronous foreign backends. User state is borrowed, never sent to workers.

use std::{
    cell::{Cell, RefCell},
    ffi::c_void,
    thread::{self, ThreadId},
};

use sigma_core::{
    Error, Result,
    backends::{DeepBranchBackend, DeepBranchResult, DeepBranchTask},
};

use crate::status::{BACKEND, FfiResult, OK, RANGE, STATE, Status};

#[path = "worker_path.rs"]
mod worker_path;
pub(crate) use worker_path::{PROCESS_SUPPORTED, installed_worker};

pub type RunFn = unsafe extern "C" fn(*mut c_void, *mut Tasks) -> Status;

pub struct Tasks {
    tasks: Vec<DeepBranchTask>,
    values: RefCell<Vec<Option<[u8; 64]>>>,
    failed: Cell<bool>,
    owner: ThreadId,
}

impl Tasks {
    fn new(tasks: &[DeepBranchTask]) -> Result<Self> {
        if tasks.is_empty()
            || tasks
                .iter()
                .enumerate()
                .any(|(index, task)| usize::from(task.position()) != index)
        {
            return Err(Error::InvalidInput(
                "foreign tasks must have canonical positions",
            ));
        }
        Ok(Self {
            tasks: tasks.to_vec(),
            values: RefCell::new(vec![None; tasks.len()]),
            failed: Cell::new(false),
            owner: thread::current().id(),
        })
    }

    fn check_thread(&self) -> FfiResult<()> {
        if self.owner != thread::current().id() {
            Err(STATE)
        } else {
            Ok(())
        }
    }

    // The opaque C interface exposes only the fallible batch-length query.
    #[allow(clippy::len_without_is_empty)]
    pub fn len(&self) -> FfiResult<usize> {
        self.check_thread()?;
        Ok(self.tasks.len())
    }

    pub fn get(&self, index: usize) -> FfiResult<&DeepBranchTask> {
        self.check_thread()?;
        self.tasks.get(index).ok_or(RANGE)
    }

    /// Also used by the export when pointer/range validation fails before submit.
    pub fn invalidate(&self) {
        self.failed.set(true);
    }

    pub fn submit(&self, position: u16, bytes: &[u8]) -> FfiResult<()> {
        self.check_thread()?;
        let fail = || {
            self.invalidate();
            Err(BACKEND)
        };
        if self.failed.get() || bytes.len() != 64 {
            return fail();
        }
        let Some(task) = self.tasks.get(usize::from(position)) else {
            return fail();
        };
        if task.position() != position {
            return fail();
        }
        let Ok(mut values) = self.values.try_borrow_mut() else {
            return fail();
        };
        let value = &mut values[usize::from(position)];
        if value.is_some() {
            return fail();
        }
        *value = Some(bytes.try_into().expect("validated branch width"));
        Ok(())
    }

    fn finish(self) -> Result<Vec<DeepBranchResult>> {
        if self.failed.get() {
            return Err(Error::InvalidState(
                "foreign backend submitted an invalid response",
            ));
        }
        self.tasks
            .into_iter()
            .zip(self.values.into_inner())
            .map(|(task, value)| {
                DeepBranchResult::new(
                    task.position(),
                    value
                        .ok_or(Error::InvalidState("foreign backend omitted a response"))?
                        .to_vec(),
                )
            })
            .collect()
    }
}

pub(crate) struct CallbackBackend {
    run: RunFn,
    user: *mut c_void,
}

impl CallbackBackend {
    /// # Safety
    /// Callback and user storage outlive every cloned option/hasher, and no unwind
    /// crosses the C call. All submissions finish on this calling thread.
    pub(crate) unsafe fn new(run: RunFn, user: *mut c_void) -> Self {
        Self { run, user }
    }
}

impl DeepBranchBackend for CallbackBackend {
    fn name(&self) -> &str {
        "custom"
    }

    fn execute(&self, tasks: &[DeepBranchTask]) -> Result<Vec<DeepBranchResult>> {
        let mut batch = Tasks::new(tasks)?;
        // The constructor transfers the lifetime/no-unwind contract. The local
        // batch stays live and is not borrowed while the foreign call reenters.
        let status = unsafe { (self.run)(self.user, &raw mut batch) };
        if status != OK {
            return Err(Error::Callback("foreign backend callback failed"));
        }
        batch.finish()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        backends::execute_deep_tasks,
        crypto::primitives::hash_bytes,
        spec::ids::{AlgorithmId, DomainId},
    };

    fn tasks() -> Vec<DeepBranchTask> {
        (0..4)
            .map(|position| {
                DeepBranchTask::new(
                    position,
                    AlgorithmId::Sha512,
                    vec![position as u8; 12],
                    DomainId::HistoryDeepBranchFrame,
                )
                .unwrap()
            })
            .collect()
    }

    unsafe extern "C" fn reversed(_: *mut c_void, tasks: *mut Tasks) -> Status {
        // The test supplies a live batch owned by the synchronous caller.
        let tasks = unsafe { &*tasks };
        for index in (0..tasks.len().unwrap()).rev() {
            let task = tasks.get(index).unwrap();
            let value = hash_bytes(task.algorithm(), task.domain(), task.frame()).unwrap();
            if let Err(status) = tasks.submit(task.position(), &value) {
                return status;
            }
        }
        OK
    }

    #[test]
    fn callback_results_are_ordered_complete_and_verified_by_core() {
        // Callback has no user storage, never retains the batch and cannot unwind.
        let backend = unsafe { CallbackBackend::new(reversed, std::ptr::null_mut()) };
        let tasks = tasks();
        let values = execute_deep_tasks(&backend, &tasks).unwrap();
        for (task, value) in tasks.iter().zip(values) {
            assert_eq!(
                value,
                hash_bytes(task.algorithm(), task.domain(), task.frame()).unwrap()
            );
        }
    }

    #[test]
    fn invalid_or_duplicate_submissions_poison_even_if_ignored() {
        for invalid in [0, 1, 2, 3] {
            let batch = Tasks::new(&tasks()).unwrap();
            match invalid {
                0 => assert_eq!(batch.submit(0, &[0; 63]), Err(BACKEND)),
                1 => assert_eq!(batch.submit(4, &[0; 64]), Err(BACKEND)),
                2 => {
                    batch.submit(0, &[0; 64]).unwrap();
                    assert_eq!(batch.submit(0, &[0; 64]), Err(BACKEND));
                }
                _ => batch.invalidate(),
            }
            assert!(batch.finish().is_err());
        }
        let batch = Tasks::new(&tasks()).unwrap();
        assert_eq!(batch.get(4).unwrap_err(), RANGE);
        assert!(batch.finish().is_err());
    }

    unsafe extern "C" fn failed(_: *mut c_void, _: *mut Tasks) -> Status {
        crate::status::CALLBACK
    }
    unsafe extern "C" fn wrong(_: *mut c_void, tasks: *mut Tasks) -> Status {
        // Same synchronous batch contract as `reversed`.
        let tasks = unsafe { &*tasks };
        for index in 0..tasks.len().unwrap() {
            tasks.submit(index as u16, &[0; 64]).unwrap();
        }
        OK
    }

    #[test]
    fn callback_failure_keeps_callback_category_and_wrong_value_is_backend() {
        // Neither test callback retains or accesses user storage.
        let failed = unsafe { CallbackBackend::new(failed, std::ptr::null_mut()) };
        let wrong = unsafe { CallbackBackend::new(wrong, std::ptr::null_mut()) };
        assert!(matches!(
            execute_deep_tasks(&failed, &tasks()),
            Err(Error::Callback(_))
        ));
        assert!(matches!(
            execute_deep_tasks(&wrong, &tasks()),
            Err(Error::Backend(_))
        ));
    }
}
