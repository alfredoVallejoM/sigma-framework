//! Linux RSS check of two native_cost executables. Recreate the P1 messages
//! without keeping an extra copy in the parent and compare the entire wire.
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use sha3::{
    Shake256,
    digest::{ExtendableOutput, XofReader},
};
use std::{
    env,
    fs::{self, File},
    io::Write,
    path::Path,
    process::Command,
};

fn decode(data: &str) -> Vec<u8> {
    assert!(data.is_ascii() && data.len().is_multiple_of(2));
    (0..data.len())
        .step_by(2)
        .map(|pos| u8::from_str_radix(&data[pos..pos + 2], 16).unwrap())
        .collect()
}

fn run(exe: &Path, context: &Path, message: &Path, expected: &str) -> u64 {
    let output = Command::new(exe)
        .env_clear()
        .arg("hash_bytes")
        .arg(context)
        .arg(message)
        .args(["-", "serial", "1", "0"])
        .output()
        .expect("start native_cost");
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let row: Value = serde_json::from_slice(&output.stdout).expect("native cost JSON");
    assert_eq!(row["wire_hex"], expected, "different complete wire");
    assert_eq!(row["operation"], "hash_bytes");
    assert_eq!(row["lot"], 1);
    row["rss_bytes"]
        .as_u64()
        .filter(|n| *n > 0)
        .expect("Linux ru_maxrss")
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<_> = env::args_os().skip(1).collect();
    if args.len() != 2 {
        return Err(
            "expected two Linux native_cost executable paths in baseline, candidate order".into(),
        );
    }
    let before = fs::canonicalize(&args[0])?;
    let after = fs::canonicalize(&args[1])?;
    if before == after {
        return Err("provide two different client paths".into());
    }
    let cases: Vec<Value> =
        serde_json::from_str(include_str!("../../../benchmarks/native/memory_cases.json"))?;
    assert_eq!(cases.len(), 3);
    let temp = tempfile::tempdir()?;
    let context = temp.path().join("context.bin");
    let message = temp.path().join("message.bin");
    let mut page = vec![0u8; 1 << 20];
    for (index, case) in cases.iter().enumerate() {
        let name = case["case_id"].as_str().unwrap();
        let suite = ["0321", "0323", "0324"][index];
        assert_eq!(name, format!("p1/{suite}/67108864/00"));
        fs::write(&context, decode(case["context_hex"].as_str().unwrap()))?;
        let expected = case["wire_hex"].as_str().unwrap();
        assert_eq!(
            format!("{:x}", Sha256::digest(decode(expected))),
            case["reference_wire_sha256"]
        );
        let mut file = File::create(&message)?;
        let mut sum = Sha256::new();
        for counter in 0u64..64 {
            let mut generator = Shake256::default();
            sha3::digest::Update::update(&mut generator, b"sigma-rust-engineering-cost-v1/");
            sha3::digest::Update::update(&mut generator, name.as_bytes());
            sha3::digest::Update::update(&mut generator, &counter.to_be_bytes());
            XofReader::read(&mut generator.finalize_xof(), &mut page);
            sum.update(&page);
            file.write_all(&page)?;
        }
        file.flush()?;
        drop(file);
        assert_eq!(format!("{:x}", sum.finalize()), case["input_sha256"]);
        let old = run(&before, &context, &message, expected);
        let new = run(&after, &context, &message, expected);
        println!(
            "{}",
            json!({"case_id":name,"input_bytes":67108864,"original_rss_bytes":old,
            "native_rss_bytes":new,"wire_matches_reference":true,"reference_wire_sha256":case["reference_wire_sha256"]})
        );
    }
    Ok(())
}
