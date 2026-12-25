use sigma_core::spec::{codec::*, context::*, encoding::*, ids::*};
use sigma_core::suites::registry::*;
use sigma_core::{Context, ContextFields, Error, Suite};

const SUITES: [Suite; 3] = [Suite::Wide, Suite::Deep, Suite::DeepVector];

fn fixture(suite: Suite, length: usize) -> Vec<u8> {
    std::fs::read(format!(
        "{}/tests/fixtures/context-{:04x}-{length}.bin",
        env!("CARGO_MANIFEST_DIR"),
        u16::from(suite)
    ))
    .unwrap()
}

fn components(length: usize) -> [Vec<u8>; 3] {
    std::array::from_fn(|field| {
        (0..length)
            .map(|index| (index * 37 + field * 11) as u8)
            .collect()
    })
}

#[test]
fn context_matches_independent_reference_and_frozen_python() {
    for suite in SUITES {
        for length in [0, 1, 4095, 4096] {
            let values = components(length);
            let context = Context::for_suite(suite, &values[0], &values[1], &values[2]).unwrap();
            let expected = fixture(suite, length);
            assert_eq!(context.to_bytes().unwrap(), expected);
            assert_eq!(Context::from_bytes(&expected).unwrap(), context);
            let tags: Vec<u16> = (1..=23).collect();
            assert_eq!(
                decode_record(&expected, CONTEXT_MAGIC, &tags, None)
                    .unwrap()
                    .len(),
                23
            );
            assert_eq!(context.fields().branch_count, 4);
            assert_eq!(
                context.fields().state_size,
                if suite == Suite::DeepVector { 256 } else { 64 }
            );
        }
    }
}

#[test]
fn complete_python_parser_verdicts_and_canonical_bytes_match() {
    let data = include_bytes!("fixtures/context-parser-cases.bin");
    let mut cursor = Cursor::new(data);
    let count = cursor.read_uint(4).unwrap();
    assert_eq!(count, 1860);
    let mut accepted = 0;
    for case in 0..count {
        let length = cursor.read_uint(4).unwrap() as usize;
        let wire = cursor.take(length).unwrap();
        let expected = cursor.read_uint(1).unwrap() == 1;
        let result = Context::from_bytes(wire);
        assert_eq!(result.is_ok(), expected, "parser case {case}");
        if let Ok(context) = result {
            assert_eq!(
                context.to_bytes().unwrap(),
                wire,
                "canonical bytes case {case}"
            );
            accepted += 1;
        }
    }
    cursor.finish().unwrap();
    assert_eq!(accepted, 44);
}

#[test]
fn context_rejects_mixed_descriptors_and_bounds() {
    let changes: &[fn(&mut ContextFields)] = &[
        |f| f.suite_id = Suite::Deep,
        |f| f.round_profile = RoundProfileId::DeepVector,
        |f| f.output_profile = OutputProfileId::ExplicitBinding,
        |f| f.layout_profile = LayoutProfileId::Shake256Rejection,
        |f| f.trajectory_profile = TrajectoryProfileId::BindingDerived,
        |f| f.length_algorithm = AlgorithmId::Sha512,
        |f| f.state_algorithm = AlgorithmId::Blake2b512,
        |f| f.anchor_algorithms.swap(0, 1),
        |f| f.joint_algorithms.swap(0, 1),
        |f| f.branch_count = 0,
        |f| f.branch_count = 65,
        |f| f.branch_count = 3,
        |f| f.chunk_size = 0,
        |f| f.chunk_size = (1 << 30) + 1,
        |f| f.state_size = 0,
        |f| f.state_size = 4097,
        |f| f.t_min = 0,
        |f| f.t_min = 33,
        |f| f.t_max = 1_000_001,
        |f| f.k_min = 0,
        |f| f.k_min = 5,
        |f| f.k_max = 65,
        |f| f.anchor_algorithms.clear(),
        |f| f.joint_algorithms.push(AlgorithmId::Sha512),
        |f| f.salt = vec![0; 4097],
        |f| f.challenge = vec![0; 4097],
        |f| f.application_context = vec![0; 4097],
    ];
    let base = Context::for_suite(Suite::Wide, b"", b"", b"").unwrap();
    for (case, change) in changes.iter().enumerate() {
        let mut fields = base.fields().clone();
        change(&mut fields);
        assert!(
            Context::from_fields(fields).is_err(),
            "context mutation {case}"
        );
    }
    let too_large = vec![0; 4097];
    assert!(Context::for_suite(Suite::Wide, &too_large, b"", b"").is_err());
    assert!(Context::for_suite(Suite::Wide, b"", &too_large, b"").is_err());
    assert!(Context::for_suite(Suite::Wide, b"", b"", &too_large).is_err());
}

