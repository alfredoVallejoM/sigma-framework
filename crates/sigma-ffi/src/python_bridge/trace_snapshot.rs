//! Saved trace audit: typed caller-owned arrays, no evaluated-result handle.

use sigma_core::{
    Context,
    binding::{
        PersistentBinding, PreparedBinding, PublicTrajectoryHeader, TrajectoryParameters,
        TrajectoryWindow, history::HistoryCommitment,
    },
    instrumentation::without_compatibility,
    layout::{LayoutPlan, history::HistoryLayoutPlan},
    rounds::trajectory::snapshot::TraceSnapshot,
    spec::ids::RoundProfileId,
};

use super::{BytesArg, array, owned};
use crate::{
    buffer,
    status::{self, ARGUMENT, FfiResult, LIMIT, Status},
};

#[repr(C)]
pub(super) struct BranchGroupArg {
    values: *const BytesArg,
    count: usize,
}

#[repr(C)]
pub(super) struct TraceSnapshotArg {
    context: BytesArg,
    binding: BytesArg,
    source_sha256: BytesArg,
    parameters: BytesArg,
    init_layout: BytesArg,
    header: BytesArg,
    window: BytesArg,
    round_layouts: *const BytesArg,
    round_layout_count: usize,
    histories: *const BytesArg,
    history_count: usize,
    states: *const BytesArg,
    state_count: usize,
    branches: *const BranchGroupArg,
    branch_count: usize,
}

/// # Safety
/// Every descriptor and nonempty payload is immutable and live during the call.
unsafe fn record<T>(
    value: &BytesArg,
    parse: impl FnOnce(&[u8]) -> sigma_core::Result<T>,
) -> FfiResult<T> {
    parse(unsafe { buffer::input(value.data, value.length)? }).map_err(status::core)
}

/// # Safety
/// The array and each nonempty payload satisfy the synchronous FFI input contract.
unsafe fn records<T>(
    values: *const BytesArg,
    count: usize,
    parse: impl Fn(&[u8]) -> sigma_core::Result<T>,
) -> FfiResult<Vec<T>> {
    let values = unsafe { array(values, count)? };
    let mut result = Vec::new();
    result.try_reserve_exact(count).map_err(|_| LIMIT)?;
    for value in values {
        result.push(unsafe { record(value, &parse)? });
    }
    Ok(result)
}

