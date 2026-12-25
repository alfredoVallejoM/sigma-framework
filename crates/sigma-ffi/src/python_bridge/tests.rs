use super::*;
use sigma_core::{
    instrumentation::{capture_oracle_inputs, count_primitives},
    spec::ids::{DomainId, LayoutKind},
};
use std::{path::Path, ptr};

struct Owner(*mut Response);
impl Owner {
    fn value(&self) -> &Response {
        // The helper owns this allocation until Drop, with immutable access only.
        unsafe { &*self.0 }
    }
}
impl Drop for Owner {
    fn drop(&mut self) {
        unsafe { sigma_py_v1_free(self.0) }
    }
}

fn call(operation: u32, scalars: &[u64], blobs: &[&[u8]]) -> Owner {
    let descriptors: Vec<_> = blobs
        .iter()
        .map(|value| BytesArg {
            data: value.as_ptr(),
            length: value.len(),
        })
        .collect();
    let mut out = ptr::null_mut();
    // Both arrays and every blob are immutable, live and disjoint from out.
    assert_eq!(
        unsafe {
            sigma_py_v1_call(
                operation,
                scalars.as_ptr(),
                scalars.len(),
                descriptors.as_ptr(),
                descriptors.len(),
                &mut out,
            )
        },
        status::OK,
        "op {operation}"
    );
    assert!(!out.is_null());
    Owner(out)
}

fn blob_copy(owner: &Owner, index: usize) -> Vec<u8> {
    let mut needed = usize::MAX;
    // The test owns output arrays and the response for the complete query/copy.
    unsafe {
        assert_eq!(
            sigma_py_v1_copy(owner.0, index, ptr::null_mut(), 0, &mut needed),
            status::OK
        );
        let mut bytes = vec![0xa5; needed + 2];
        if needed != 0 {
            assert_eq!(
                sigma_py_v1_copy(owner.0, index, bytes.as_mut_ptr(), needed - 1, &mut needed),
                status::BUFFER
            );
            assert!(bytes.iter().all(|value| *value == 0xa5));
        }
        assert_eq!(
            sigma_py_v1_copy(owner.0, index, bytes.as_mut_ptr(), needed, &mut needed),
            status::OK
        );
        assert_eq!(&bytes[needed..], &[0xa5; 2]);
        bytes.truncate(needed);
        bytes
    }
}

#[test]
fn codecs_use_native_limits_and_keep_the_two_domain_helpers_separate() {
    for (left, right, expected) in [
        (b"".as_slice(), b"".as_slice(), 1),
        (b"ab\0c".as_slice(), b"ab\0c".as_slice(), 1),
        (b"ab\0c".as_slice(), b"ab\0d".as_slice(), 0),
        (b"abc".as_slice(), b"abcd".as_slice(), 0),
    ] {
        assert_eq!(call(17, &[], &[left, right]).value().scalars, [expected]);
    }
    let integer = call(1, &[513, 2], &[]);
    assert_eq!(blob_copy(&integer, 0), [2, 1]);
    assert_eq!(call(2, &[2], &[&[2, 1]]).value().scalars, [513]);
    let sequence = call(3, &[0, 1, 65535], &[]);
    assert_eq!(
        call(4, &[], &[&blob_copy(&sequence, 0)]).value().scalars,
        [0, 1, 65535]
    );
    let tlv = call(5, &[1, 7], &[b"", b"ab\0c"]);
    let decoded = call(6, &[1, 7], &[&blob_copy(&tlv, 0)]);
    assert_eq!(decoded.value().scalars, [1, 7]);
    assert_eq!(decoded.value().blobs, [b"".to_vec(), b"ab\0c".to_vec()]);
    let record = call(9, &[1, 7], &[b"PYTEST01", b"", b"ab\0c"]);
    let record_wire = blob_copy(&record, 0);
    let decoded = call(10, &[2, u64::MAX, 1, 7], &[&record_wire, b"PYTEST01"]);
    assert_eq!(decoded.value().scalars, [1, 7]);
    assert_eq!(decoded.value().blobs, [b"".to_vec(), b"ab\0c".to_vec()]);
    let prefix = call(11, &[1], &[&record_wire, b"PYTEST01", b""]);
    assert!(prefix.value().scalars.is_empty());
    assert!(prefix.value().blobs.is_empty());
    let bytes = call(12, &[], &[b"a", b"\0bc"]);
    assert_eq!(
        call(13, &[], &[&blob_copy(&bytes, 0)]).value().blobs,
        [b"a".to_vec(), b"\0bc".to_vec()]
    );
    let domain = u64::from(u16::from(DomainId::InitFrame));
    assert!(blob_copy(&call(8, &[domain], &[]), 0).starts_with(b"SIGMADST"));
    assert!(blob_copy(&call(14, &[domain], &[]), 0).starts_with(b"SIGMA3DS"));
    let transcript = blob_copy(&call(16, &[domain, 1, 2], &[b"ab", b"\0"]), 0);
    assert!(transcript.starts_with(b"SIGMA3TR"));
}

