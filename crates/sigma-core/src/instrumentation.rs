//! Opt-in per-thread observations. The default path retains no primitive input.

use std::{
    cell::{Cell, RefCell},
    collections::BTreeMap,
    rc::Rc,
};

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

struct ObserverEntry<T> {
    key: Rc<()>,
    state: Option<Rc<RefCell<T>>>,
}

thread_local! {
    static COUNTERS: RefCell<Vec<ObserverEntry<CountState>>> = const { RefCell::new(Vec::new()) };
    static CAPTURE: RefCell<Vec<ObserverEntry<CaptureState>>> = const { RefCell::new(Vec::new()) };
    static COMPATIBILITY: Cell<bool> = const { Cell::new(true) };
}

fn compatibility_enabled() -> bool {
    COMPATIBILITY.with(Cell::get)
}

/// Dropping an observation scope restores the nearest live outer scope.
pub struct CounterScope {
    state: Rc<RefCell<CountState>>,
    attachment: Option<Rc<()>>,
}

pub fn count_primitives() -> CounterScope {
    let mut scope = CounterScope::detached();
    let key = Rc::new(());
    COUNTERS.with(|current| {
        current.borrow_mut().push(ObserverEntry {
            key: key.clone(),
            state: Some(scope.state.clone()),
        })
    });
    scope.attachment = Some(key);
    scope
}

impl CounterScope {
    /// Create an owner without installing thread-local observation state.
    pub fn detached() -> Self {
        Self {
            state: Rc::new(RefCell::new(CountState::default())),
            attachment: None,
        }
    }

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
        if let Some(key) = &self.attachment {
            COUNTERS.with(|current| {
                current
                    .borrow_mut()
                    .retain(|entry| !Rc::ptr_eq(&entry.key, key))
            });
        }
    }
}

pub struct CaptureScope {
    state: Rc<RefCell<CaptureState>>,
    attachment: Option<Rc<()>>,
}

/// Capture requires the caller to choose an aggregate byte budget explicitly.
pub fn capture_oracle_inputs(max_bytes: usize) -> CaptureScope {
    let mut scope = CaptureScope::detached(max_bytes);
    let key = Rc::new(());
    CAPTURE.with(|current| {
        current.borrow_mut().push(ObserverEntry {
            key: key.clone(),
            state: Some(scope.state.clone()),
        })
    });
    scope.attachment = Some(key);
    scope
}

impl CaptureScope {
    /// Create a capture owner whose quota survives between separate calls.
    pub fn detached(max_bytes: usize) -> Self {
        Self {
            state: Rc::new(RefCell::new(CaptureState {
                records: Vec::new(),
                allocated: 0,
                max_bytes,
            })),
            attachment: None,
        }
    }

    pub fn records(&self) -> Vec<OracleInput> {
        self.state.borrow().records.clone()
    }
    /// Transfer captured inputs without duplicating their byte allocation.
    pub fn into_records(self) -> Vec<OracleInput> {
        self.take_records()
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
        if let Some(key) = &self.attachment {
            CAPTURE.with(|current| {
                current
                    .borrow_mut()
                    .retain(|entry| !Rc::ptr_eq(&entry.key, key))
            });
        }
    }
}

struct ObserverGuard(Rc<()>);
impl Drop for ObserverGuard {
    fn drop(&mut self) {
        COUNTERS.with(|current| {
            let mut current = current.borrow_mut();
            if let Some(index) = current
                .iter()
                .position(|entry| Rc::ptr_eq(&entry.key, &self.0))
            {
                current.truncate(index);
            }
        });
        CAPTURE.with(|current| {
            let mut current = current.borrow_mut();
            if let Some(index) = current
                .iter()
                .position(|entry| Rc::ptr_eq(&entry.key, &self.0))
            {
                current.truncate(index);
            }
        });
    }
}

/// Install only these observers until the call returns or unwinds.
/// `None` masks an outer observer for that kind; owners remain detached.
pub fn with_observers<T>(
    counters: Option<&CounterScope>,
    capture: Option<&CaptureScope>,
    operation: impl FnOnce() -> T,
) -> T {
    let key = Rc::new(());
    let _guard = ObserverGuard(key.clone());
    COUNTERS.with(|current| {
        current.borrow_mut().push(ObserverEntry {
            key: key.clone(),
            state: counters.map(|scope| scope.state.clone()),
        })
    });
    CAPTURE.with(|current| {
        current.borrow_mut().push(ObserverEntry {
            key,
            state: capture.map(|scope| scope.state.clone()),
        })
    });
    operation()
}

