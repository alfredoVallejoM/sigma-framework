//! The CLI calls the public Rust API and never starts a Python interpreter.

use sigma_core::{
    Context, Suite, api,
    sources::{FileOptions, StableFileSource},
};
use std::{
    collections::BTreeMap,
    ffi::OsString,
    fs::{File, OpenOptions},
    io::{Read, Write},
    path::PathBuf,
    process::ExitCode,
};

const MAX_EVIDENCE: usize = 2 * ((1 << 20) + 14);
const USAGE: &str = "Usage: sigma {hash|inspect|verify} ...\n\n  hash FILE --suite {wide|deep|deep-vector} [--salt HEX] [--challenge HEX]\n       [--application-context HEX] [--output FILE]\n  inspect EVIDENCE\n  verify FILE EVIDENCE --suite {wide|deep|deep-vector} --salt HEX\n         --challenge HEX --application-context HEX";

fn hex(data: &[u8]) -> String {
    data.iter().map(|byte| format!("{byte:02x}")).collect()
}

fn unhex(data: &[u8]) -> Result<Vec<u8>, String> {
    fn digit(byte: u8) -> Option<u8> {
        match byte {
            b'0'..=b'9' => Some(byte - b'0'),
            b'a'..=b'f' => Some(byte - b'a' + 10),
            b'A'..=b'F' => Some(byte - b'A' + 10),
            _ => None,
        }
    }
    let mut result = Vec::new();
    let mut offset = 0;
    while offset < data.len() {
        if matches!(data[offset], b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c) {
            offset += 1;
            continue;
        }
        let high = digit(data[offset]).ok_or("expected hexadecimal bytes")?;
        let low = data
            .get(offset + 1)
            .copied()
            .and_then(digit)
            .ok_or("expected hexadecimal bytes")?;
        result.push((high << 4) | low);
        offset += 2;
    }
    Ok(result)
}

struct Arguments {
    command: String,
    paths: Vec<PathBuf>,
    options: BTreeMap<String, OsString>,
}

fn parse(arguments: impl Iterator<Item = OsString>) -> Result<Arguments, String> {
    let mut arguments = arguments.peekable();
    let command = arguments
        .next()
        .and_then(|value| value.into_string().ok())
        .ok_or("a command is required")?;
    if !["hash", "inspect", "verify"].contains(&command.as_str()) {
        return Err("unknown command".into());
    }
    let mut paths = Vec::new();
    let mut options = BTreeMap::new();
    let mut positional = false;
    while let Some(value) = arguments.next() {
        if !positional && value == "--" {
            positional = true;
            continue;
        }
        let text = value.to_str();
        if !positional && text.is_some_and(|text| text.starts_with('-')) {
            let text = text.unwrap();
            let (name, inline) = text
                .split_once('=')
                .map_or((text, None), |(key, value)| (key, Some(value)));
            let name = if name == "-o" { "--output" } else { name };
            let allowed = ["--suite", "--salt", "--challenge", "--application-context"]
                .contains(&name)
                && command != "inspect"
                || name == "--output" && command == "hash";
            if !allowed {
                return Err(format!("unrecognized argument: {text}"));
            }
            let value = match inline {
                Some(value) => OsString::from(value),
                None => arguments
                    .next()
                    .ok_or_else(|| format!("{name} requires a value"))?,
            };
            options.insert(name.to_owned(), value);
        } else {
            paths.push(PathBuf::from(value));
        }
    }
    let count = if command == "verify" { 2 } else { 1 };
    if paths.len() != count {
        return Err(format!("{command} requires {count} path argument(s)"));
    }
    if command != "inspect" {
        for key in ["--suite", "--salt", "--challenge", "--application-context"] {
            if (command == "verify" || key == "--suite") && !options.contains_key(key) {
                return Err(format!("{key} is required"));
            }
        }
    }
    Ok(Arguments {
        command,
        paths,
        options,
    })
}

fn context(args: &Arguments) -> Result<Context, String> {
    let suite = match args.options["--suite"].to_str() {
        Some("wide") => Suite::Wide,
        Some("deep") => Suite::Deep,
        Some("deep-vector") => Suite::DeepVector,
        _ => return Err("unknown suite".into()),
    };
    let bytes = |key| {
        args.options
            .get(key)
            .map(|value| {
                value
                    .to_str()
                    .ok_or("expected hexadecimal bytes".into())
                    .and_then(|text| unhex(text.as_bytes()))
            })
            .unwrap_or_else(|| Ok(Vec::new()))
    };
    Context::for_suite(
        suite,
        &bytes("--salt")?,
        &bytes("--challenge")?,
        &bytes("--application-context")?,
    )
    .map_err(|error| error.to_string())
}

