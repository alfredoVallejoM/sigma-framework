use sigma_core::{
    Result,
    crypto::{domain_tag, primitives::RawHashAdapter},
    instrumentation::{capture_oracle_inputs, count_primitives},
    spec::ids::{AlgorithmId, DomainId},
};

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
fn raw_provider_snapshots_match_132_original_provider_vectors_without_sigma_observations()
-> Result<()> {
    let counts = count_primitives();
    let capture = capture_oracle_inputs(1);
    let mut cases = 0;
    for line in include_str!("fixtures/primitives-base.tsv").lines() {
        let fields: Vec<_> = line.split('\t').collect();
        if fields[0] != "hash" {
            continue;
        }
        let algorithm = AlgorithmId::try_from(fields[1].parse::<u16>().unwrap())?;
        let domain = DomainId::try_from(fields[2].parse::<u16>().unwrap())?;
        let message = unhex(fields[3]);
        let expected = unhex(fields[4]);
        // The frozen vectors contain the provider result for exactly these
        // bytes. The domain prefix is supplied as ordinary raw input here.
        let mut provider = RawHashAdapter::new(algorithm);
        provider.update(&domain_tag(domain));
        let split = message.len() / 2;
        provider.update(&message[..split]);
        let mut copied = provider.clone();
        provider.update(&message[split..]);
        for byte in &message[split..] {
            copied.update(std::slice::from_ref(byte));
        }
        provider.update(b"");
        assert_eq!(provider.digest(64)?, expected, "{line}");
        assert_eq!(provider.digest(64)?, expected, "snapshot consumed state");
        assert_eq!(copied.digest(64)?, expected, "copied provider diverged");
        if algorithm == AlgorithmId::Shake256_512 {
            assert!(provider.digest(0)?.is_empty());
            assert_eq!(provider.digest(17)?, expected[..17]);
            assert_eq!(provider.digest(193)?[..64], expected);
        } else {
            assert!(provider.digest(63).is_err());
        }
        copied.update(b"independent");
        assert_eq!(
            provider.digest(64)?,
            expected,
            "update of copy altered source"
        );
        cases += 1;
    }
    assert_eq!(cases, 132);
    assert!(counts.counts().is_empty());
    assert!(counts.physical_counts().is_empty());
    assert!(capture.records().is_empty());
    Ok(())
}
