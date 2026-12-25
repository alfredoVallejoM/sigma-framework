use std::cell::Cell;

use sigma_core::binding::PersistentBinding;
use sigma_core::instrumentation::capture_oracle_inputs;
use sigma_core::outputs::{
    Digest, ExplicitAuditEvidence, digest_from_evaluation, verify_explicit_full, verify_full,
    verify_prepared, verify_structure,
};
use sigma_core::rounds::{control::CancellationToken, evaluate::evaluate_bytes};
use sigma_core::sources::{BytesSource, CanonicalSource, SourceChunks};
use sigma_core::spec::encoding::Cursor;
use sigma_core::{Context, Error, Result};

struct FullCase {
    name: &'static str,
    message: &'static [u8],
    wire: &'static [u8],
    context: &'static [u8],
}
struct Fixture {
    context: Context,
    message: &'static [u8],
    wire: &'static [u8],
    binding: &'static [u8],
    explicit: &'static [u8],
    structural: Vec<(&'static str, &'static [u8])>,
    full: Vec<FullCase>,
}

fn field(cursor: &mut Cursor<'static>) -> &'static [u8] {
    let length = cursor.read_uint(4).unwrap() as usize;
    cursor.take(length).unwrap()
}

fn fixtures() -> Vec<Fixture> {
    let mut cursor = Cursor::new(include_bytes!(
        "../../../conformance/negative-fixtures/cases.bin"
    ));
    assert_eq!(cursor.take(8).unwrap(), b"SIGOUT2\0");
    assert_eq!(cursor.read_uint(2).unwrap(), 3);
    let mut fixtures = Vec::new();
    for _ in 0..3 {
        let suite = cursor.read_uint(2).unwrap();
        let context = Context::from_bytes(field(&mut cursor)).unwrap();
        assert_eq!(u64::from(u16::from(context.fields().suite_id)), suite);
        let message = field(&mut cursor);
        let wire = field(&mut cursor);
        let binding = field(&mut cursor);
        let explicit = field(&mut cursor);
        assert_eq!(cursor.read_uint(2).unwrap(), 12);
        let structural = (0..12)
            .map(|_| {
                (
                    std::str::from_utf8(field(&mut cursor)).unwrap(),
                    field(&mut cursor),
                )
            })
            .collect();
        assert_eq!(cursor.read_uint(2).unwrap(), 4);
        let full = (0..4)
            .map(|_| FullCase {
                name: std::str::from_utf8(field(&mut cursor)).unwrap(),
                message: field(&mut cursor),
                wire: field(&mut cursor),
                context: field(&mut cursor),
            })
            .collect();
        fixtures.push(Fixture {
            context,
            message,
            wire,
            binding,
            explicit,
            structural,
            full,
        });
    }
    cursor.finish().unwrap();
    fixtures
}

#[test]
fn complete_python_wire_and_all_48_original_negative_contracts() -> Result<()> {
    let mut structural = 0;
    let mut full = 0;
    for fixture in fixtures() {
        let digest = Digest::from_bytes(fixture.wire)?;
        assert_eq!(digest.to_bytes()?, fixture.wire);
        let inspection = verify_structure(fixture.wire)?;
        assert!(inspection.structure_valid());
        assert!(!inspection.message_binding_verified());
        assert_eq!(inspection.evidence(), &digest);
        assert!(ExplicitAuditEvidence::from_bytes(fixture.wire).is_err());
        assert!(Digest::from_bytes(fixture.explicit).is_err());
        let binding = PersistentBinding::from_bytes(fixture.binding)?;
        let audit = ExplicitAuditEvidence::new(digest.clone(), binding)?;
        assert_eq!(audit.to_bytes()?, fixture.explicit);
        assert_eq!(ExplicitAuditEvidence::from_bytes(fixture.explicit)?, audit);
        let source = BytesSource::new(fixture.message.to_vec());
        assert!(verify_full(&source, &digest, &fixture.context, None)?);
        assert!(verify_explicit_full(
            &source,
            &audit,
            &fixture.context,
            None
        )?);
        let evaluation = evaluate_bytes(&fixture.context, fixture.message, None, None, false)?;
        assert_eq!(digest_from_evaluation(&evaluation)?, digest);
        assert!(verify_prepared(&evaluation, &digest)?);
        for (name, wire) in fixture.structural {
            assert!(
                matches!(Digest::from_bytes(wire), Err(Error::Decode(_))),
                "{name}"
            );
            structural += 1;
        }
        for case in fixture.full {
            let altered = Digest::from_bytes(case.wire)?;
            let context = Context::from_bytes(case.context)?;
            let source = BytesSource::new(case.message.to_vec());
            assert!(
                !verify_full(&source, &altered, &context, None)?,
                "{}",
                case.name
            );
            full += 1;
        }
    }
    assert_eq!((structural, full), (36, 12));
    Ok(())
}

struct FailingSource(Cell<usize>);
impl CanonicalSource for FailingSource {
    fn byte_length(&self) -> Result<u64> {
        self.0.set(self.0.get() + 1);
        Err(std::io::Error::other("reference sentinel").into())
    }
    fn iter_chunks(&self, _: usize) -> Result<SourceChunks<'_>> {
        panic!("a failing length callback must prevent reading")
    }
}