/// Suppress boundary deserialization in the compatibility view while preserving
/// actual provider accounting. The prior setting is restored during unwinding.
pub fn without_compatibility<T>(operation: impl FnOnce() -> T) -> T {
    struct Restore(bool);
    impl Drop for Restore {
        fn drop(&mut self) {
            COMPATIBILITY.with(|enabled| enabled.set(self.0));
        }
    }
    let _guard = Restore(COMPATIBILITY.with(|enabled| enabled.replace(false)));
    operation()
}

pub fn capture_active() -> bool {
    compatibility_enabled()
        && CAPTURE.with(|current| {
            current
                .borrow()
                .last()
                .is_some_and(|entry| entry.state.is_some())
        })
}
pub fn counters_active() -> bool {
    COUNTERS.with(|current| {
        current
            .borrow()
            .last()
            .is_some_and(|entry| entry.state.is_some())
    })
}

/// Log a logical invocation from an application-provided component.
pub fn record_primitive_call(
    algorithm: AlgorithmId,
    domain: DomainId,
    input_bytes: u64,
    output_bytes: u64,
) -> Result<()> {
    if !compatibility_enabled() {
        return Ok(());
    }
    COUNTERS.with(|current| {
        if let Some(state) = current
            .borrow()
            .last()
            .and_then(|entry| entry.state.as_ref())
        {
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
        if let Some(state) = current
            .borrow()
            .last()
            .and_then(|entry| entry.state.as_ref())
        {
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
        if !compatibility_enabled() {
            return Ok(None);
        }
        CAPTURE.with(|current| {
            let Some(owner) = current
                .borrow()
                .last()
                .and_then(|entry| entry.state.clone())
            else {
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
        if !compatibility_enabled() {
            return Ok(());
        }
        CAPTURE.with(|current| {
            if let Some(target) = current
                .borrow()
                .last()
                .and_then(|entry| entry.state.as_ref())
            {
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
        if !compatibility_enabled() {
            return Ok(());
        }
        CAPTURE.with(|current| {
            if let Some(target) = current
                .borrow()
                .last()
                .and_then(|entry| entry.state.as_ref())
            {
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

/// Obtain a handle to the currently visible counters, without changing nesting.
/// Dropping the handle does not end the owner's observation scope.
pub fn active_counters() -> Option<CounterScope> {
    if !compatibility_enabled() {
        return None;
    }
    COUNTERS.with(|stack| {
        let state = stack.borrow().last()?.state.clone()?;
        Some(CounterScope {
            state,
            attachment: None,
        })
    })
}

impl CounterScope {
    /// Merge application counts into the logical view. Physical work is measured separately.
    pub fn merge(&self, counts: &[PrimitiveCount]) -> Result<()> {
        self.state.borrow_mut().compatibility.merge(counts)
    }
}

/// Access the active capture without attaching another scope or changing its budget.
pub fn active_capture() -> Option<CaptureScope> {
    if !compatibility_enabled() {
        return None;
    }
    CAPTURE.with(|stack| {
        let state = stack.borrow().last()?.state.clone()?;
        Some(CaptureScope {
            state,
            attachment: None,
        })
    })
}

/// Merge a complete batch of already owned records. A quota error leaves the batch uncommitted.
pub fn extend_oracle_inputs(records: Vec<OracleInput>) -> Result<()> {
    let Some(capture) = active_capture() else {
        return Ok(());
    };
    let length = records
        .iter()
        .try_fold(0usize, |n, r| n.checked_add(r.data.len()))
        .ok_or(Error::LimitExceeded("primitive capture size overflow"))?;
    let mut state = capture.state.borrow_mut();
    let next = state
        .allocated
        .checked_add(length)
        .filter(|n| *n <= state.max_bytes)
        .ok_or(Error::LimitExceeded("primitive capture budget exceeded"))?;
    state
        .records
        .try_reserve(records.len())
        .map_err(|_| Error::LimitExceeded("capture record allocation"))?;
    state.allocated = next;
    state.records.extend(records);
    Ok(())
}

pub fn record_oracle_input(algorithm: AlgorithmId, data: &[u8]) -> Result<()> {
    if let Some(buffer) = CaptureBuffer::new(data)? {
        buffer.record(algorithm)?;
    }
    Ok(())
}
