//! Replay the immutable reference corpus with the actual Rust library and worker.
//! The producer never receives the expected outputs.
#[path = "../../sigma-core/examples/conformance.rs"]
#[allow(dead_code)]
mod producer;

use flate2::read::GzDecoder;
use serde_json::{Value, json};
use sha2::{Digest as _, Sha256};
use sha3::{
    Shake256,
    digest::{ExtendableOutput, XofReader},
};
use sigma_core::{
    Context, Hasher, api,
    sources::{FileOptions, SourcePolicy},
};
use std::{
    collections::BTreeSet,
    fs::{self, File},
    io::{BufRead, Read, Seek, Write},
    path::{Path, PathBuf},
};

fn root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("../../conformance")
}
fn sum(bytes: &[u8]) -> String {
    producer::hex(&Sha256::digest(bytes))
}
fn read_pinned(name: &str, hash: &str) -> Vec<u8> {
    let bytes = fs::read(root().join(name)).unwrap();
    assert_eq!(sum(&bytes), hash, "{name}");
    bytes
}
fn cases() -> (Value, Vec<Value>) {
    let manifest: Value = serde_json::from_slice(&read_pinned(
        "fixtures/manifest.json",
        "48bb4385012542ed001bc05842bfa2025fac8679f7e49e5b09b1ffc357aaff52",
    ))
    .unwrap();
    let data = read_pinned(
        "fixtures/cases.jsonl",
        manifest["files"]["cases.jsonl"]["sha256"].as_str().unwrap(),
    );
    let rows: Vec<Value> = data
        .as_slice()
        .lines()
        .map(|line| serde_json::from_str(&line.unwrap()).unwrap())
        .collect();
    assert_eq!(rows.len(), 1108);
    assert_eq!(
        rows.iter()
            .map(|r| r["case_id"].as_str().unwrap())
            .collect::<BTreeSet<_>>()
            .len(),
        1108
    );
    (manifest, rows)
}
fn unpack(manifest: &Value, path: &str) -> Vec<u8> {
    let entry = &manifest["files"][path];
    let bytes = read_pinned(
        &format!("fixtures/{path}"),
        entry["sha256"].as_str().unwrap(),
    );
    let mut output = Vec::new();
    GzDecoder::new(bytes.as_slice())
        .read_to_end(&mut output)
        .unwrap();
    output
}

#[test]
fn canonical_decisions_for_12288_records() {
    let data = read_pinned(
        "codec-fixtures/cases.jsonl",
        "e5ee380c97cf857b8cefe15d1fa1e85274298b477762d1b2adef7ff0b794e623",
    );
    let mut seen = BTreeSet::new();
    let mut accepted = 0;
    for line in data.as_slice().lines() {
        let row: Value = serde_json::from_str(&line.unwrap()).unwrap();
        let id = row["case_id"].as_str().unwrap();
        assert!(seen.insert(id.to_owned()));
        let bytes = producer::unhex(row["input_hex"].as_str().unwrap()).unwrap();
        assert_eq!(sum(&bytes), row["input_sha256"].as_str().unwrap());
        let request = json!({"parser":row["parser"],"input_hex":row["input_hex"]});
        let actual = producer::codec_request(&request).unwrap();
        assert_eq!(actual, row["expected"], "{id}");
        accepted += usize::from(actual["accepted"].as_bool().unwrap());
    }
    assert_eq!((seen.len(), accepted), (12288, 820));
}

#[test]
#[cfg_attr(
    debug_assertions,
    ignore = "full route corpus runs in the release suite"
)]
fn exact_reference_for_384_vectors_and_814_baseline_routes() {
    let (manifest, rows) = cases();
    let dir = tempfile::tempdir().unwrap();
    let file = dir.path().join("message");
    let mut counts = [0usize; 3];
    for r in rows {
        let id = r["case_id"].as_str().unwrap();
        match r["case_class"].as_str().unwrap() {
            "original-kat" => counts[0] += 1,
            "engineering-window-coverage" => counts[1] += 1,
            "engineering-independent-reference" => counts[2] += 1,
            "engineering-large-operational" => continue,
            unknown => panic!("unrecognized case class {unknown}"),
        }
        let m = &r["input"]["message"];
        let message = match m["hex"].as_str() {
            Some(data) => producer::unhex(data).unwrap(),
            None => unpack(&manifest, m["file"].as_str().unwrap()),
        };
        assert_eq!(sum(&message), m["sha256"].as_str().unwrap(), "{id}");
        assert_eq!(message.len() as u64, m["size"].as_u64().unwrap(), "{id}");
        fs::write(&file, &message).unwrap();
        let request = json!({"mode":"route","case_id":id,"route":r["route"],
            "context_hex":r["input"]["context_hex"], "message_file":file,
            "message_size":message.len(),"worker_file":env!("CARGO_BIN_EXE_sigma-worker")});
        let actual = producer::route_request(&request).unwrap_or_else(|e| panic!("{id}: {e}"));
        let expected: Value =
            serde_json::from_slice(&unpack(&manifest, r["expected_file"].as_str().unwrap()))
                .unwrap();
        assert!(actual == expected, "output mismatch at {id}");
    }
    assert_eq!(counts, [3, 279, 814]);
}