fn unhex(value: &str) -> Vec<u8> {
    value
        .as_bytes()
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| u8::from_str_radix(std::str::from_utf8(pair).unwrap(), 16).unwrap())
        .collect()
}

#[test]
fn primitive_calls_match_all_frozen_python_hash_rows() {
    let text = std::fs::read_to_string(
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../sigma-core/tests/fixtures/primitives-base.tsv"),
    )
    .unwrap();
    let mut cases = 0;
    for line in text.lines().filter(|line| line.starts_with("hash\t")) {
        let fields: Vec<_> = line.split('\t').collect();
        let payload = unhex(fields[3]);
        let expected = unhex(fields[4]);
        let response = call(
            15,
            &[fields[1].parse().unwrap(), fields[2].parse().unwrap()],
            &[&payload],
        );
        assert_eq!(blob_copy(&response, 0), expected);
        cases += 1;
    }
    assert!(cases >= 4);
}

struct Reader<'a>(&'a [u8]);
impl<'a> Reader<'a> {
    fn count(&mut self) -> usize {
        let (head, rest) = self.0.split_at(4);
        self.0 = rest;
        u32::from_be_bytes(head.try_into().unwrap()) as usize
    }
    fn blob(&mut self) -> &'a [u8] {
        let count = self.count();
        let (head, rest) = self.0.split_at(count);
        self.0 = rest;
        head
    }
    fn rows(&mut self) -> Vec<&'a [u8]> {
        (0..self.count()).map(|_| self.blob()).collect()
    }
}
fn field(mut tlv: &[u8], wanted: u16) -> &[u8] {
    while !tlv.is_empty() {
        let tag = u16::from_be_bytes(tlv[..2].try_into().unwrap());
        let count = u32::from_be_bytes(tlv[2..6].try_into().unwrap()) as usize;
        let (value, rest) = tlv[6..].split_at(count);
        if tag == wanted {
            return value;
        }
        tlv = rest;
    }
    panic!("frozen fixture omitted tag {wanted}")
}
fn roundtrip(kind: u64, wire: &[u8]) {
    let parsed = call(100, &[kind], &[wire]);
    assert_eq!(parsed.value().blobs[0], wire);
    let mut scalars = vec![kind];
    scalars.extend(&parsed.value().scalars);
    // Evidence's extra projected Digest fields are not constructor arguments.
    let fields = if kind == 17 {
        &parsed.value().blobs[1..3]
    } else {
        &parsed.value().blobs[1..]
    };
    let blobs: Vec<_> = fields.iter().map(Vec::as_slice).collect();
    let built = call(101, &scalars, &blobs);
    assert_eq!(built.value().blobs, parsed.value().blobs);
    assert_eq!(built.value().scalars, parsed.value().scalars);
}