#[test]
fn identifiers_and_version_axes_are_explicit_and_separate() {
    assert_eq!(u16::from(Suite::Wide), 0x0321);
    assert_eq!(u16::from(Suite::Deep), 0x0323);
    assert_eq!(u16::from(Suite::DeepVector), 0x0324);
    assert_eq!(u16::from(EvidenceId::ExplicitAudit), 0x0302);
    for value in 0..=u16::MAX {
        assert_eq!(
            Suite::try_from(value).is_ok(),
            [0x0321, 0x0323, 0x0324].contains(&value)
        );
        assert_eq!(EvidenceId::try_from(value).is_ok(), value == 0x0302);
        assert_eq!(
            AlgorithmId::try_from(value).is_ok(),
            (1..=4).contains(&value)
        );
        assert_eq!(
            DomainId::try_from(value).is_ok(),
            (0x0301..=0x031d).contains(&value) || value == 0x031f
        );
    }
    assert!(Suite::try_from(u16::from(EvidenceId::ExplicitAudit)).is_err());
    assert_eq!(
        get_evidence_envelope(EvidenceId::ExplicitAudit).domain,
        DomainId::ExplicitEvidence
    );
    assert_eq!(sigma_core::version::PACKAGE_VERSION, "3.0.0-alpha.1");
    assert_eq!(
        sigma_core::version::PYTHON_REFERENCE_PACKAGE_VERSION,
        "3.0.0a1"
    );
    assert_eq!(sigma_core::version::CONTEXT_WIRE_VERSION, 3);
    assert_eq!(RECORD_VERSION, 3);
}

#[test]
fn generic_descriptor_ranges_do_not_become_active_suite_ranges() {
    for suite in SUITES {
        get_suite(suite).validate().unwrap();
    }
    let mut descriptor = WIDE;
    descriptor.t_min = 0;
    descriptor.t_max = 1_000_000;
    descriptor.k_min = 1;
    descriptor.k_max = 64;
    descriptor.state_size = 4096;
    descriptor.validate().unwrap();
    for mutate in [
        (|f: &mut SuiteDescriptor| f.chunk_size = 0) as fn(&mut SuiteDescriptor),
        |f| f.chunk_size = (1 << 30) + 1,
        |f| f.state_size = 0,
        |f| f.state_size = 4097,
        |f| f.t_min = 33,
        |f| f.t_max = 1_000_001,
        |f| f.k_min = 0,
        |f| f.k_max = 65,
        |f| f.anchor_algorithms = &[],
        |f| f.joint_algorithms = &[AlgorithmId::Sha512, AlgorithmId::Sha512],
    ] {
        let mut invalid = WIDE;
        mutate(&mut invalid);
        assert!(invalid.validate().is_err());
    }
}

#[test]
fn unsigned_integer_boundaries_and_big_endian_bytes() {
    for width in [1, 2, 4, 8] {
        let maximum = if width == 8 {
            u64::MAX
        } else {
            (1u64 << (width * 8)) - 1
        };
        for value in [0, 1, maximum] {
            let wire = encode_uint(value, width).unwrap();
            assert_eq!(wire.len(), width);
            assert_eq!(decode_uint(&wire, width).unwrap(), value);
        }
        assert!(decode_uint(&vec![0; width + 1], width).is_err());
        if width < 8 {
            assert!(encode_uint(maximum + 1, width).is_err());
        }
    }
    assert_eq!(
        encode_uint(0x0123456789abcdef, 8).unwrap(),
        b"\x01\x23\x45\x67\x89\xab\xcd\xef"
    );
    for width in [0, 3, 5, 16, usize::MAX] {
        assert!(encode_uint(0, width).is_err());
        assert!(decode_uint(b"", width).is_err());
    }
}

#[test]
fn tlv_order_allowed_set_and_exact_field_budget() {
    assert!(encode_tlv(&[(0, b"")]).is_err());
    assert!(encode_tlv(&[(2, b"a"), (1, b"b")]).is_err());
    assert!(encode_tlv(&[(1, b"a"), (1, b"b")]).is_err());
    assert!(decode_tlv(b"\x00\x01\x00\x00\x00\x01a", &[2]).is_err());
    let maximum = vec![0xa5; MAX_FIELD_LENGTH];
    let encoded = encode_tlv_field(u16::MAX, &maximum).unwrap();
    assert_eq!(
        decode_tlv(&encoded, &[u16::MAX]).unwrap()[&u16::MAX],
        maximum
    );
    assert!(encode_tlv_field(1, &vec![0; MAX_FIELD_LENGTH + 1]).is_err());
    for end in 1..6 {
        assert!(decode_tlv(&encoded[..end], &[u16::MAX]).is_err());
    }
    assert!(decode_tlv(b"\x00\x01\xff\xff\xff\xff", &[1]).is_err());
    let duplicate = b"\x00\x01\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00";
    assert!(decode_tlv(duplicate, &[1]).is_err());
}