#[test]
fn different_context_prevents_io_and_io_and_cancellation_remain_errors() -> Result<()> {
    for fixture in fixtures() {
        let digest = Digest::from_bytes(fixture.wire)?;
        let audit = ExplicitAuditEvidence::from_bytes(fixture.explicit)?;
        let different = Context::from_bytes(fixture.full[0].context)?;
        let source = FailingSource(Cell::new(0));
        let cancel = CancellationToken::new();
        cancel.cancel();
        assert!(!verify_full(&source, &digest, &different, Some(&cancel))?);
        assert!(!verify_explicit_full(
            &source,
            &audit,
            &different,
            Some(&cancel)
        )?);
        assert_eq!(source.0.get(), 0);
        assert!(matches!(
            verify_full(&source, &digest, &fixture.context, Some(&cancel)),
            Err(Error::Cancelled)
        ));
        assert_eq!(source.0.get(), 0);
        assert!(matches!(
            verify_full(&source, &digest, &fixture.context, None),
            Err(Error::Io(_))
        ));
        assert!(source.0.get() > 0);
    }
    Ok(())
}

#[test]
fn valid_parsers_preserve_capture_quota_errors() -> Result<()> {
    for fixture in fixtures() {
        {
            let _capture = capture_oracle_inputs(0);
            assert!(matches!(
                Digest::from_bytes(fixture.wire),
                Err(Error::LimitExceeded(_))
            ));
            assert!(matches!(
                ExplicitAuditEvidence::from_bytes(fixture.explicit),
                Err(Error::LimitExceeded(_))
            ));
        }
        let digest_capture_bytes = {
            let capture = capture_oracle_inputs(1 << 20);
            Digest::from_bytes(fixture.wire)?;
            capture.retained_bytes()
        };
        let capture = capture_oracle_inputs(digest_capture_bytes);
        assert!(matches!(
            ExplicitAuditEvidence::from_bytes(fixture.explicit),
            Err(Error::LimitExceeded(_))
        ));
        assert_eq!(capture.retained_bytes(), digest_capture_bytes);
    }
    Ok(())
}

#[test]
fn explicit_envelope_rejects_all_reference_negatives_and_operational_failures() -> Result<()> {
    let mut cursor = Cursor::new(include_bytes!(
        "../../../conformance/explicit-fixtures/cases.bin"
    ));
    assert_eq!(cursor.take(8)?, b"SIGEXP2\0");
    assert_eq!(cursor.read_uint(2)?, 3);
    let mut rejected = 0;
    for _ in 0..3 {
        let suite = cursor.read_uint(2)?;
        let context = Context::from_bytes(field(&mut cursor))?;
        assert_eq!(u64::from(u16::from(context.fields().suite_id)), suite);
        let message = field(&mut cursor);
        let audit = ExplicitAuditEvidence::from_bytes(field(&mut cursor))?;
        assert_eq!(cursor.read_uint(2)?, 14);
        for _ in 0..14 {
            let name = std::str::from_utf8(field(&mut cursor)).unwrap();
            assert!(
                matches!(
                    ExplicitAuditEvidence::from_bytes(field(&mut cursor)),
                    Err(Error::Decode(_))
                ),
                "{name}"
            );
            rejected += 1;
        }
        let mut wrong_message = message.to_vec();
        wrong_message.push(b'x');
        assert!(!verify_explicit_full(
            &BytesSource::new(wrong_message),
            &audit,
            &context,
            None
        )?);
        let cancel = CancellationToken::new();
        cancel.cancel();
        let failing = FailingSource(Cell::new(0));
        assert!(matches!(
            verify_explicit_full(&failing, &audit, &context, Some(&cancel)),
            Err(Error::Cancelled)
        ));
        assert_eq!(failing.0.get(), 0);
        assert!(matches!(
            verify_explicit_full(&failing, &audit, &context, None),
            Err(Error::Io(_))
        ));
        assert!(failing.0.get() > 0);
    }
    cursor.finish()?;
    assert_eq!(rejected, 42);
    Ok(())
}