#[test]
fn evidence_projects_digest_fields_without_changing_compatible_validation_counts() {
    use sigma_core::{
        Context, Suite, outputs::digest::digest_from_evaluation, rounds::evaluate::evaluate_bytes,
    };
    for suite in [Suite::Wide, Suite::Deep, Suite::DeepVector] {
        let context = Context::for_suite(suite, b"evidence observations", &[], &[]).unwrap();
        let evaluation = evaluate_bytes(&context, b"typed evidence", None, None, false).unwrap();
        let digest = digest_from_evaluation(&evaluation).unwrap();
        let wire = digest.to_bytes().unwrap();
        let binding = evaluation.prepared().binding().to_bytes().unwrap();
        let counts = count_primitives();
        let capture = capture_oracle_inputs(1 << 20);
        let explicit = call(101, &[17], &[&wire, &binding]);
        let count = |rows: Vec<sigma_core::instrumentation::PrimitiveCount>, domain| {
            rows.iter()
                .filter(|row| row.domain == domain)
                .map(|row| row.calls)
                .sum::<u64>()
        };
        assert_eq!(count(counts.counts(), DomainId::LengthSignature), 0);
        assert_eq!(
            count(counts.physical_counts(), DomainId::LengthSignature),
            1
        );
        assert_eq!(count(counts.counts(), DomainId::ParameterDerivation), 1);
        assert_eq!(capture.records().len(), 1);
        assert_eq!(explicit.value().blobs.len(), 6);
        assert_eq!(explicit.value().blobs[3], context.to_bytes().unwrap());
        assert_eq!(
            explicit.value().blobs[4],
            digest.header().to_bytes().unwrap()
        );
        assert_eq!(
            explicit.value().blobs[5],
            digest.window().to_bytes().unwrap()
        );
        drop(capture);
        drop(counts);
        let counts = count_primitives();
        let capture = capture_oracle_inputs(1 << 20);
        let parsed = call(100, &[17], &[&explicit.value().blobs[0]]);
        assert_eq!(parsed.value().blobs, explicit.value().blobs);
        assert_eq!(count(counts.counts(), DomainId::LengthSignature), 1);
        assert_eq!(count(counts.counts(), DomainId::ParameterDerivation), 1);
        assert_eq!(capture.records().len(), 2);
    }
}

#[test]
fn all_parseable_values_and_derivations_use_complete_original_kat_records() {
    let data = std::fs::read(
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../sigma-core/tests/fixtures/trajectory-cases.bin"),
    )
    .unwrap();
    assert_eq!(&data[..8], b"SIGMATJ1");
    let mut reader = Reader(&data[8..]);
    let cases = reader.count();
    let mut tested = 0;
    for _ in 0..cases {
        let case = reader.blob();
        let message = reader.blob();
        let context = reader.blob();
        let binding = reader.blob();
        let parameters = reader.blob();
        let init_plan = reader.blob();
        let states = reader.rows();
        let histories = reader.rows();
        let plans = reader.rows();
        let round_bindings = reader.rows();
        for _ in 0..reader.count() {
            reader.rows();
        }
        reader.rows();
        let header = reader.blob();
        let window = reader.blob();
        let digest = reader.blob();
        if !case.starts_with(b"kat/") {
            continue;
        }
        tested += 1;
        for (kind, wire) in [
            (1, context),
            (2, field(&binding[14..], 2)),
            (3, field(&binding[14..], 1)),
            (4, field(&binding[14..], 4)),
            (5, field(&binding[14..], 3)),
            (6, binding),
            (7, parameters),
            (8, header),
            (9, window),
            (10, histories[0]),
            (11, round_bindings[0]),
            (12, field(field(&init_plan[14..], 3), 1)),
            (13, init_plan),
            (14, field(field(&plans[0][14..], 3), 1)),
            (15, plans[0]),
            (16, digest),
        ] {
            roundtrip(kind, wire);
        }
        let explicit = call(101, &[17], &[digest, binding]);
        assert_eq!(explicit.value().blobs[1], digest);
        assert_eq!(explicit.value().blobs[2], binding);
        roundtrip(17, &explicit.value().blobs[0]); // constructor contract, not an independent new oracle
        let prepared = call(101, &[18], &[binding, &[7; 32]]);
        assert!(prepared.value().scalars.is_empty());
        assert_eq!(prepared.value().blobs, [binding.to_vec(), vec![7; 32]]);
        assert_eq!(
            call(200, &[], &[context, field(&binding[14..], 2)])
                .value()
                .blobs[0],
            field(&binding[14..], 3)
        );
        assert_eq!(
            call(201, &[], &[context, binding]).value().blobs[0],
            parameters
        );
        assert_eq!(
            call(202, &[], &[context, binding]).value().blobs[0],
            histories[0]
        );
        assert_eq!(
            call(203, &[0], &[context, binding, histories[0], states[0]])
                .value()
                .blobs[0],
            histories[1]
        );
        assert_eq!(
            call(
                204,
                &[
                    u64::from(u16::from(LayoutKind::Init)),
                    0,
                    message.len() as u64
                ],
                &[context, binding]
            )
            .value()
            .blobs[0],
            init_plan
        );
        assert_eq!(
            call(
                205,
                &[0, states[0].len() as u64],
                &[context, round_bindings[0]]
            )
            .value()
            .blobs[0],
            plans[0]
        );
        let placed = call(208, &[], &[message, binding, init_plan]);
        assert_eq!(
            call(206, &[], &[binding, init_plan]).value().scalars,
            [placed.value().blobs[0].len() as u64]
        );
        let placed = call(209, &[], &[states[0], round_bindings[0], plans[0]]);
        assert_eq!(
            call(207, &[], &[round_bindings[0], plans[0]])
                .value()
                .scalars,
            [placed.value().blobs[0].len() as u64]
        );
    }
    assert_eq!(tested, 3);
    assert!(reader.0.is_empty());
}

