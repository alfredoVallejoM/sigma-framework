//! Opt-in per-thread observations. The default path retains no primitive input.

use std::{cell::RefCell, collections::BTreeMap, rc::Rc};

mod parallel;
pub(crate) use parallel::ParallelObservations;
pub use parallel::{
    Phase, PhaseEvent, PhaseEventKind, PhaseGuard, PhaseScope, observe_phases, phase,
};

use crate::{
    Error, Result,
    spec::ids::{AlgorithmId, DomainId},
};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct OracleInput {
    pub algorithm: AlgorithmId,
    pub data: Vec<u8>,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct PrimitiveCount {
    pub algorithm: AlgorithmId,
    pub domain: DomainId,
    pub calls: u64,
    pub input_bytes: u64,
    pub output_bytes: u64,
}

#[derive(Default)]
pub struct PrimitiveCounters {
    counts: BTreeMap<(AlgorithmId, DomainId), PrimitiveCount>,
}

impl PrimitiveCounters {
    pub fn counts(&self) -> Vec<PrimitiveCount> {
        self.counts.values().copied().collect()
    }

    pub fn merge(&mut self, counts: &[PrimitiveCount]) -> Result<()> {
        for item in counts {
            let key = (item.algorithm, item.domain);
            let previous = self.counts.get(&key).copied().unwrap_or(PrimitiveCount {
                algorithm: item.algorithm,
                domain: item.domain,
                calls: 0,
                input_bytes: 0,
                output_bytes: 0,
            });
            let add = |a: u64, b: u64| {
                a.checked_add(b)
                    .ok_or(Error::LimitExceeded("primitive counter overflow"))
            };
            let next = PrimitiveCount {
                algorithm: item.algorithm,
                domain: item.domain,
                calls: add(previous.calls, item.calls)?,
                input_bytes: add(previous.input_bytes, item.input_bytes)?,
                output_bytes: add(previous.output_bytes, item.output_bytes)?,
            };
            self.counts.insert(key, next);
        }
        Ok(())
    }
}

#[derive(Default)]
struct CountState {
    compatibility: PrimitiveCounters,
    physical: PrimitiveCounters,
}

struct CaptureState {
    records: Vec<OracleInput>,
    allocated: usize,
    max_bytes: usize,
}

impl CaptureState {
    fn reserve(&mut self, length: usize) -> Result<()> {
        let next = self
            .allocated
            .checked_add(length)
            .filter(|n| *n <= self.max_bytes)
            .ok_or(Error::LimitExceeded("primitive capture budget exceeded"))?;
        self.allocated = next;
        Ok(())
    }
}

thread_local! {
    static COUNTERS: RefCell<Vec<Rc<RefCell<CountState>>>> = const { RefCell::new(Vec::new()) };
    static CAPTURE: RefCell<Vec<Rc<RefCell<CaptureState>>>> = const { RefCell::new(Vec::new()) };
}

/// Dropping an observation scope restores the nearest live outer scope.
pub struct CounterScope {
    state: Rc<RefCell<CountState>>,
}

pub fn count_primitives() -> CounterScope {
    let state = Rc::new(RefCell::new(CountState::default()));
    COUNTERS.with(|current| current.borrow_mut().push(state.clone()));
    CounterScope { state }
}

impl CounterScope {
    pub fn counts(&self) -> Vec<PrimitiveCount> {
        self.state.borrow().compatibility.counts()
    }

    /// Actual provider finalizations and bytes, separate from the Python view.
    pub fn physical_counts(&self) -> Vec<PrimitiveCount> {
        self.state.borrow().physical.counts()
    }
}

impl Drop for CounterScope {
    fn drop(&mut self) {
        COUNTERS.with(|current| {
            current
                .borrow_mut()
                .retain(|state| !Rc::ptr_eq(state, &self.state))
        });
    }
}

pub struct CaptureScope {
    state: Rc<RefCell<CaptureState>>,
}

/// Capture requires the caller to choose an aggregate byte budget explicitly.
pub fn capture_oracle_inputs(max_bytes: usize) -> CaptureScope {
    let state = Rc::new(RefCell::new(CaptureState {
        records: Vec::new(),
        allocated: 0,
        max_bytes,
    }));
    CAPTURE.with(|current| current.borrow_mut().push(state.clone()));
    CaptureScope { state }
}

impl CaptureScope {
    pub fn records(&self) -> Vec<OracleInput> {
        self.state.borrow().records.clone()
    }
    pub fn retained_bytes(&self) -> usize {
        self.state.borrow().allocated
    }
    pub(crate) fn take_records(&self) -> Vec<OracleInput> {
        let mut state = self.state.borrow_mut();
        let records = std::mem::take(&mut state.records);
        state.allocated -= records.iter().map(|item| item.data.len()).sum::<usize>();
        records
    }
}

impl Drop for CaptureScope {
    fn drop(&mut self) {
        CAPTURE.with(|current| {
            current
                .borrow_mut()
                .retain(|state| !Rc::ptr_eq(state, &self.state))
        });
    }
}

pub fn capture_active() -> bool {
    CAPTURE.with(|current| !current.borrow().is_empty())
}
pub fn counters_active() -> bool {
    COUNTERS.with(|current| !current.borrow().is_empty())
}

pub(crate) fn record_primitive_call(
    algorithm: AlgorithmId,
    domain: DomainId,
    input_bytes: u64,
    output_bytes: u64,
) -> Result<()> {
    COUNTERS.with(|current| {
        if let Some(state) = current.borrow().last() {
            state.borrow_mut().compatibility.merge(&[PrimitiveCount {
                algorithm,
                domain,
                calls: 1,
                input_bytes,
                output_bytes,
            }])?;
        }
        Ok(())
    })
}

pub(crate) fn record_provider_call(
    algorithm: AlgorithmId,
    domain: DomainId,
    input_bytes: u64,
    output_bytes: u64,
) -> Result<()> {
    COUNTERS.with(|current| {
        if let Some(state) = current.borrow().last() {
            state.borrow_mut().physical.merge(&[PrimitiveCount {
                algorithm,
                domain,
                calls: 1,
                input_bytes,
                output_bytes,
            }])?;
        }
        Ok(())
    })
}

pub(crate) struct CaptureBuffer {
    owner: Rc<RefCell<CaptureState>>,
    data: Option<Vec<u8>>,
}

impl CaptureBuffer {
    pub(crate) fn new(data: &[u8]) -> Result<Option<Self>> {
        CAPTURE.with(|current| {
            let Some(owner) = current.borrow().last().cloned() else {
                return Ok(None);
            };
            owner.borrow_mut().reserve(data.len())?;
            Ok(Some(Self {
                owner,
                data: Some(data.to_vec()),
            }))
        })
    }

    pub(crate) fn extend(&mut self, data: &[u8]) -> Result<()> {
        self.owner.borrow_mut().reserve(data.len())?;
        self.data
            .as_mut()
            .expect("live capture")
            .extend_from_slice(data);
        Ok(())
    }

    pub(crate) fn record(mut self, algorithm: AlgorithmId) -> Result<()> {
        CAPTURE.with(|current| {
            if let Some(target) = current.borrow().last() {
                let data = self.data.as_ref().expect("live capture");
                if !Rc::ptr_eq(target, &self.owner) {
                    target.borrow_mut().reserve(data.len())?;
                    self.owner.borrow_mut().allocated -= data.len();
                }
                target.borrow_mut().records.push(OracleInput {
                    algorithm,
                    data: self.data.take().expect("live capture"),
                });
            }
            Ok(())
        })
    }

    pub(crate) fn record_clone(&self, algorithm: AlgorithmId) -> Result<()> {
        CAPTURE.with(|current| {
            if let Some(target) = current.borrow().last() {
                let data = self.data.as_ref().expect("live capture");
                target.borrow_mut().reserve(data.len())?;
                target.borrow_mut().records.push(OracleInput {
                    algorithm,
                    data: data.clone(),
                });
            }
            Ok(())
        })
    }
}

impl Drop for CaptureBuffer {
    fn drop(&mut self) {
        if let Some(data) = self.data.as_ref() {
            self.owner.borrow_mut().allocated -= data.len();
        }
    }
}