#[test]
fn tag_zero_preserves_the_frozen_generic_decoder_asymmetry() {
    // Frozen Python accepts 0 only when a caller explicitly includes it in allowed_tags.
    let zero = b"\x00\x00\x00\x00\x00\x00";
    assert_eq!(decode_tlv(zero, &[0]).unwrap()[&0], b"");
    assert!(decode_tlv(zero, &[1]).is_err());
    assert!(encode_tlv_field(0, b"").is_err());
    let wire = fixture(Suite::Wide, 0);
    let mut invalid = wire.clone();
    invalid[14..16].copy_from_slice(&0u16.to_be_bytes());
    assert!(Context::from_bytes(&invalid).is_err());
}

#[test]
fn record_prefix_discriminators_and_full_parsing_are_separate() {
    let magic = b"SIGMATEST";
    assert!(encode_record(magic, &[]).is_err());
    assert!(matches!(
        decode_record(b"", b"bad", &[], None),
        Err(Error::Decode(_))
    ));
    assert!(matches!(
        decode_record(b"SIGMAREC\x00\x03\x00\x00\x00\x00", b"bad", &[], None),
        Err(Error::Decode(_))
    ));
    let magic = b"SIGMAREC";
    let encoded =
        encode_record(magic, &[(1, b"\x03\x21"), (2, b"\x03\x01"), (3, b"value")]).unwrap();
    validate_record_prefix(&encoded, magic, &[(1, b"\x03\x21"), (2, b"\x03\x01")]).unwrap();
    assert!(validate_record_prefix(&encoded, magic, &[(1, b"\x03\x23")]).is_err());
    assert!(validate_record_prefix(&encoded, b"bad", &[]).is_err());
    assert!(decode_record(&encoded, magic, &[1, 2], None).is_err());
    assert!(decode_record(&encoded, magic, &[1, 2, 3, 4], None).is_err());
    assert_eq!(
        decode_record(&encoded, magic, &[1, 2, 3], None).unwrap()[&3],
        b"value"
    );
    for end in 0..encoded.len() {
        assert!(decode_record(&encoded[..end], magic, &[1, 2, 3], None).is_err());
        assert!(validate_record_prefix(&encoded[..end], magic, &[(1, b"\x03\x21")]).is_err());
    }
    let mut extended = encoded.clone();
    extended.push(0);
    assert!(decode_record(&extended, magic, &[1, 2, 3], None).is_err());
    assert!(validate_record_prefix(&extended, magic, &[(1, b"\x03\x21")]).is_err());
    let optional = encode_record(magic, &[(1, b"x")]).unwrap();
    assert!(decode_record(&optional, magic, &[1, 2], Some(&[1])).is_ok());
    assert!(decode_record(&optional, magic, &[1, 1, 2], Some(&[1, 1])).is_ok());
    let extra = encode_record(magic, &[(1, b"x"), (2, b"y")]).unwrap();
    assert!(decode_record(&extra, magic, &[1, 2], Some(&[1])).is_err());
}

#[test]
fn record_limits_are_checked_before_constructing_oversized_bodies() {
    let magic = b"SIGMAREC";
    let at_limit = vec![0; MAX_RECORD_BODY_LENGTH - 6];
    let encoded = encode_record(magic, &[(1, &at_limit)]).unwrap();
    assert_eq!(encoded.len(), 14 + MAX_RECORD_BODY_LENGTH);
    assert!(decode_record(&encoded, magic, &[1], None).is_ok());
    validate_record_prefix(&encoded, magic, &[]).unwrap();
    assert!(encode_record(magic, &[(1, &vec![0; MAX_RECORD_BODY_LENGTH - 5])]).is_err());
    let mut declared_huge = b"SIGMAREC\x00\x03\xff\xff\xff\xff".to_vec();
    assert!(decode_record(&declared_huge, magic, &[1], None).is_err());
    assert!(validate_record_prefix(&declared_huge, magic, &[]).is_err());
    declared_huge[8..10].copy_from_slice(&2u16.to_be_bytes());
    assert!(decode_record(&declared_huge, magic, &[1], None).is_err());
}

