//! Exclusive mutable handles reject reentry and become unusable after unwinding.

use crate::{
    options::Options,
    result::ResultData,
    status::{FfiResult, STATE},
};
use sigma_core::{
    instrumentation::{capture_oracle_inputs, count_primitives},
    rounds::trajectory::Evaluation,
    sources::Hasher,
};
use std::{
    cell::{Cell, RefCell},
    sync::Mutex,
};

pub(crate) struct Mutable<T> {
    value: RefCell<T>,
    poisoned: Cell<bool>,
}

impl<T> Mutable<T> {
    pub(crate) fn new(value: T) -> Self {
        Self {
            value: RefCell::new(value),
            poisoned: Cell::new(false),
        }
    }

    pub(crate) fn read<R>(&self, operation: impl FnOnce(&T) -> FfiResult<R>) -> FfiResult<R> {
        if self.poisoned.get() {
            return Err(STATE);
        }
        let value = self.value.try_borrow().map_err(|_| STATE)?;
        operation(&value)
    }

    pub(crate) fn change<R>(&self, operation: impl FnOnce(&mut T) -> FfiResult<R>) -> FfiResult<R> {
        if self.poisoned.get() {
            return Err(STATE);
        }
        let mut value = self.value.try_borrow_mut().map_err(|_| STATE)?;
        self.poisoned.set(true);
        let result = operation(&mut value);
        self.poisoned.set(false);
        result
    }
}

/// Snapshots can share this handle; the mutex is released before evaluation.
pub struct OptionsHandle {
    value: Mutex<Option<Options>>,
}

impl OptionsHandle {
    pub(crate) fn new(value: Options) -> Self {
        Self {
            value: Mutex::new(Some(value)),
        }
    }

    pub(crate) fn snapshot(&self) -> FfiResult<Options> {
        self.value
            .lock()
            .map_err(|_| STATE)?
            .as_ref()
            .cloned()
            .ok_or(STATE)
    }

    pub(crate) fn change<R>(
        &self,
        operation: impl FnOnce(&mut Options) -> FfiResult<R>,
    ) -> FfiResult<R> {
        let mut slot = self.value.try_lock().map_err(|_| STATE)?;
        // Taking the value also poisons permanently if unwinding skips restoration.
        let mut value = slot.take().ok_or(STATE)?;
        let result = operation(&mut value);
        *slot = Some(value);
        result
    }
}
pub(crate) struct HasherState {
    pub hasher: Hasher,
    pub options: Options,
}
pub struct HasherHandle(pub(crate) Mutable<HasherState>);

pub(crate) fn observed<T>(
    options: &Options,
    operation: impl FnOnce() -> FfiResult<(T, Evaluation)>,
) -> FfiResult<(T, ResultData)> {
    observed_with(options, operation, false)
}

pub(crate) fn observed_for_python<T>(
    options: &Options,
    operation: impl FnOnce() -> FfiResult<(T, Evaluation)>,
) -> FfiResult<(T, ResultData)> {
    observed_with(options, operation, true)
}

fn observed_with<T>(
    options: &Options,
    operation: impl FnOnce() -> FfiResult<(T, Evaluation)>,
    for_python: bool,
) -> FfiResult<(T, ResultData)> {
    let counts = (options.flags() & 2 != 0).then(count_primitives);
    let capture =
        (options.flags() & 4 != 0).then(|| capture_oracle_inputs(options.capture_limit()));
    let (extra, evaluation) = operation()?;
    let result = if for_python {
        ResultData::evaluated_for_python(evaluation, options.flags() & 8 != 0)?
    } else {
        ResultData::evaluated(evaluation, options.flags() & 8 != 0)?
    };
    let counts = counts.as_ref().map(|scope| scope.counts());
    let inputs = capture.map(|scope| scope.into_records());
    Ok((extra, result.with_observations(counts, inputs)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normal_failures_preserve_access_but_unwinding_poison_is_permanent() {
        let value = Mutable::new(1u8);
        assert_eq!(value.change::<()>(|_| Err(STATE)), Err(STATE));
        assert_eq!(value.read(|value| Ok(*value)), Ok(1));
        assert_eq!(value.change(|_| value.read(|_| Ok(()))), Err(STATE));
        assert!(
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let _ = value.change::<()>(|value| {
                    *value = 2;
                    panic!("injected panic");
                });
            }))
            .is_err()
        );
        assert_eq!(value.read(|value| Ok(*value)), Err(STATE));
        assert_eq!(value.change(|_| Ok(())), Err(STATE));
    }

    #[test]
    fn options_setters_preserve_errors_and_poison_permanently_after_unwind() {
        let value = OptionsHandle::new(Options::default());
        value.change(|value| value.observe(2, 0)).unwrap();
        assert_eq!(
            value.change(|value| value.observe(16, 0)),
            Err(crate::status::ARGUMENT)
        );
        assert_eq!(value.snapshot().unwrap().flags(), 2);
        assert!(
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let _ = value.change::<()>(|_| panic!("injected options setter panic"));
            }))
            .is_err()
        );
        assert!(matches!(value.snapshot(), Err(STATE)));
        assert_eq!(value.change(|_| Ok(())), Err(STATE));
        // Explicit None retains poison even if the mutex's advisory poison is cleared.
        value.value.clear_poison();
        assert!(matches!(value.snapshot(), Err(STATE)));
    }

    #[test]
    fn options_snapshots_can_share_a_borrowed_ffi_handle_concurrently() {
        use std::{sync::Barrier, thread};
        let value = OptionsHandle::new(Options::default());
        value.change(|value| value.observe(2, 0)).unwrap();
        let pointer = std::ptr::from_ref(&value).expose_provenance();
        let start = Barrier::new(8);
        thread::scope(|scope| {
            for _ in 0..8 {
                let start = &start;
                scope.spawn(move || {
                    // This mirrors the C ABI: one live borrowed handle, no setter/free
                    // until all users join. Only the mutex-protected clone is shared;
                    // callback/user pointers are not dereferenced by these snapshots.
                    let value =
                        unsafe { &*std::ptr::with_exposed_provenance::<OptionsHandle>(pointer) };
                    start.wait();
                    for _ in 0..128 {
                        assert_eq!(value.snapshot().unwrap().flags(), 2);
                    }
                });
            }
        });
    }
}
