//! Evaluation publishes complete immutable owners; copy exports only read them.

use std::borrow::Cow;

use sigma_core::{
    Error,
    outputs::verify_prepared,
    rounds::{control::check_cancellation, evaluate::evaluate as evaluate_source},
    sources::{CanonicalSource, SourceChunks, SourcePolicy, validate_chunk_size},
};
use subtle::ConstantTimeEq;

use crate::{
    buffer,
    context::{CancelHandle, ContextHandle, cancellation, context},
    exports::options_snapshot,
    handles::{OptionsHandle, observed},
    result::{FLAG_TRACE, ResultData},
    sources::Source,
    status::{self, Status},
};

/// A direct C call borrows its message; owning source_bytes remains a separate API.
struct BorrowedBytes<'a>(&'a [u8]);

impl CanonicalSource for BorrowedBytes<'_> {
    fn byte_length(&self) -> sigma_core::Result<u64> {
        u64::try_from(self.0.len()).map_err(|_| Error::LimitExceeded("message length exceeds u64"))
    }

    fn iter_chunks(&self, chunk_size: usize) -> sigma_core::Result<SourceChunks<'_>> {
        validate_chunk_size(chunk_size)?;
        Ok(Box::new(
            self.0
                .chunks(chunk_size)
                .map(|chunk| Ok(Cow::Borrowed(chunk))),
        ))
    }
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_hash_bytes(
    ctx: *const ContextHandle,
    msg: *const u8,
    n: usize,
    options: *const OptionsHandle,
    token: *const CancelHandle,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // The exclusive output slot is cleared before inputs or callbacks are used.
        unsafe {
            buffer::publish(out, || {
                let context = context(ctx)?;
                let bytes = buffer::input(msg, n)?;
                let options = options_snapshot(options)?;
                let cancellation = cancellation(token)?;
                let backend = options.resolve_backend(context)?;
                check_cancellation(cancellation).map_err(status::core)?;
                let (_, result) = observed(&options, || {
                    let evaluation = evaluate_source(
                        context,
                        &BorrowedBytes(bytes),
                        backend.as_deref(),
                        cancellation,
                        options.flags() & FLAG_TRACE != 0,
                    )
                    .map_err(status::core)?;
                    Ok(((), evaluation))
                })?;
                Ok(result)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_evaluate(
    ctx: *const ContextHandle,
    source: *mut Source,
    options: *const OptionsHandle,
    token: *const CancelHandle,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // Source is shared across foreign callbacks; its interior guard owns mutation.
        unsafe {
            buffer::publish(out, || {
                let context = context(ctx)?;
                let source = buffer::handle(source)?;
                let options = options_snapshot(options)?;
                let cancellation = cancellation(token)?;
                let backend = options.resolve_backend(context)?;
                let (_, result) = observed(&options, || {
                    Ok((
                        (),
                        source.evaluate(
                            context,
                            options.policy(),
                            backend.as_deref(),
                            cancellation,
                            options.flags() & FLAG_TRACE != 0,
                        )?,
                    ))
                })?;
                Ok(result)
            })
        }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_inspect(
    kind: u32,
    wire: *const u8,
    n: usize,
    out: *mut *mut ResultData,
) -> Status {
    status::boundary(|| {
        // Parsing owns its decoded values and never grants evaluated provenance.
        unsafe { buffer::publish(out, || ResultData::inspect(kind, buffer::input(wire, n)?)) }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_verify(
    expected: *const ContextHandle,
    source: *mut Source,
    kind: u32,
    wire: *const u8,
    n: usize,
    token: *const CancelHandle,
    matched: *mut u8,
) -> Status {
    status::boundary(|| {
        // The result scalar is exclusive and is zero even when validation fails.
        let matched = unsafe { buffer::zero(matched)? };
        // Shared handles remain valid throughout the synchronous foreign call.
        let (expected, source, cancellation, evidence) = unsafe {
            (
                context(expected)?,
                buffer::handle(source)?,
                cancellation(token)?,
                ResultData::inspect(kind, buffer::input(wire, n)?)?,
            )
        };
        if evidence.digest().context() != expected {
            return Ok(());
        }
        // A context discrepancy above never opens a file or consumes a reader.
        let evaluation = source.evaluate(
            expected,
            &SourcePolicy::default(),
            None,
            cancellation,
            false,
        )?;
        let binding_matches = if let Some(explicit) = evidence.explicit() {
            let actual = evaluation
                .prepared()
                .binding()
                .to_bytes()
                .map_err(status::core)?;
            let supplied = explicit.binding().to_bytes().map_err(status::core)?;
            bool::from(actual.ct_eq(&supplied))
        } else {
            true
        };
        *matched = u8::from(
            binding_matches
                && verify_prepared(&evaluation, evidence.digest()).map_err(status::core)?,
        );
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_verify_prepared(
    evaluation: *const ResultData,
    wire: *const u8,
    n: usize,
    matched: *mut u8,
) -> Status {
    status::boundary(|| {
        // No source exists in this path; the immutable result checks its provenance.
        let matched = unsafe { buffer::zero(matched)? };
        *matched = u8::from(
            unsafe { buffer::handle(evaluation)? }
                .verify_prepared(unsafe { buffer::input(wire, n)? })?,
        );
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_validate_trace(evaluation: *const ResultData) -> Status {
    status::boundary(|| {
        // Only a live immutable result is borrowed; no input is recomputed from a source.
        unsafe { buffer::handle(evaluation)? }.validate_trace()
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_result_info(
    result: *const ResultData,
    suite: *mut u16,
    target_round: *mut u64,
    state_count: *mut u64,
    message_bytes: *mut u64,
    flags: *mut u32,
) -> Status {
    status::boundary(|| {
        // Initialize every valid disjoint scalar before propagating any null output.
        let (suite, target_round, state_count, message_bytes, flags) = unsafe {
            (
                buffer::zero(suite),
                buffer::zero(target_round),
                buffer::zero(state_count),
                buffer::zero(message_bytes),
                buffer::zero(flags),
            )
        };
        let (suite, target_round, state_count, message_bytes, flags) =
            (suite?, target_round?, state_count?, message_bytes?, flags?);
        // ResultInfo contains only frozen metadata; this query performs no hashing.
        let info = unsafe { buffer::handle(result)? }.info();
        *suite = info.suite;
        *target_round = info.target_round;
        *state_count = info.state_count;
        *message_bytes = info.message_bytes;
        *flags = info.flags;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_result_copy(
    result: *const ResultData,
    field: u32,
    index: u64,
    branch: u32,
    destination: *mut u8,
    capacity: usize,
    needed: *mut usize,
) -> Status {
    status::boundary(|| {
        // Clearing needed precedes handle/field validation and never touches destination.
        unsafe {
            buffer::zero(needed)?;
        }
        let value = unsafe { buffer::handle(result)? }.field(field, index, branch)?;
        // Source bytes are owned by result and disjoint from the exclusive destination.
        unsafe { buffer::copy(value, destination, capacity, needed) }
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_counts_len(
    result: *const ResultData,
    n: *mut usize,
) -> Status {
    status::boundary(|| {
        // The scalar is initialized before checking observation availability.
        let n = unsafe { buffer::zero(n)? };
        *n = unsafe { buffer::handle(result)? }.counts_len()?;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_counts_get(
    result: *const ResultData,
    index: usize,
    algorithm: *mut u16,
    domain: *mut u16,
    calls: *mut u64,
    input_bytes: *mut u64,
    output_bytes: *mut u64,
) -> Status {
    status::boundary(|| {
        // All valid outputs are zero even when a different output pointer is null.
        let (algorithm, domain, calls, input_bytes, output_bytes) = unsafe {
            (
                buffer::zero(algorithm),
                buffer::zero(domain),
                buffer::zero(calls),
                buffer::zero(input_bytes),
                buffer::zero(output_bytes),
            )
        };
        let (algorithm, domain, calls, input_bytes, output_bytes) =
            (algorithm?, domain?, calls?, input_bytes?, output_bytes?);
        let count = unsafe { buffer::handle(result)? }.count(index)?;
        *algorithm = count.algorithm.into();
        *domain = count.domain.into();
        *calls = count.calls;
        *input_bytes = count.input_bytes;
        *output_bytes = count.output_bytes;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_capture_len(
    result: *const ResultData,
    n: *mut usize,
) -> Status {
    status::boundary(|| {
        // The scalar remains zero if capture was not explicitly requested.
        let n = unsafe { buffer::zero(n)? };
        *n = unsafe { buffer::handle(result)? }.capture_len()?;
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_capture_algorithm(
    result: *const ResultData,
    index: usize,
    algorithm: *mut u16,
) -> Status {
    status::boundary(|| {
        // Only a copied algorithm ID is returned; the immutable result retains ownership.
        let algorithm = unsafe { buffer::zero(algorithm)? };
        *algorithm = unsafe { buffer::handle(result)? }
            .capture_algorithm(index)?
            .into();
        Ok(())
    })
}

#[unsafe(no_mangle)]
pub(crate) unsafe extern "C" fn sigma_v1_result_free(result: *mut ResultData) {
    // Null is accepted; a nonnull pointer transfers sole ownership exactly once.
    unsafe { buffer::free(result) }
}

#[cfg(test)]
mod tests {
    use std::{ffi::c_void, path::Path, ptr};

    use sigma_core::{
        Context, Suite,
        crypto::primitives::hash_bytes,
        instrumentation::{capture_oracle_inputs, count_primitives, observe_phases},
        spec::ids::{AlgorithmId, DomainId},
    };

    use super::*;
    use crate::{backend::Tasks, options::Options};

    struct OwnedResult(*mut ResultData);
    impl Drop for OwnedResult {
        fn drop(&mut self) {
            // This test owner returns its unique allocation exactly once.
            unsafe { sigma_v1_result_free(self.0) }
        }
    }

    fn context_handle(suite: Suite, salt: &[u8]) -> ContextHandle {
        ContextHandle(Context::for_suite(suite, salt, &[], &[]).unwrap())
    }

    fn make_result(context: &ContextHandle, options: *const OptionsHandle) -> OwnedResult {
        let mut result = ptr::null_mut();
        // Every borrowed input is live, immutable and disjoint from the output slot.
        assert_eq!(
            unsafe {
                sigma_v1_hash_bytes(
                    context,
                    b"ab\0c".as_ptr(),
                    4,
                    options,
                    ptr::null(),
                    &mut result,
                )
            },
            status::OK
        );
        assert!(!result.is_null());
        OwnedResult(result)
    }

    fn copy(result: &OwnedResult, field: u32) -> Vec<u8> {
        let mut needed = usize::MAX;
        // Queries and both destination slices satisfy the disjoint output contract.
        unsafe {
            assert_eq!(
                sigma_v1_result_copy(result.0, field, 0, 0, ptr::null_mut(), 0, &mut needed),
                status::OK
            );
            let mut value = vec![0xa5; needed + 3];
            if needed != 0 {
                assert_eq!(
                    sigma_v1_result_copy(
                        result.0,
                        field,
                        0,
                        0,
                        value.as_mut_ptr(),
                        needed - 1,
                        &mut needed
                    ),
                    status::BUFFER
                );
                assert!(value.iter().all(|byte| *byte == 0xa5));
            }
            assert_eq!(
                sigma_v1_result_copy(
                    result.0,
                    field,
                    0,
                    0,
                    value.as_mut_ptr(),
                    needed,
                    &mut needed
                ),
                status::OK
            );
            assert_eq!(&value[needed..], &[0xa5; 3]);
            value.truncate(needed);
            value
        }
    }

    struct FixtureReader<'a>(&'a [u8]);
    impl<'a> FixtureReader<'a> {
        fn count(&mut self) -> usize {
            let (value, rest) = self.0.split_at(4);
            self.0 = rest;
            u32::from_be_bytes(value.try_into().unwrap()) as usize
        }
        fn blob(&mut self) -> &'a [u8] {
            let length = self.count();
            let (value, rest) = self.0.split_at(length);
            self.0 = rest;
            value
        }
        fn skip_rows(&mut self) {
            for _ in 0..self.count() {
                self.blob();
            }
        }
    }

    #[test]
    fn frozen_original_kats_cross_the_c_boundary_and_outlive_borrowed_inputs() {
        // Original-only fixture and provenance are shared with the core's 282-case
        // trajectory test; no expected value is generated by the candidate.
        let fixture = std::fs::read(
            Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("../sigma-core/tests/fixtures/trajectory-cases.bin"),
        )
        .unwrap();
        assert_eq!(&fixture[..8], b"SIGMATJ1");
        let mut reader = FixtureReader(&fixture[8..]);
        let cases = reader.count();
        assert_eq!(cases, 282);
        let mut tested = 0;
        for _ in 0..cases {
            let case = reader.blob();
            let message = reader.blob();
            let context = reader.blob();
            for _ in 0..3 {
                reader.blob();
            } // binding, parameters, initial plan
            for _ in 0..4 {
                reader.skip_rows();
            } // states, histories, plans, round bindings
            for _ in 0..reader.count() {
                reader.skip_rows();
            }
            reader.skip_rows();
            reader.blob();
            reader.blob(); // folds, header, window
            let expected = reader.blob();
            if !case.starts_with(b"kat/") {
                continue;
            }
            tested += 1;
            let mut message = message.to_vec();
            let context = ContextHandle(Context::from_bytes(context).unwrap());
            let mut result = ptr::null_mut();
            // The input is borrowed during the call, then overwritten and released.
            assert_eq!(
                unsafe {
                    sigma_v1_hash_bytes(
                        &context,
                        message.as_ptr(),
                        message.len(),
                        ptr::null(),
                        ptr::null(),
                        &mut result,
                    )
                },
                status::OK
            );
            let result = OwnedResult(result);
            message.fill(0);
            drop(message);
            drop(context);
            assert_eq!(
                copy(&result, 1),
                expected,
                "{}",
                String::from_utf8_lossy(case)
            );
            assert_eq!(copy(&result, 1), expected);
        }
        assert_eq!(tested, 3);
        assert!(reader.0.is_empty());
    }

    #[test]
    fn evaluated_trace_and_inspected_evidence_keep_distinct_provenance() {
        let context = context_handle(Suite::Deep, b"operation provenance");
        let mut logical = Options::default();
        logical.observe(1 | 8, 0).unwrap();
        let options = OptionsHandle::new(logical);
        let source = Source::bytes(b"ab\0c").unwrap();
        let mut result = ptr::null_mut();
        // A shared Source handle delegates mutation to its interior reentry guard.
        assert_eq!(
            unsafe {
                sigma_v1_evaluate(
                    &context,
                    ptr::from_ref(&source).cast_mut(),
                    &options,
                    ptr::null(),
                    &mut result,
                )
            },
            status::OK
        );
        let result = OwnedResult(result);
        drop(source);
        drop(context);
        drop(options);
        assert_eq!(unsafe { sigma_v1_validate_trace(result.0) }, status::OK);
        let wire = copy(&result, 1);
        let audit = copy(&result, 11);
        for (kind, data) in [(1, &wire), (2, &audit)] {
            let mut inspected = ptr::null_mut();
            let mut matched = 9;
            // Each inspect publishes a new owner independent of its input buffer.
            assert_eq!(
                unsafe { sigma_v1_inspect(kind, data.as_ptr(), data.len(), &mut inspected) },
                status::OK
            );
            let inspected = OwnedResult(inspected);
            assert_eq!(copy(&inspected, 1), wire);
            assert_eq!(
                unsafe {
                    sigma_v1_verify_prepared(inspected.0, wire.as_ptr(), wire.len(), &mut matched)
                },
                status::STATE
            );
            assert_eq!(matched, 0);
            assert_eq!(
                unsafe { sigma_v1_validate_trace(inspected.0) },
                status::STATE
            );
        }
        let mut matched = 9;
        assert_eq!(
            unsafe { sigma_v1_verify_prepared(result.0, wire.as_ptr(), wire.len(), &mut matched) },
            status::OK
        );
        assert_eq!(matched, 1);
        let mut suite = 0;
        let mut target = 0;
        let mut count = 0;
        let mut bytes = 0;
        let mut flags = 0;
        assert_eq!(
            unsafe {
                sigma_v1_result_info(
                    result.0,
                    &mut suite,
                    &mut target,
                    &mut count,
                    &mut bytes,
                    &mut flags,
                )
            },
            status::OK
        );
        assert_eq!((suite, bytes, flags), (u16::from(Suite::Deep), 4, 9));
        assert!((2..=32).contains(&target));
        assert!((2..=4).contains(&count));
    }

    #[test]
    fn invalid_arguments_clear_all_valid_outputs_and_preserve_destinations() {
        let context = context_handle(Suite::Wide, b"output validation");
        let result = make_result(&context, ptr::null());
        let mut suite = 9;
        let mut target = 9;
        let mut count = 9;
        let mut bytes = 9;
        let mut flags = 9;
        // Even when the first mandatory output is null, every later valid one clears.
        assert_eq!(
            unsafe {
                sigma_v1_result_info(
                    result.0,
                    ptr::null_mut(),
                    &mut target,
                    &mut count,
                    &mut bytes,
                    &mut flags,
                )
            },
            status::ARGUMENT
        );
        assert_eq!((target, count, bytes, flags), (0, 0, 0, 0));
        assert_eq!(
            unsafe {
                sigma_v1_result_info(
                    ptr::null(),
                    &mut suite,
                    &mut target,
                    &mut count,
                    &mut bytes,
                    &mut flags,
                )
            },
            status::ARGUMENT
        );
        assert_eq!((suite, target, count, bytes, flags), (0, 0, 0, 0, 0));
        let mut domain = 9;
        let mut calls = 9;
        let mut input = 9;
        let mut output = 9;
        assert_eq!(
            unsafe {
                sigma_v1_counts_get(
                    result.0,
                    0,
                    ptr::null_mut(),
                    &mut domain,
                    &mut calls,
                    &mut input,
                    &mut output,
                )
            },
            status::ARGUMENT
        );
        assert_eq!((domain, calls, input, output), (0, 0, 0, 0));
        let mut destination = [0xa5; 16];
        let mut needed = 99;
        for (field, index, branch, expected) in [
            (99, 0, 0, status::ARGUMENT),
            (1, 1, 0, status::RANGE),
            (1, 0, 1, status::RANGE),
            (12, 0, 0, status::STATE),
        ] {
            assert_eq!(
                unsafe {
                    sigma_v1_result_copy(
                        result.0,
                        field,
                        index,
                        branch,
                        destination.as_mut_ptr(),
                        destination.len(),
                        &mut needed,
                    )
                },
                expected
            );
            assert_eq!(needed, 0);
            assert_eq!(destination, [0xa5; 16]);
        }
        assert_eq!(
            unsafe {
                sigma_v1_result_copy(
                    result.0,
                    1,
                    0,
                    0,
                    destination.as_mut_ptr(),
                    usize::MAX,
                    &mut needed,
                )
            },
            status::RANGE
        );
        assert_eq!(needed, 0);
        assert_eq!(destination, [0xa5; 16]);
        let mut length = 99;
        let mut algorithm = 99;
        assert_eq!(
            unsafe { sigma_v1_counts_len(result.0, &mut length) },
            status::STATE
        );
        assert_eq!(length, 0);
        length = 99;
        assert_eq!(
            unsafe { sigma_v1_capture_len(result.0, &mut length) },
            status::STATE
        );
        assert_eq!(length, 0);
        assert_eq!(
            unsafe { sigma_v1_capture_algorithm(result.0, 0, &mut algorithm) },
            status::STATE
        );
        assert_eq!(algorithm, 0);
        let mut invalid = ptr::dangling_mut();
        assert_eq!(
            unsafe { sigma_v1_inspect(99, ptr::null(), 0, &mut invalid) },
            status::ARGUMENT
        );
        assert!(invalid.is_null());
        invalid = ptr::dangling_mut();
        assert_eq!(
            unsafe { sigma_v1_inspect(1, b"invalid".as_ptr(), 7, &mut invalid) },
            status::DECODE
        );
        assert!(invalid.is_null());
        let mut matched = 99;
        assert_eq!(
            unsafe { sigma_v1_verify_prepared(result.0, ptr::null(), 1, &mut matched) },
            status::ARGUMENT
        );
        assert_eq!(matched, 0);
        // NULL/zero is a valid borrowed message; NULL/nonzero is rejected first.
        invalid = ptr::dangling_mut();
        assert_eq!(
            unsafe {
                sigma_v1_hash_bytes(
                    &context,
                    ptr::null(),
                    1,
                    ptr::null(),
                    ptr::null(),
                    &mut invalid,
                )
            },
            status::ARGUMENT
        );
        assert!(invalid.is_null());
        assert_eq!(
            unsafe {
                sigma_v1_hash_bytes(
                    &context,
                    ptr::null(),
                    0,
                    ptr::null(),
                    ptr::null(),
                    &mut invalid,
                )
            },
            status::OK
        );
        drop(OwnedResult(invalid));
        // Null destruction is explicitly idempotent and never calls foreign code.
        unsafe { sigma_v1_result_free(ptr::null_mut()) };
    }

    #[test]
    fn observation_flags_are_independent_and_copy_queries_do_no_primitive_work() {
        let context = context_handle(Suite::DeepVector, b"observation exports");
        let mut logical = Options::default();
        logical.observe(2 | 4 | 8, 8 << 20).unwrap();
        let options = OptionsHandle::new(logical);
        let result = make_result(&context, &options);
        let mut suite = 0;
        let mut target = 0;
        let mut states = 0;
        let mut bytes = 0;
        let mut flags = 0;
        assert_eq!(
            unsafe {
                sigma_v1_result_info(
                    result.0,
                    &mut suite,
                    &mut target,
                    &mut states,
                    &mut bytes,
                    &mut flags,
                )
            },
            status::OK
        );
        assert_eq!(flags, 14);
        assert_eq!(unsafe { sigma_v1_validate_trace(result.0) }, status::STATE);
        let mut counts = 0;
        let mut captures = 0;
        assert_eq!(
            unsafe { sigma_v1_counts_len(result.0, &mut counts) },
            status::OK
        );
        assert!(counts > 0);
        assert_eq!(
            unsafe { sigma_v1_capture_len(result.0, &mut captures) },
            status::OK
        );
        assert!(captures > 0);
        let mut previous = None;
        for index in 0..counts {
            let mut algorithm = 0;
            let mut domain = 0;
            let mut calls = 0;
            let mut input = 0;
            let mut output = 0;
            assert_eq!(
                unsafe {
                    sigma_v1_counts_get(
                        result.0,
                        index,
                        &mut algorithm,
                        &mut domain,
                        &mut calls,
                        &mut input,
                        &mut output,
                    )
                },
                status::OK
            );
            assert!(AlgorithmId::try_from(algorithm).is_ok());
            assert!(DomainId::try_from(domain).is_ok());
            assert!(calls > 0);
            assert!(output > 0);
            if let Some(previous) = previous {
                assert!(previous < (algorithm, domain));
            }
            previous = Some((algorithm, domain));
        }
        let mut algorithm = 99;
        assert_eq!(
            unsafe { sigma_v1_capture_algorithm(result.0, captures, &mut algorithm) },
            status::RANGE
        );
        assert_eq!(algorithm, 0);
        assert_eq!(
            unsafe { sigma_v1_capture_algorithm(result.0, 0, &mut algorithm) },
            status::OK
        );
        assert!(AlgorithmId::try_from(algorithm).is_ok());
        let counter = count_primitives();
        let capture = capture_oracle_inputs(0);
        for _ in 0..2 {
            copy(&result, 1);
            copy(&result, 5);
            copy(&result, 11);
            copy(&result, 12);
        }
        assert!(counter.counts().is_empty());
        assert!(counter.physical_counts().is_empty());
        assert!(capture.records().is_empty());
    }

    struct Input {
        position: usize,
        calls: usize,
        fail: bool,
    }

    unsafe extern "C" fn read(
        user: *mut c_void,
        destination: *mut u8,
        capacity: usize,
        written: *mut usize,
    ) -> Status {
        // Tests lend one live Input for this synchronous callback and never reenter it.
        let input = unsafe { &mut *user.cast::<Input>() };
        input.calls += 1;
        if input.fail {
            unsafe {
                *written = usize::MAX;
            }
            return status::IO;
        }
        let data = b"ab\0c";
        let count = (data.len() - input.position).min(capacity);
        // The initialized input and exclusive callback outputs are disjoint.
        unsafe {
            ptr::copy_nonoverlapping(data.as_ptr().add(input.position), destination, count);
            *written = count;
        }
        input.position += count;
        status::OK
    }

    #[test]
    fn verify_discrepancy_precedes_reader_consumption_and_errors_remain_errors() {
        let context = context_handle(Suite::Deep, b"verify context");
        let other = context_handle(Suite::Deep, b"different context");
        let mut logical = Options::default();
        logical.observe(8, 0).unwrap();
        let options = OptionsHandle::new(logical);
        let result = make_result(&context, &options);
        let token = CancelHandle(sigma_core::rounds::control::CancellationToken::new());
        token.0.cancel();
        for (kind, data) in [(1, copy(&result, 1)), (2, copy(&result, 11))] {
            let mut input = Input {
                position: 0,
                calls: 0,
                fail: false,
            };
            // Source borrows Input until dropped and only enters the callbacks here.
            let source =
                unsafe { Source::reader(Some(read), ptr::from_mut(&mut input).cast()) }.unwrap();
            let source_pointer = ptr::from_ref(&source).cast_mut();
            let mut matched = 99;
            assert_eq!(
                unsafe {
                    sigma_v1_verify(
                        &other,
                        source_pointer,
                        kind,
                        data.as_ptr(),
                        data.len(),
                        &token,
                        &mut matched,
                    )
                },
                status::OK
            );
            assert_eq!(matched, 0);
            assert_eq!(input.calls, 0);
            assert_eq!(
                unsafe {
                    sigma_v1_verify(
                        &context,
                        source_pointer,
                        kind,
                        data.as_ptr(),
                        data.len(),
                        ptr::null(),
                        &mut matched,
                    )
                },
                status::OK
            );
            assert_eq!(matched, 1);
            assert!(input.calls > 0);
            matched = 99;
            assert_eq!(
                unsafe {
                    sigma_v1_verify(
                        &context,
                        source_pointer,
                        kind,
                        data.as_ptr(),
                        data.len(),
                        ptr::null(),
                        &mut matched,
                    )
                },
                status::STATE
            );
            assert_eq!(matched, 0);
            let wrong_message = Source::bytes(b"ab\0d").unwrap();
            matched = 99;
            assert_eq!(
                unsafe {
                    sigma_v1_verify(
                        &context,
                        ptr::from_ref(&wrong_message).cast_mut(),
                        kind,
                        data.as_ptr(),
                        data.len(),
                        ptr::null(),
                        &mut matched,
                    )
                },
                status::OK
            );
            assert_eq!(matched, 0);
        }
        let mut input = Input {
            position: 0,
            calls: 0,
            fail: true,
        };
        let source =
            unsafe { Source::reader(Some(read), ptr::from_mut(&mut input).cast()) }.unwrap();
        let wire = copy(&result, 1);
        let mut matched = 99;
        assert_eq!(
            unsafe {
                sigma_v1_verify(
                    &context,
                    ptr::from_ref(&source).cast_mut(),
                    1,
                    wire.as_ptr(),
                    wire.len(),
                    ptr::null(),
                    &mut matched,
                )
            },
            status::CALLBACK
        );
        assert_eq!(matched, 0);
        assert_eq!(input.calls, 1);
        #[cfg(unix)]
        {
            let source = Source::file(1, b"/sigma-ffi-test-missing/input", 0).unwrap();
            assert_eq!(
                unsafe {
                    sigma_v1_verify(
                        &other,
                        ptr::from_ref(&source).cast_mut(),
                        1,
                        wire.as_ptr(),
                        wire.len(),
                        ptr::null(),
                        &mut matched,
                    )
                },
                status::OK
            );
            assert_eq!(matched, 0);
            assert_eq!(
                unsafe {
                    sigma_v1_verify(
                        &context,
                        ptr::from_ref(&source).cast_mut(),
                        1,
                        wire.as_ptr(),
                        wire.len(),
                        ptr::null(),
                        &mut matched,
                    )
                },
                status::IO
            );
            assert_eq!(matched, 0);
        }
    }

    #[test]
    fn cancellation_and_backend_validation_leave_an_unread_reader_reusable() {
        let context = context_handle(Suite::Wide, b"unread source");
        let mut input = Input {
            position: 0,
            calls: 0,
            fail: false,
        };
        let source =
            unsafe { Source::reader(Some(read), ptr::from_mut(&mut input).cast()) }.unwrap();
        let source_pointer = ptr::from_ref(&source).cast_mut();
        let token = CancelHandle(sigma_core::rounds::control::CancellationToken::new());
        token.0.cancel();
        let mut result = ptr::dangling_mut();
        assert_eq!(
            unsafe {
                sigma_v1_evaluate(&context, source_pointer, ptr::null(), &token, &mut result)
            },
            status::CANCELLED
        );
        assert!(result.is_null());
        assert_eq!(input.calls, 0);
        let mut logical = Options::default();
        logical.backend(1, 0).unwrap();
        let options = OptionsHandle::new(logical);
        assert_eq!(
            unsafe {
                sigma_v1_evaluate(&context, source_pointer, &options, ptr::null(), &mut result)
            },
            status::ARGUMENT
        );
        assert!(result.is_null());
        assert_eq!(input.calls, 0);
        assert_eq!(
            unsafe {
                sigma_v1_evaluate(
                    &context,
                    source_pointer,
                    ptr::null(),
                    ptr::null(),
                    &mut result,
                )
            },
            status::OK
        );
        drop(OwnedResult(result));
        assert!(input.calls > 0);
        result = ptr::dangling_mut();
        let counter = count_primitives();
        assert_eq!(
            unsafe {
                sigma_v1_hash_bytes(
                    &context,
                    b"abc".as_ptr(),
                    3,
                    ptr::null(),
                    &token,
                    &mut result,
                )
            },
            status::CANCELLED
        );
        assert!(result.is_null());
        assert!(counter.counts().is_empty());
    }

    unsafe extern "C" fn failed_backend(_: *mut c_void, _: *mut Tasks) -> Status {
        status::IO
    }

    unsafe extern "C" fn ignored_invalid_submission(_: *mut c_void, pointer: *mut Tasks) -> Status {
        // The export must poison this batch even when its status is ignored.
        let _ = unsafe { crate::exports::sigma_v1_task_submit(pointer, 0, ptr::null(), 1) };
        let tasks = unsafe { &*pointer };
        let length = match tasks.len() {
            Ok(length) => length,
            Err(code) => return code,
        };
        for index in 0..length {
            let task = match tasks.get(index) {
                Ok(task) => task,
                Err(code) => return code,
            };
            let value = match hash_bytes(task.algorithm(), task.domain(), task.frame()) {
                Ok(value) => value,
                Err(_) => return status::INTERNAL,
            };
            let _ = tasks.submit(task.position(), &value);
        }
        status::OK
    }

    #[test]
    fn foreign_callback_failure_and_ignored_bad_submission_have_distinct_categories() {
        let context = context_handle(Suite::Deep, b"custom exports");
        for (run, expected) in [
            (failed_backend as crate::backend::RunFn, status::CALLBACK),
            (
                ignored_invalid_submission as crate::backend::RunFn,
                status::BACKEND,
            ),
        ] {
            let mut logical = Options::default();
            // Stateless callbacks remain live and never unwind or retain their batch.
            unsafe { logical.custom(Some(run), ptr::null_mut()) }.unwrap();
            let options = OptionsHandle::new(logical);
            let mut result = ptr::dangling_mut();
            assert_eq!(
                unsafe {
                    sigma_v1_hash_bytes(
                        &context,
                        b"abc".as_ptr(),
                        3,
                        &options,
                        ptr::null(),
                        &mut result,
                    )
                },
                expected
            );
            assert!(result.is_null());
        }
    }

    #[test]
    fn quota_errors_and_internal_unwinding_never_publish_partial_results() {
        let context = context_handle(Suite::Deep, b"failed publication");
        let mut logical = Options::default();
        logical.observe(2 | 4, 1).unwrap();
        let options = OptionsHandle::new(logical);
        let mut result = ptr::dangling_mut();
        let counter = count_primitives();
        assert_eq!(
            unsafe {
                sigma_v1_hash_bytes(
                    &context,
                    b"abc".as_ptr(),
                    3,
                    &options,
                    ptr::null(),
                    &mut result,
                )
            },
            status::LIMIT
        );
        assert!(result.is_null());
        assert!(counter.counts().is_empty());
        hash_bytes(AlgorithmId::Sha512, DomainId::InitFrame, b"scope restored").unwrap();
        assert_eq!(counter.counts().len(), 1);
        drop(counter);
        let scope = observe_phases(|_| panic!("injected internal phase failure"));
        result = ptr::dangling_mut();
        assert_eq!(
            unsafe {
                sigma_v1_hash_bytes(
                    &context,
                    b"abc".as_ptr(),
                    3,
                    ptr::null(),
                    ptr::null(),
                    &mut result,
                )
            },
            status::INTERNAL
        );
        assert!(result.is_null());
        drop(scope);
        drop(make_result(&context, ptr::null()));
    }
}