/// # Safety
/// All payloads and descriptor arrays are stable for the synchronous audit call.
unsafe fn snapshot(value: &TraceSnapshotArg) -> FfiResult<TraceSnapshot> {
    // These are already validated Python values crossing the boundary. Their
    // native decoding is physical work, not a second logical construction.
    without_compatibility(|| unsafe {
        let context = record(&value.context, Context::from_bytes)?;
        let binding = record(&value.binding, PersistentBinding::from_bytes)?;
        let source_sha256 = buffer::input(value.source_sha256.data, value.source_sha256.length)?
            .try_into()
            .map_err(|_| ARGUMENT)?;
        let prepared = PreparedBinding::new(binding, source_sha256);
        let parameters = record(&value.parameters, TrajectoryParameters::from_bytes)?;
        let init_layout = record(&value.init_layout, LayoutPlan::from_bytes)?;
        let header = record(&value.header, PublicTrajectoryHeader::from_bytes)?;
        let window = record(&value.window, TrajectoryWindow::from_bytes)?;
        let round_layouts = records(
            value.round_layouts,
            value.round_layout_count,
            HistoryLayoutPlan::from_bytes,
        )?;
        let histories = records(
            value.histories,
            value.history_count,
            HistoryCommitment::from_bytes,
        )?;
        let states = records(value.states, value.state_count, |bytes| {
            owned(bytes).map_err(|_| sigma_core::Error::LimitExceeded("trace snapshot allocation"))
        })?;
        let groups = array(value.branches, value.branch_count)?;
        let mut branch_outputs = Vec::new();
        branch_outputs
            .try_reserve_exact(groups.len())
            .map_err(|_| LIMIT)?;
        for group in groups {
            branch_outputs.push(records(group.values, group.count, |bytes| {
                owned(bytes)
                    .map_err(|_| sigma_core::Error::LimitExceeded("trace snapshot allocation"))
            })?);
        }
        Ok(TraceSnapshot {
            context,
            prepared,
            parameters,
            init_layout,
            header,
            window,
            round_layouts,
            histories,
            states,
            branch_outputs,
        })
    })
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_trace_audit(
    profile: u16,
    value: *const TraceSnapshotArg,
) -> Status {
    status::boundary(|| {
        let profile = if profile == 0 {
            None
        } else {
            Some(RoundProfileId::try_from(profile).map_err(|_| ARGUMENT)?)
        };
        // The input owns no callbacks or handles; no evaluated output is published.
        let value = unsafe { snapshot(buffer::handle(value)?)? };
        match profile {
            Some(profile) => value.audit(profile),
            None => value.audit_common(),
        }
        .map_err(status::core)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        Suite,
        rounds::{evaluate::evaluate_bytes, trajectory::Evaluation},
    };
    use std::ptr;

    fn bytes(value: &[u8]) -> BytesArg {
        BytesArg {
            data: value.as_ptr(),
            length: value.len(),
        }
    }
    fn descriptors(values: &[Vec<u8>]) -> Vec<BytesArg> {
        values.iter().map(|value| bytes(value)).collect()
    }

    fn audit(evaluation: &Evaluation, changed: u32) -> Status {
        let trace = evaluation.trace().unwrap();
        let fixed = [
            evaluation.context().to_bytes().unwrap(),
            evaluation.prepared().binding().to_bytes().unwrap(),
            evaluation.prepared().source_sha256().to_vec(),
            evaluation.parameters().to_bytes().unwrap(),
            trace.init_layout().to_bytes().unwrap(),
            evaluation.header().to_bytes().unwrap(),
            evaluation.window().to_bytes().unwrap(),
        ];
        let layout_wires = trace
            .round_layouts()
            .iter()
            .map(|value| value.to_bytes().unwrap())
            .collect::<Vec<_>>();
        let layouts = descriptors(&layout_wires);
        let history_wires = trace
            .histories()
            .iter()
            .map(|value| value.to_bytes().unwrap())
            .collect::<Vec<_>>();
        let histories = descriptors(&history_wires);
        let mut states = trace.states().to_vec();
        if matches!(changed, 1 | 3) {
            states[1][0] ^= 1;
        }
        let states = descriptors(&states);
        let branches = trace
            .branch_outputs()
            .iter()
            .map(|group| descriptors(group))
            .collect::<Vec<_>>();
        let groups = branches
            .iter()
            .map(|values| BranchGroupArg {
                values: values.as_ptr(),
                count: values.len(),
            })
            .collect::<Vec<_>>();
        let value = TraceSnapshotArg {
            context: bytes(&fixed[0]),
            binding: bytes(&fixed[1]),
            source_sha256: bytes(&fixed[2]),
            parameters: bytes(&fixed[3]),
            init_layout: bytes(&fixed[4]),
            header: bytes(&fixed[5]),
            window: bytes(&fixed[6]),
            round_layouts: layouts.as_ptr(),
            round_layout_count: layouts.len() - usize::from(changed == 2),
            histories: histories.as_ptr(),
            history_count: histories.len(),
            states: states.as_ptr(),
            state_count: states.len(),
            branches: groups.as_ptr(),
            branch_count: groups.len(),
        };
        // Every descriptor and its immutable bytes outlive the complete audit.
        unsafe {
            sigma_py_v1_trace_audit(
                if changed == 3 {
                    0
                } else {
                    evaluation.context().fields().round_profile.into()
                },
                &value,
            )
        }
    }

    #[test]
    fn copied_fields_audit_without_an_evaluated_owner_and_tampering_is_rejected() {
        for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
            let context = Context::for_suite(suite, b"external ABI audit", &[], &[]).unwrap();
            let value = evaluate_bytes(
                &context,
                b"no source retained by the trace",
                None,
                None,
                true,
            )
            .unwrap();
            assert_eq!(audit(&value, 0), status::OK);
            assert_eq!(audit(&value, 1), status::ARGUMENT);
            assert_eq!(audit(&value, 2), status::ARGUMENT);
            assert_eq!(audit(&value, 3), status::OK);
            value.validate_trace().unwrap();
        }
    }

    #[test]
    fn null_input_and_invalid_profile_are_argument_errors() {
        // A null input is rejected before dereferencing any snapshot payload.
        unsafe {
            assert_eq!(
                sigma_py_v1_trace_audit(0x0301, ptr::null()),
                status::ARGUMENT
            );
            assert_eq!(
                sigma_py_v1_trace_audit(u16::MAX, ptr::null()),
                status::ARGUMENT
            );
        }
    }
}