#[test]
#[cfg_attr(debug_assertions, ignore = "large I/O runs in the release suite")]
fn twelve_large_routes_match_the_original_bytes() {
    let (manifest, rows) = cases();
    let dir = tempfile::tempdir().unwrap();
    let path = dir.path().join("input");
    let mut written = 0;
    let mut fingerprint = Sha256::new();
    let mut page = vec![0u8; 1 << 20];
    let mut completed = 0;
    for size in [64usize, 256] {
        let mut file = File::options()
            .create(true)
            .append(true)
            .open(&path)
            .unwrap();
        for index in written..size {
            let mut generator = Shake256::default();
            sha3::digest::Update::update(&mut generator, b"sigma-port-io/");
            sha3::digest::Update::update(&mut generator, &[index as u8]);
            XofReader::read(&mut generator.finalize_xof(), &mut page);
            fingerprint.update(&page);
            file.write_all(&page).unwrap();
        }
        drop(file);
        written = size;
        let length = (size << 20) as u64;
        for row in rows.iter().filter(|r| {
            r["case_class"] == "engineering-large-operational"
                && r["input"]["message"]["size"] == length
        }) {
            let id = row["case_id"].as_str().unwrap();
            assert_eq!(
                producer::hex(&fingerprint.clone().finalize()),
                row["input"]["message"]["sha256"].as_str().unwrap()
            );
            let context = Context::from_bytes(
                &producer::unhex(row["input"]["context_hex"].as_str().unwrap()).unwrap(),
            )
            .unwrap();
            let digest = match row["route"].as_str().unwrap() {
                "bytes" => api::hash_bytes(&context, &fs::read(&path).unwrap(), None, None),
                "file-snapshot" => {
                    api::hash_file(&context, &path, FileOptions::default(), None, None)
                }
                "incremental-4096" => {
                    let mut hasher =
                        Hasher::new(context.clone(), None, SourcePolicy::default()).unwrap();
                    let mut source = File::open(&path).unwrap();
                    let mut chunk = [0; 4096];
                    for _ in 0..length / 4096 {
                        source.read_exact(&mut chunk).unwrap();
                        hasher.update(&chunk).unwrap();
                    }
                    assert_eq!(hasher.offset().unwrap(), length);
                    assert!(hasher.rolled_to_disk().unwrap());
                    hasher.finalize(None)
                }
                "reader-spool" => {
                    let mut reader = File::open(&path).unwrap();
                    let policy = SourcePolicy {
                        max_spool_bytes: length,
                        ..SourcePolicy::default()
                    };
                    let result = api::hash_reader(&context, &mut reader, policy, None, None);
                    assert_eq!(reader.stream_position().unwrap(), length);
                    result
                }
                other => panic!("unknown operation {other}"),
            }
            .unwrap_or_else(|e| panic!("{id}: {e}"));
            let expected: Value =
                serde_json::from_slice(&unpack(&manifest, row["expected_file"].as_str().unwrap()))
                    .unwrap();
            let blob = |v: Vec<u8>| json!({"hex":producer::hex(&v)});
            let actual = json!({"context":blob(context.to_bytes().unwrap()),
                "digest":blob(digest.to_bytes().unwrap()), "header":blob(digest.header().to_bytes().unwrap()),
                "parameters":blob(digest.header().parameters().to_bytes().unwrap()),
                "window":blob(digest.window().to_bytes().unwrap())});
            assert_eq!(actual, expected, "{id}");
            completed += 1;
        }
    }
    assert_eq!(completed, 12);
}