fn read_digest(path: &PathBuf) -> Result<api::Digest, String> {
    let mut bytes = Vec::new();
    File::open(path)
        .map_err(|error| error.to_string())?
        .take((MAX_EVIDENCE + 1) as u64)
        .read_to_end(&mut bytes)
        .map_err(|error| error.to_string())?;
    if bytes.len() > MAX_EVIDENCE {
        return Err("evidence file is too large".into());
    }
    api::Digest::from_bytes(&bytes)
        .or_else(|_| {
            let decoded = unhex(&bytes)
                .map_err(|_| sigma_core::Error::Decode("invalid binary or hexadecimal evidence"))?;
            api::Digest::from_bytes(&decoded)
        })
        .map_err(|error| error.to_string())
}

fn execute(args: Arguments) -> Result<u8, String> {
    if args.command == "hash" {
        let digest = api::hash_file(
            &context(&args)?,
            &args.paths[0],
            FileOptions::default(),
            None,
            None,
        )
        .map_err(|error| error.to_string())?
        .to_bytes()
        .map_err(|error| error.to_string())?;
        if let Some(path) = args.options.get("--output") {
            OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(path)
                .and_then(|mut output| output.write_all(&digest))
                .map_err(|error| error.to_string())?;
        } else {
            println!("{}", hex(&digest));
        }
        return Ok(0);
    }
    let evidence_path = if args.command == "inspect" { 0 } else { 1 };
    let digest = read_digest(&args.paths[evidence_path])?;
    if args.command == "inspect" {
        let fields = digest.context().fields();
        let suite = match fields.suite_id {
            Suite::Wide => "Sigma-Wide",
            Suite::Deep => "Sigma-Deep",
            Suite::DeepVector => "Sigma-DeepVector",
        };
        println!(
            "{}",
            serde_json::json!({"application_context":hex(&fields.application_context),"challenge":hex(&fields.challenge),"message_binding_verified":false,"salt":hex(&fields.salt),"state_bits":usize::from(fields.state_size)*8,"state_count":digest.window().states().len(),"structure_valid":true,"suite":suite,"suite_id":format!("0x{:04x}",u16::from(fields.suite_id))})
        );
        return Ok(0);
    }
    let context = context(&args)?;
    let verified = if digest.context() != &context {
        false
    } else {
        let source = StableFileSource::new(&args.paths[0]).map_err(|error| error.to_string())?;
        api::verify(&source, &digest, &context).map_err(|error| error.to_string())?
    };
    println!("{}", serde_json::json!({"verified":verified}));
    Ok(if verified { 0 } else { 1 })
}

fn main() -> ExitCode {
    let arguments: Vec<_> = std::env::args_os().skip(1).collect();
    if arguments
        .iter()
        .take_while(|value| *value != "--")
        .any(|value| value == "--help" || value == "-h")
    {
        println!("{USAGE}");
        return ExitCode::SUCCESS;
    }
    match parse(arguments.into_iter()).and_then(execute) {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            eprintln!("{USAGE}\n\nsigma: error: {error}");
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn python_hex_whitespace_is_only_accepted_between_complete_bytes() {
        assert_eq!(unhex(b" 00\tAa\nff\x0b").unwrap(), [0, 170, 255]);
        for invalid in [b"0 0".as_slice(), b"0", b"ag", b"\x80"] {
            assert!(unhex(invalid).is_err());
        }
    }

    #[test]
    fn verify_requires_even_empty_context_components_and_output_is_hash_only() {
        let parse_args = |values: &[&str]| parse(values.iter().map(OsString::from));
        assert!(parse_args(&["verify", "input", "proof", "--suite", "wide"]).is_err());
        assert!(
            parse_args(&[
                "verify",
                "input",
                "proof",
                "--suite=wide",
                "--salt=",
                "--challenge=",
                "--application-context="
            ])
            .is_ok()
        );
        assert!(parse_args(&["inspect", "proof", "-o", "other"]).is_err());
        assert!(parse_args(&["hash", "--suite", "wide", "--", "-input"]).is_ok());
    }
}
