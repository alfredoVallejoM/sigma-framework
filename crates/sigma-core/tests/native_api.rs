//! Exercise the crate as an external consumer, including ownership and scoped observers.
use sigma_core::{
    Context, Digest, Error, Result, SliceSource, Suite,
    backends::SERIAL_DEEP_BRANCH_BACKEND,
    evaluate, evaluate_bytes, hash_bytes,
    instrumentation::{
        OracleInput, active_capture, active_counters, capture_oracle_inputs, count_primitives,
        extend_oracle_inputs, record_oracle_input, record_primitive_call, without_compatibility,
    },
    rounds::{
        control::{CancellationToken, checked_source},
        trajectory::{evaluate_deep_bytes, evaluate_deep_vector_bytes, evaluate_wide_bytes},
    },
    sources::CanonicalSource,
    spec::ids::{AlgorithmId, DomainId},
    validation::require_int,
    verify, verify_bytes, verify_structure,
};
use std::borrow::Cow;

#[test]
fn public_api_and_profile_specific_paths_agree() -> Result<()> {
    for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
        let ctx = Context::for_suite(suite, b"salt", b"challenge", b"app")?;
        let msg = b"\0a\xffb";
        let src = SliceSource::new(msg);
        let reference = hash_bytes(&ctx, msg, None, None)?;
        let wire = reference.to_bytes()?;
        verify_structure(&wire)?;
        let parsed = Digest::from_bytes(&wire)?;
        assert!(verify(&src, &parsed, &ctx)?);
        assert!(verify_bytes(msg, &parsed, &ctx)?);
        assert!(!verify_bytes(b"a different message", &parsed, &ctx)?);
        let serial = &SERIAL_DEEP_BRANCH_BACKEND;
        let typed = match suite {
            Suite::Wide => evaluate_wide_bytes(&ctx, msg, None, true),
            Suite::Deep => evaluate_deep_bytes(&ctx, msg, serial, None, true),
            Suite::DeepVector => evaluate_deep_vector_bytes(&ctx, msg, serial, None, true),
        }?;
        for detailed in [
            typed,
            evaluate(&ctx, &src, None, None)?,
            evaluate_bytes(&ctx, msg, None, None, true)?,
        ] {
            assert!(detailed.trace().is_some());
            detailed.validate_trace()?;
            assert_eq!(detailed.into_digest()?.to_bytes()?, wire);
        }
        let compact = evaluate_bytes(&ctx, msg, None, None, false)?;
        assert!(compact.trace().is_none());
        assert_eq!(compact.into_digest()?.to_bytes()?, wire);
        let stop = CancellationToken::new();
        stop.cancel();
        assert!(matches!(
            hash_bytes(&ctx, msg, None, Some(&stop)),
            Err(Error::Cancelled)
        ));
    }
    Ok(())
}

#[test]
fn slices_replay_without_copying_and_stop_on_cancellation() -> Result<()> {
    let msg = vec![111u8; 513];
    let src = SliceSource::new(&msg);
    assert!(src.iter_chunks(0).is_err());
    let plain = checked_source(&src, None);
    assert_eq!(plain.byte_length()?, 513);
    for chunk_size in [1, 64, 512, 1024] {
        let mut offset = 0;
        for chunk in plain.iter_chunks(chunk_size)? {
            let Cow::Borrowed(bytes) = chunk? else {
                panic!("copied message")
            };
            assert_eq!(bytes.as_ptr(), msg[offset..].as_ptr());
            offset += bytes.len();
        }
        assert_eq!(offset, msg.len());
    }
    let token = CancellationToken::new();
    let checked = checked_source(&src, Some(&token));
    let mut chunks = checked.iter_chunks(128)?;
    assert_eq!(chunks.next().unwrap()?.len(), 128);
    token.cancel();
    assert!(matches!(chunks.next(), Some(Err(Error::Cancelled))));
    assert!(chunks.next().is_none());
    assert!(matches!(checked.byte_length(), Err(Error::Cancelled)));
    assert_eq!(plain.byte_length()?, 513);
    Ok(())
}

#[test]
fn active_handles_preserve_nesting_and_reject_over_budget_batches_atomically() -> Result<()> {
    let algorithm = AlgorithmId::Sha512;
    assert!(active_capture().is_none() && active_counters().is_none());
    let counts = count_primitives();
    let capture = capture_oracle_inputs(4);
    record_primitive_call(algorithm, DomainId::AnchorBranch, 2, 64)?;
    record_oracle_input(algorithm, b"ab")?;
    let handle = active_counters().unwrap();
    handle.merge(&counts.counts())?;
    assert_eq!(counts.counts()[0].calls, 2);
    assert_eq!(counts.counts()[0].input_bytes, 4);
    drop(handle);
    without_compatibility(|| {
        assert!(active_capture().is_none() && active_counters().is_none());
    });
    let record = |bytes: &[u8]| OracleInput {
        algorithm,
        data: bytes.to_vec(),
    };
    assert!(matches!(
        extend_oracle_inputs(vec![record(b"c"), record(b"de")]),
        Err(Error::LimitExceeded(_))
    ));
    assert_eq!(capture.retained_bytes(), 2);
    assert_eq!(capture.records(), vec![record(b"ab")]);
    {
        let inner = capture_oracle_inputs(1);
        extend_oracle_inputs(vec![record(b"z")])?;
        assert_eq!(inner.records(), vec![record(b"z")]);
    }
    extend_oracle_inputs(vec![record(b"cd")])?;
    let snapshot = active_capture().unwrap();
    drop(capture);
    drop(counts);
    assert!(active_capture().is_none() && active_counters().is_none());
    assert_eq!(snapshot.records(), vec![record(b"ab"), record(b"cd")]);
    Ok(())
}

#[test]
fn integer_validation_is_inclusive_and_rejects_reversed_bounds() {
    let end = i128::from(u64::MAX);
    for v in [0, end] {
        assert_eq!(require_int("length", v, 0, end).unwrap(), v);
    }
    for v in [-1, end + 1] {
        assert!(require_int("length", v, 0, end).is_err());
    }
    assert!(require_int("invalid range", 2, 3, 1).is_err());
}