#[test]
#[cfg_attr(debug_assertions, ignore = "full CLI replay runs in the release suite")]
fn cli_roundtrips_all_384_distinct_reference_cases() {
    use std::process::Command;
    let (manifest, rows) = cases();
    let dir = tempfile::tempdir().unwrap();
    let mut completed = 0;
    for row in rows
        .iter()
        .filter(|r| r["route"] == "bytes" && r["case_class"] != "engineering-large-operational")
    {
        let id = row["case_id"].as_str().unwrap();
        let input = &row["input"];
        let m = &input["message"];
        let message = match m["hex"].as_str() {
            Some(data) => producer::unhex(data).unwrap(),
            None => unpack(&manifest, m["file"].as_str().unwrap()),
        };
        assert_eq!(sum(&message), m["sha256"].as_str().unwrap(), "{id}");
        fs::write(dir.path().join("message"), &message).unwrap();
        let expected: Value =
            serde_json::from_slice(&unpack(&manifest, row["expected_file"].as_str().unwrap()))
                .unwrap();
        let suite = match input["suite_id"].as_u64().unwrap() {
            0x321 => "wide",
            0x323 => "deep",
            0x324 => "deep-vector",
            _ => panic!("{id}"),
        };
        let flags = [
            "--suite",
            suite,
            "--salt",
            input["salt_hex"].as_str().unwrap(),
            "--challenge",
            input["challenge_hex"].as_str().unwrap(),
            "--application-context",
            input["application_context_hex"].as_str().unwrap(),
        ];
        let run = |args: &[&str], opts: &[&str], exit: i32| {
            let out = Command::new(env!("CARGO_BIN_EXE_sigmahash"))
                .current_dir(dir.path())
                .env_clear()
                .args(args)
                .args(opts)
                .output()
                .unwrap();
            assert_eq!(
                out.status.code(),
                Some(exit),
                "{id} {args:?} {}",
                String::from_utf8_lossy(&out.stderr)
            );
            out.stdout
        };
        let stdout = run(&["hash", "message"], &flags, 0);
        let wire = expected["digest"]["hex"].as_str().unwrap();
        assert_eq!(
            std::str::from_utf8(&stdout).unwrap().trim_end(),
            wire,
            "{id}"
        );
        fs::write(dir.path().join("digest"), producer::unhex(wire).unwrap()).unwrap();
        let info: Value = serde_json::from_slice(&run(&["inspect", "digest"], &[], 0)).unwrap();
        assert_eq!(info["structure_valid"], true, "{id}");
        assert_eq!(info["message_binding_verified"], false, "{id}");
        assert_eq!(
            info["suite_id"],
            format!("0x{:04x}", input["suite_id"].as_u64().unwrap())
        );
        for field in ["salt", "challenge", "application_context"] {
            assert_eq!(info[field], input[format!("{field}_hex")], "{id}");
        }
        let check = |exit| {
            serde_json::from_slice::<Value>(&run(&["verify", "message", "digest"], &flags, exit))
                .unwrap()
        };
        assert_eq!(check(0), json!({"verified":true}), "{id}");
        if row["case_class"] == "original-kat" {
            let path = dir.path().join("output");
            run(&["hash", "message", "--output", "output"], &flags, 0);
            assert_eq!(producer::hex(&fs::read(&path).unwrap()), wire);
            fs::remove_file(path).unwrap();
            let mut changed = message;
            changed.push(0);
            fs::write(dir.path().join("message"), changed).unwrap();
            assert_eq!(check(1), json!({"verified":false}), "{id}");
        }
        completed += 1;
    }
    assert_eq!(completed, 384);
}

#[test]
fn command_names_preserve_binary_hex_and_error_contracts() {
    let dir = tempfile::tempdir().unwrap();
    let message = b"original\x00";
    fs::write(dir.path().join("input"), message).unwrap();
    fs::write(dir.path().join("bad"), b"not evidence").unwrap();
    let mut previous = None;
    for program in [env!("CARGO_BIN_EXE_sigmahash"), env!("CARGO_BIN_EXE_sigma")] {
        let run = |args: &[&str], code: i32| {
            let out = std::process::Command::new(program)
                .current_dir(dir.path())
                .env_clear()
                .args(args)
                .output()
                .unwrap();
            assert_eq!(
                out.status.code(),
                Some(code),
                "{program} {args:?} {}",
                String::from_utf8_lossy(&out.stderr)
            );
            out.stdout
        };
        let help = String::from_utf8(run(&["--help"], 0)).unwrap();
        assert!(
            help.contains(if program == env!("CARGO_BIN_EXE_sigmahash") {
                "Usage: sigmahash {hash|inspect|verify}"
            } else {
                "Usage: sigma {hash|inspect|verify}"
            })
        );
        run(
            &["hash", "input", "--suite", "wide", "--output", "input"],
            2,
        );
        assert_eq!(fs::read(dir.path().join("input")).unwrap(), message);
        run(&["inspect", "bad"], 2);
        run(&["verify", "input", "bad", "--suite", "wide"], 2);
        let wire = run(&["hash", "input", "--suite", "wide"], 0);
        if let Some(other) = previous.take() {
            assert_eq!(wire, other);
        }
        fs::write(dir.path().join("hex"), &wire).unwrap();
        previous = Some(wire);
        let result = run(
            &[
                "verify",
                "missing",
                "hex",
                "--suite",
                "wide",
                "--salt",
                "00",
                "--challenge",
                "",
                "--application-context",
                "",
            ],
            1,
        );
        assert_eq!(
            serde_json::from_slice::<Value>(&result).unwrap(),
            json!({"verified":false})
        );
        run(
            &[
                "verify",
                "input",
                "hex",
                "--suite",
                "wide",
                "--salt",
                "",
                "--challenge",
                "",
                "--application-context",
                "",
            ],
            0,
        );
    }
}
