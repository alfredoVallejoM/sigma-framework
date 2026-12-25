//! The CLI calls the public Rust API and never starts a Python interpreter.

use sigma_core::{
    Context, Suite, api,
    sources::{FileOptions, StableFileSource},
};
use std::{
    collections::BTreeMap,
    ffi::{OsStr, OsString},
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

/// Validated command line. Fields remain private to preserve parser invariants.
#[derive(Debug)]
pub struct Arguments {
    command: String,
    paths: Vec<PathBuf>,
    options: BTreeMap<String, OsString>,
}

fn option_suffix(value: &OsStr, ascii_prefix: usize) -> Result<OsString, String> {
    #[cfg(unix)]
    {
        use std::os::unix::ffi::{OsStrExt, OsStringExt};
        Ok(OsString::from_vec(
            value.as_bytes()[ascii_prefix..].to_vec(),
        ))
    }
    #[cfg(windows)]
    {
        use std::os::windows::ffi::{OsStrExt, OsStringExt};
        let units: Vec<_> = value.encode_wide().skip(ascii_prefix).collect();
        Ok(OsString::from_wide(&units))
    }
    #[cfg(not(any(unix, windows)))]
    {
        value
            .to_str()
            .map(|text| OsString::from(&text[ascii_prefix..]))
            .ok_or("unsupported native argument encoding".into())
    }
}

fn negative_number(value: &[u8]) -> bool {
    let Some(value) = value.strip_prefix(b"-") else {
        return false;
    };
    if let Some(dot) = value.iter().position(|byte| *byte == b'.') {
        value[..dot].iter().all(u8::is_ascii_digit)
            && !value[dot + 1..].is_empty()
            && value[dot + 1..].iter().all(u8::is_ascii_digit)
    } else {
        !value.is_empty() && value.iter().all(u8::is_ascii_digit)
    }
}

fn looks_like_option(value: &OsStr) -> bool {
    let bytes = value.as_encoded_bytes();
    bytes.starts_with(b"-") && bytes != b"-" && !negative_number(bytes)
}

/// Parse command arguments without a program name and without opening the input.
pub fn parse(arguments: impl Iterator<Item = OsString>) -> Result<Arguments, String> {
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
        if !positional && looks_like_option(&value) {
            let bytes = value.as_encoded_bytes();
            let attached_output = bytes.starts_with(b"-o") && !bytes.starts_with(b"--");
            let end = if attached_output {
                2
            } else {
                bytes
                    .iter()
                    .position(|byte| *byte == b'=')
                    .unwrap_or(bytes.len())
            };
            let provided = std::str::from_utf8(&bytes[..end]).map_err(|_| "invalid option name")?;
            let inline = if end < bytes.len() {
                let offset = end + usize::from(bytes[end] == b'=');
                Some(option_suffix(&value, offset)?)
            } else {
                None
            };
            let provided = if provided == "-o" {
                "--output"
            } else {
                provided
            };
            let matches: Vec<_> = [
                "--suite",
                "--salt",
                "--challenge",
                "--application-context",
                "--output",
            ]
            .into_iter()
            .filter(|name| command != "inspect" && (*name != "--output" || command == "hash"))
            .filter(|name| {
                *name == provided || provided.starts_with("--") && name.starts_with(provided)
            })
            .collect();
            let [name] = matches.as_slice() else {
                return Err(format!("unknown or ambiguous option: {provided}"));
            };
            let value = match inline {
                Some(value) => value,
                None => {
                    let value = arguments
                        .next()
                        .ok_or_else(|| format!("{name} requires a value"))?;
                    if looks_like_option(&value) {
                        return Err(format!("{name} requires a value"));
                    }
                    value
                }
            };
            if *name == "--suite" {
                if !matches!(value.to_str(), Some("wide" | "deep" | "deep-vector")) {
                    return Err("unknown suite".into());
                }
            } else if *name != "--output" {
                unhex(
                    value
                        .to_str()
                        .ok_or("expected hexadecimal bytes")?
                        .as_bytes(),
                )?;
            }
            options.insert((*name).to_owned(), value);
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

/// Execute a parsed command. A mismatch returns status 1 and a runtime error returns Err.
pub fn execute(args: Arguments) -> Result<u8, String> {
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

/// Run either installed executable with its argument list (excluding `argv[0]`).
pub fn run(program: &str, arguments: impl IntoIterator<Item = OsString>) -> ExitCode {
    let arguments: Vec<_> = arguments.into_iter().collect();
    let help = arguments
        .first()
        .is_some_and(|value| value == "--help" || value == "-h");
    let subcommand_help = arguments
        .first()
        .is_some_and(|value| value == "hash" || value == "inspect" || value == "verify")
        && arguments
            .iter()
            .take_while(|value| *value != "--")
            .any(|value| value == "--help" || value == "-h");
    if help || subcommand_help {
        println!("{}", USAGE.replace("sigma ", &format!("{program} ")));
        return ExitCode::SUCCESS;
    }
    match parse(arguments.into_iter()).and_then(execute) {
        Ok(code) => ExitCode::from(code),
        Err(error) => {
            eprintln!(
                "{}\n\n{program}: error: {error}",
                USAGE.replace("sigma ", &format!("{program} "))
            );
            ExitCode::from(2)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_option_occurrence_is_validated_and_flags_are_never_consumed_as_paths() {
        for values in [
            vec!["hash", "file", "--suite", "invalid", "--suite", "wide"],
            vec![
                "hash", "file", "--suite", "wide", "--salt", "invalid", "--salt", "",
            ],
            vec![
                "hash",
                "file",
                "--suite",
                "wide",
                "--output",
                "--not-an-option",
            ],
        ] {
            assert!(parse(values.into_iter().map(OsString::from)).is_err());
        }
        for value in ["-", "-1", "-.1", "-12.5"] {
            let args = parse(
                ["hash", "file", "--suite", "wide", "--output", value]
                    .into_iter()
                    .map(OsString::from),
            )
            .unwrap();
            assert_eq!(args.options["--output"], value);
        }
        let args = parse(
            ["hash", "file", "--sui=wide", "-ooutput"]
                .into_iter()
                .map(OsString::from),
        )
        .unwrap();
        assert_eq!(args.options["--output"], "output");
    }

    #[cfg(unix)]
    #[test]
    fn attached_output_paths_keep_native_non_utf8_bytes() {
        use std::os::unix::ffi::{OsStrExt, OsStringExt};
        for prefix in [b"--output=".as_slice(), b"-o", b"-o="] {
            let option = [prefix, b"path-\xff"].concat();
            let args = parse(
                [
                    OsString::from("hash"),
                    OsString::from("file"),
                    OsString::from("--suite=wide"),
                    OsString::from_vec(option),
                ]
                .into_iter(),
            )
            .unwrap();
            assert_eq!(args.options["--output"].as_bytes(), b"path-\xff");
        }
    }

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
