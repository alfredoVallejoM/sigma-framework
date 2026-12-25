//! Transfer only explicit observation requests and owned records across workers.

use super::{
    CAPTURE, COUNTERS, CaptureState, CountState, PrimitiveCounters, compatibility_enabled,
};
use std::{cell::RefCell, rc::Rc};

use crate::{
    Error, Result,
    backends::{
        branches::DeepBranchTask,
        ipc::{ObservationRequest, TaskObservations},
    },
};

/// A reservation belongs to the coordinator scope, never to a worker's TLS.
pub(crate) struct ParallelObservations {
    counter: Option<Rc<RefCell<CountState>>>,
    capture: Option<Rc<RefCell<CaptureState>>>,
    reserved: usize,
    compatibility: bool,
}

impl ParallelObservations {
    pub(crate) fn reserve(tasks: &[DeepBranchTask]) -> Result<Self> {
        let compatibility = compatibility_enabled();
        let counter = COUNTERS.with(|current| {
            current
                .borrow()
                .last()
                .and_then(|entry| entry.state.clone())
        });
        let capture = if compatibility {
            CAPTURE.with(|current| {
                current
                    .borrow()
                    .last()
                    .and_then(|entry| entry.state.clone())
            })
        } else {
            None
        };
        let reserved = if capture.is_some() {
            tasks.iter().try_fold(0usize, |total, task| {
                total
                    .checked_add(task.frame().len())
                    .and_then(|n| n.checked_add(10))
                    .ok_or(Error::LimitExceeded("parallel capture budget overflow"))
            })?
        } else {
            0
        };
        if let Some(owner) = &capture {
            owner.borrow_mut().reserve(reserved)?;
        }
        Ok(Self {
            counter,
            capture,
            reserved,
            compatibility,
        })
    }

    pub(crate) fn requests(&self, tasks: &[DeepBranchTask]) -> Result<Vec<ObservationRequest>> {
        tasks
            .iter()
            .map(|task| {
                Ok(ObservationRequest {
                    counters: self.counter.is_some(),
                    capture_budget: if self.capture.is_some() {
                        Some(
                            task.frame()
                                .len()
                                .checked_add(10)
                                .ok_or(Error::LimitExceeded("parallel capture budget overflow"))?,
                        )
                    } else {
                        None
                    },
                })
            })
            .collect()
    }

    pub(crate) fn merge(&mut self, observations: Vec<TaskObservations>) -> Result<()> {
        let mut compatibility = PrimitiveCounters::default();
        let mut physical = PrimitiveCounters::default();
        if let Some(owner) = &self.counter {
            let owner = owner.borrow();
            compatibility.merge(&owner.compatibility.counts())?;
            physical.merge(&owner.physical.counts())?;
        }
        let mut retained = 0usize;
        for item in &observations {
            if self.counter.is_none()
                && (!item.compatibility.is_empty() || !item.physical.is_empty())
            {
                return Err(Error::InvalidState("unsolicited parallel counters"));
            }
            if self.compatibility {
                compatibility.merge(&item.compatibility)?;
            }
            physical.merge(&item.physical)?;
            for input in &item.inputs {
                retained = retained
                    .checked_add(input.data.len())
                    .ok_or(Error::LimitExceeded("parallel capture byte count overflow"))?;
            }
        }
        if retained != self.reserved || (self.capture.is_none() && retained != 0) {
            return Err(Error::InvalidState(
                "parallel capture differs from reservation",
            ));
        }
        if let Some(owner) = &self.counter {
            let mut owner = owner.borrow_mut();
            owner.compatibility = compatibility;
            owner.physical = physical;
        }
        if let Some(owner) = &self.capture {
            let mut owner = owner.borrow_mut();
            for item in observations {
                owner.records.extend(item.inputs);
            }
        }
        self.reserved = 0;
        Ok(())
    }
}

impl Drop for ParallelObservations {
    fn drop(&mut self) {
        if let Some(owner) = &self.capture {
            owner.borrow_mut().allocated -= self.reserved;
        }
    }
}

/// These are observed software phases, not an attribution of CPU or security cost.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum Phase {
    Anchor,
    JointAndLength,
    Parameters,
    Init,
    History,
    Layout,
    Branches,
    Fold,
    Rounds,
    Serialization,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub enum PhaseEventKind {
    Enter,
    Exit,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct PhaseEvent {
    pub phase: Phase,
    pub kind: PhaseEventKind,
}

type PhaseCallback = Rc<dyn Fn(PhaseEvent)>;
thread_local! {
    static PHASE_OBSERVERS: RefCell<Vec<PhaseCallback>> = const { RefCell::new(Vec::new()) };
}

pub struct PhaseScope {
    callback: PhaseCallback,
}

/// No timer, input, or event history is allocated by the inactive path.
pub fn observe_phases(callback: impl Fn(PhaseEvent) + 'static) -> PhaseScope {
    let callback: PhaseCallback = Rc::new(callback);
    PHASE_OBSERVERS.with(|current| current.borrow_mut().push(callback.clone()));
    PhaseScope { callback }
}

impl Drop for PhaseScope {
    fn drop(&mut self) {
        PHASE_OBSERVERS.with(|current| {
            current
                .borrow_mut()
                .retain(|callback| !Rc::ptr_eq(callback, &self.callback))
        });
    }
}

pub struct PhaseGuard {
    phase: Phase,
    callback: Option<PhaseCallback>,
}

pub fn phase(phase: Phase) -> PhaseGuard {
    let callback = PHASE_OBSERVERS.with(|current| current.borrow().last().cloned());
    if let Some(callback) = &callback {
        callback(PhaseEvent {
            phase,
            kind: PhaseEventKind::Enter,
        });
    }
    PhaseGuard { phase, callback }
}

impl Drop for PhaseGuard {
    fn drop(&mut self) {
        if let Some(callback) = &self.callback {
            callback(PhaseEvent {
                phase: self.phase,
                kind: PhaseEventKind::Exit,
            });
        }
    }
}