#[test]
fn generic_limits_survive_and_response_queries_do_no_primitive_work() {
    let parameters = call(101, &[7, 1_000_000, 64], &[]);
    let state = vec![3; 4096];
    let mut blobs = vec![parameters.value().blobs[0].as_slice()];
    blobs.extend(std::iter::repeat_n(state.as_slice(), 64));
    let window = call(101, &[9], &blobs);
    assert_eq!(window.value().blobs.len(), 66);
    let parsed = call(100, &[9], &[&window.value().blobs[0]]);
    assert_eq!(parsed.value().blobs, window.value().blobs);
    let descriptor = call(300, &[0x0324], &[]);
    assert_eq!(descriptor.value().scalars.len(), 17);
    assert_eq!(descriptor.value().scalars[12], 256);
    assert_eq!(
        call(301, &[0x0302], &[]).value().scalars,
        [0x0302, 0x0302, 0x030f, 0x0301]
    );
    let counter = count_primitives();
    let capture = capture_oracle_inputs(0);
    let mut operation = 0;
    let mut scalars = 0;
    let mut blobs = 0;
    let mut value = 0;
    assert_eq!(
        unsafe { sigma_py_v1_info(parameters.0, &mut operation, &mut scalars, &mut blobs) },
        status::OK
    );
    assert_eq!((operation, scalars, blobs), (101, 2, 1));
    assert_eq!(
        unsafe { sigma_py_v1_scalar(parameters.0, 0, &mut value) },
        status::OK
    );
    assert_eq!(value, 1_000_000);
    blob_copy(&parameters, 0);
    assert!(counter.counts().is_empty());
    assert!(capture.records().is_empty());
}

#[test]
fn malformed_transport_and_out_of_range_queries_never_publish_or_write_bytes() {
    assert_eq!(sigma_py_v1_abi(), 1 << 16);
    let mut out = ptr::dangling_mut();
    // Numeric checks reject these ranges before constructing any reference.
    assert_eq!(
        unsafe { sigma_py_v1_call(1, ptr::null(), 1, ptr::null(), 0, &mut out) },
        status::ARGUMENT
    );
    assert!(out.is_null());
    out = ptr::dangling_mut();
    assert_eq!(
        unsafe { sigma_py_v1_call(1, ptr::null(), usize::MAX, ptr::null(), 0, &mut out) },
        status::LIMIT
    );
    assert!(out.is_null());
    let bad_blob = BytesArg {
        data: ptr::null(),
        length: 1,
    };
    assert_eq!(
        unsafe { sigma_py_v1_call(2, [1].as_ptr(), 1, &bad_blob, 1, &mut out) },
        status::ARGUMENT
    );
    assert!(out.is_null());
    for (op, scalars) in [
        (u32::MAX, vec![]),
        (100, vec![18]),
        (101, vec![1]),
        (101, vec![9]),
        (10, vec![9, 1]),
    ] {
        assert_eq!(
            unsafe {
                sigma_py_v1_call(
                    op,
                    scalars.as_ptr(),
                    scalars.len(),
                    ptr::null(),
                    0,
                    &mut out,
                )
            },
            status::ARGUMENT
        );
        assert!(out.is_null());
    }
    let response = call(1, &[1, 1], &[]);
    let mut scalars = 9;
    let mut blobs = 9;
    assert_eq!(
        unsafe { sigma_py_v1_info(response.0, ptr::null_mut(), &mut scalars, &mut blobs) },
        status::ARGUMENT
    );
    assert_eq!((scalars, blobs), (0, 0));
    let mut value = 9;
    assert_eq!(
        unsafe { sigma_py_v1_scalar(response.0, 0, &mut value) },
        status::RANGE
    );
    assert_eq!(value, 0);
    let mut needed = 9;
    let mut destination = [0xa5; 3];
    assert_eq!(
        unsafe { sigma_py_v1_copy(response.0, 1, destination.as_mut_ptr(), 3, &mut needed) },
        status::RANGE
    );
    assert_eq!(needed, 0);
    assert_eq!(destination, [0xa5; 3]);
    unsafe { sigma_py_v1_free(ptr::null_mut()) };
}