#[test]
fn original_python_codec_errors_keep_their_compatibility_diagnostics() {
    let mut context = fixture(Suite::Wide, 0);
    context[20..22].copy_from_slice(&0xffffu16.to_be_bytes());
    assert!(matches!(
        Context::from_bytes(&context),
        Err(Error::Decode("unknown suite"))
    ));

    let magic = b"SIGMA3ZZ";
    assert!(matches!(
        validate_record_prefix(b"short", magic, &[]),
        Err(Error::Decode("invalid record magic or truncated header"))
    ));
    // decode_record has its original, distinct invalid-magic diagnostic.
    assert!(matches!(
        decode_record(b"short", magic, &[], None),
        Err(Error::Decode("invalid record magic"))
    ));
    let empty = encode_record(magic, &[]).unwrap();
    assert!(matches!(
        validate_record_prefix(&empty, magic, &[(1, b"x")]),
        Err(Error::Decode("truncated record discriminator"))
    ));
    let payload = vec![b'x'; 600_000];
    assert!(matches!(
        encode_record(magic, &[(1, &payload), (2, &payload)]),
        Err(Error::LimitExceeded("record body is too large"))
    ));
}

#[test]
fn u16_sequences_preserve_empty_maximum_and_exact_count() {
    assert_eq!(encode_u16_sequence(&[]).unwrap(), b"\x00\x00");
    assert!(decode_u16_sequence(b"\x00\x00").unwrap().is_empty());
    let values: Vec<_> = (0..u16::MAX).collect();
    let encoded = encode_u16_sequence(&values).unwrap();
    assert_eq!(decode_u16_sequence(&encoded).unwrap(), values);
    assert!(encode_u16_sequence(&vec![0; 65536]).is_err());
    for bad in [&b"\x00"[..], &b"\x00\x01"[..], &b"\x00\x00\x00"[..]] {
        assert!(decode_u16_sequence(bad).is_err());
    }
    assert_eq!(domain_tag(0), b"SIGMADST\x00\x00");
    assert_eq!(domain_tag(u16::MAX), b"SIGMADST\xff\xff");
}

#[test]
fn byte_sequences_keep_their_own_bounds_and_borrow_the_input() {
    assert_eq!(
        encode_bytes_sequence(&[b"\x00", b"\xff\x80"]).unwrap(),
        b"\x00\x02\x00\x00\x00\x01\x00\x00\x00\x00\x02\xff\x80"
    );
    let item = vec![0x99; MAX_SEQUENCE_ITEM_LENGTH];
    let values = vec![item.as_slice(); MAX_SEQUENCE_ITEMS];
    let wire = encode_bytes_sequence(&values).unwrap();
    let decoded = decode_bytes_sequence(&wire).unwrap();
    assert_eq!(decoded, values);
    let start = wire.as_ptr() as usize;
    let end = start + wire.len();
    assert!(
        decoded
            .iter()
            .all(|value| (start..end).contains(&(value.as_ptr() as usize)))
    );
    assert!(encode_bytes_sequence(&[]).is_err());
    assert!(encode_bytes_sequence(&[b""]).is_err());
    assert!(encode_bytes_sequence(&vec![&b"x"[..]; MAX_SEQUENCE_ITEMS + 1]).is_err());
    assert!(encode_bytes_sequence(&[&vec![0; MAX_SEQUENCE_ITEM_LENGTH + 1]]).is_err());
    for bad in [
        &b"\x00\x00"[..],
        &b"\x00\x41"[..],
        &b"\x00\x01\xff\xff\xff\xff"[..],
        &b"\x00\x01\x00\x00\x00\x00"[..],
    ] {
        assert!(decode_bytes_sequence(bad).is_err());
    }
    let mut extra = encode_bytes_sequence(&[b"x"]).unwrap();
    extra.push(0);
    assert!(decode_bytes_sequence(&extra).is_err());
}

#[test]
fn cursor_checks_overflow_and_does_not_consume_failed_takes() {
    let mut cursor = Cursor::new(b"abc");
    assert_eq!(cursor.take(1).unwrap(), b"a");
    assert!(cursor.take(usize::MAX).is_err());
    assert_eq!(cursor.position(), 1);
    assert_eq!(cursor.remaining(), 2);
    assert!(cursor.read_uint(3).is_err());
    assert_eq!(cursor.position(), 1);
    assert!(cursor.finish().is_err());
    let mut cursor = Cursor::new(b"abc");
    cursor.take(3).unwrap();
    cursor.finish().unwrap();
}

#[test]
fn error_categories_preserve_io_source() {
    use std::error::Error as _;
    let error = Error::from(std::io::Error::other("sentinel"));
    assert!(matches!(error, Error::Io(_)));
    assert!(error.source().is_some());
    assert!(Error::Cancelled.source().is_none());
    assert!(Error::Decode("truncated").to_string().contains("truncated"));
}
