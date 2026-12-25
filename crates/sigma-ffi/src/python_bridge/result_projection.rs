//! Project an existing typed evaluation without re-decoding its canonical values.

use super::{Response, values::Project};
use crate::{
    buffer,
    result::ResultData,
    status::{self, ARGUMENT, RANGE, STATE, Status},
};

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn sigma_py_v1_result_value(
    result: *const ResultData,
    field: u32,
    index: usize,
    out: *mut *mut Response,
) -> Status {
    status::boundary(|| {
        // The live immutable result and exclusive output slot remain disjoint.
        unsafe {
            buffer::publish(out, || {
                let result = buffer::handle(result)?;
                let evaluation = result.evaluation()?;
                if matches!(field, 1..=6 | 11 | 12) && index != 0 {
                    return Err(RANGE);
                }
                let response = match field {
                    1 => evaluation.context().project(),
                    2 => evaluation.prepared().project(),
                    3 => evaluation.parameters().project(),
                    4 => evaluation.header().project(),
                    5 => evaluation.window().project(),
                    6 => evaluation.trace().ok_or(STATE)?.init_layout().project(),
                    7 => evaluation
                        .trace()
                        .ok_or(STATE)?
                        .round_layouts()
                        .get(index)
                        .ok_or(RANGE)?
                        .project(),
                    8 => evaluation
                        .trace()
                        .ok_or(STATE)?
                        .histories()
                        .get(index)
                        .ok_or(RANGE)?
                        .project(),
                    9 => Ok(Response::blob(
                        evaluation
                            .trace()
                            .ok_or(STATE)?
                            .states()
                            .get(index)
                            .ok_or(RANGE)?
                            .clone(),
                    )),
                    10 => Ok(Response::new(
                        Vec::new(),
                        evaluation
                            .trace()
                            .ok_or(STATE)?
                            .branch_outputs()
                            .get(index)
                            .ok_or(RANGE)?
                            .clone(),
                    )),
                    11 => result.digest().project(),
                    12 => evaluation.prepared().binding().project(),
                    _ => return Err(ARGUMENT),
                };
                response.map_err(status::core)
            })
        }
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use sigma_core::{
        Context, Suite, instrumentation::count_primitives, rounds::evaluate::evaluate_bytes,
    };
    use std::ptr;

    #[test]
    fn typed_projection_preserves_provenance_and_does_not_repeat_validation_hashes() {
        let context = Context::for_suite(Suite::DeepVector, b"projection", b"", b"").unwrap();
        let result = ResultData::evaluated(
            evaluate_bytes(&context, b"message", None, None, true).unwrap(),
            false,
        )
        .unwrap();
        let counts = count_primitives();
        let mut response = ptr::null_mut();
        for field in 1..=12 {
            // The test borrows result and returns each unique response once.
            unsafe {
                assert_eq!(
                    sigma_py_v1_result_value(&result, field, 0, &mut response),
                    status::OK
                );
                buffer::free(response);
            }
        }
        assert!(counts.counts().is_empty());
        assert!(counts.physical_counts().is_empty());
        let inspected = ResultData::inspect(1, &result.digest().to_bytes().unwrap()).unwrap();
        // Parsing wire does not manufacture an evaluated value.
        unsafe {
            assert_eq!(
                sigma_py_v1_result_value(&inspected, 1, 0, &mut response),
                STATE
            );
            assert!(response.is_null());
        }
    }
}
