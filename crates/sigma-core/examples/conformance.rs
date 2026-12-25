//! Functional test producer. Receives inputs only; expectations stay in the runner.

use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use sigma_core::{
    Context, Error, Result, api,
    backends::{ProcessDeepBranchBackend, ThreadDeepBranchBackend},
    binding::{
        TrajectoryWindow,
        history::{HistoryCommitment, RoundBinding},
        types::PersistentBinding,
    },
    layout::HistoryLayoutPlan,
    outputs::digest::{Digest as SigmaDigest, digest_from_evaluation},
    rounds::{
        evaluate::evaluate,
        framing::{
            DeepBranchFrame, DeepFoldFrame, InitFrame, RoundFrame, StateFrame, VectorRoundFrame,
        },
    },
    sources::{BytesSource, CanonicalSource, FileOptions, Hasher, SourceChunks, SourcePolicy},
    spec::{ids::RoundProfileId, transcript::TranscriptSink},
};
use std::{
    cell::Cell,
    env,
    fs::{File, OpenOptions},
    io::{self, BufRead, BufReader, BufWriter, Read, Write},
    path::PathBuf,
};

const MAX_REQUEST: u64 = 16 * 1024 * 1024;

pub(crate) fn hex(data: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut result = String::with_capacity(data.len() * 2);
    for &byte in data {
        result.push(DIGITS[usize::from(byte >> 4)] as char);
        result.push(DIGITS[usize::from(byte & 15)] as char);
    }
    result
}
pub(crate) fn unhex(data: &str) -> Result<Vec<u8>> {
    if !data.len().is_multiple_of(2) {
        return Err(Error::InvalidInput("odd hexadecimal input"));
    }
    data.as_bytes()
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| {
            let text = std::str::from_utf8(pair)
                .map_err(|_| Error::InvalidInput("non-ASCII hexadecimal input"))?;
            u8::from_str_radix(text, 16)
                .map_err(|_| Error::InvalidInput("invalid hexadecimal input"))
        })
        .collect()
}
fn text<'a>(request: &'a Value, key: &str) -> Result<&'a str> {
    request[key]
        .as_str()
        .ok_or(Error::InvalidInput("missing request string"))
}
fn blob(data: &[u8]) -> Value {
    json!({"hex":hex(data)})
}
fn blobs(data: &[Vec<u8>]) -> Vec<Value> {
    data.iter().map(|value| blob(value)).collect()
}

struct FileSource {
    path: PathBuf,
    length: u64,
    replays: Cell<u64>,
    read_bytes: Cell<u64>,
    max_chunk: Cell<usize>,
}
impl CanonicalSource for FileSource {
    fn byte_length(&self) -> Result<u64> {
        if self.path.metadata()?.len() != self.length {
            return Err(Error::SourceChanged("test input length changed"));
        }
        Ok(self.length)
    }
    fn iter_chunks(&self, chunk_size: usize) -> Result<SourceChunks<'_>> {
        sigma_core::sources::validate_chunk_size(chunk_size)?;
        let mut file = File::open(&self.path)?;
        if file.metadata()?.len() != self.length {
            return Err(Error::SourceChanged("test input length changed"));
        }
        self.replays.set(self.replays.get() + 1);
        let mut done = false;
        Ok(Box::new(std::iter::from_fn(move || {
            if done {
                return None;
            }
            let mut chunk = vec![0; chunk_size];
            match file.read(&mut chunk) {
                Ok(0) => {
                    done = true;
                    None
                }
                Ok(length) => {
                    chunk.truncate(length);
                    self.read_bytes.set(self.read_bytes.get() + length as u64);
                    self.max_chunk.set(self.max_chunk.get().max(length));
                    Some(Ok(std::borrow::Cow::Owned(chunk)))
                }
                Err(error) => {
                    done = true;
                    Some(Err(error.into()))
                }
            }
        })))
    }
}

struct ArtifactSink {
    writer: BufWriter<File>,
    hash: Sha256,
    length: u64,
}
impl TranscriptSink for ArtifactSink {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        self.writer.write_all(data)?;
        self.hash.update(data);
        self.length = self
            .length
            .checked_add(data.len() as u64)
            .ok_or(Error::LimitExceeded("artifact length"))?;
        Ok(())
    }
}

fn evaluate_request(request: &Value) -> Result<Value> {
    let context = Context::from_bytes(&unhex(text(request, "context_hex")?)?)?;
    let length = request["message_size"]
        .as_u64()
        .ok_or(Error::InvalidInput("missing input length"))?;
    let source = FileSource {
        path: PathBuf::from(text(request, "message_file")?),
        length,
        replays: Cell::new(0),
        read_bytes: Cell::new(0),
        max_chunk: Cell::new(0),
    };
    let bytes = if text(request, "mode")? == "route" {
        if length > (1 << 20) + 1 {
            return Err(Error::LimitExceeded("operational baseline input"));
        }
        let message = std::fs::read(&source.path)?;
        if message.len() as u64 != length {
            return Err(Error::SourceChanged("operational input length changed"));
        }
        Some(BytesSource::new(message))
    } else {
        None
    };
    let selected: &dyn CanonicalSource = bytes
        .as_ref()
        .map_or(&source as &dyn CanonicalSource, |source| source);
    let evaluation = if bytes.is_some() {
        api::evaluate(&context, selected, None, None)?
    } else {
        evaluate(&context, selected, None, None, true)?
    };
    let trace = evaluation
        .trace()
        .ok_or(Error::InvalidState("conformance requires trace"))?;
    let prepared = evaluation.prepared();
    let binding = prepared.binding();
    let initial = InitFrame::new(&context, prepared, trace.init_layout(), selected)?;
    let init_frame = if text(request, "mode")? == "large" {
        let file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(text(request, "artifact_file")?)?;
        let mut sink = ArtifactSink {
            writer: BufWriter::new(file),
            hash: Sha256::new(),
            length: 0,
        };
        initial.write_to(&mut sink)?;
        sink.writer.flush()?;
        if sink.length != initial.encoded_length()? {
            return Err(Error::InvalidState("INIT artifact length mismatch"));
        }
        json!({"stream":{"file":text(request,"artifact_label")?,"bytes":sink.length,"sha256":hex(&sink.hash.finalize())}})
    } else {
        if length > (1 << 20) + 1 {
            return Err(Error::LimitExceeded("materialized conformance input"));
        }
        let mut bytes = Vec::new();
        initial.write_to(&mut bytes)?;
        blob(&bytes)
    };
    let mut round_bindings = Vec::new();
    let mut round_frames = Vec::new();
    let mut branch_frames = Vec::new();
    let mut fold_frames = Vec::new();
    for (index, layout) in trace.round_layouts().iter().enumerate() {
        let effective = RoundBinding::new(binding.clone(), trace.histories()[index].clone());
        round_bindings.push(blob(&effective.to_bytes()?));
        let frame = if context.fields().round_profile == RoundProfileId::DeepVector {
            StateFrame::Vector(VectorRoundFrame::new(
                &context,
                &effective,
                layout,
                index as u64,
                &trace.states()[index],
            )?)
        } else {
            StateFrame::Scalar(RoundFrame::new(
                &context,
                &effective,
                layout,
                index as u64,
                &trace.states()[index],
            )?)
        };
        round_frames.push(blob(&frame.to_bytes()?));
        let mut group = Vec::new();
        if context.fields().round_profile != RoundProfileId::WideOnce {
            for (position, &algorithm) in context.fields().joint_algorithms.iter().enumerate() {
                group.push(blob(
                    &DeepBranchFrame::new(
                        &context,
                        index as u64,
                        position,
                        algorithm,
                        frame.clone(),
                    )?
                    .to_bytes()?,
                ));
            }
        }
        branch_frames.push(group);
        if context.fields().round_profile == RoundProfileId::Deep {
            fold_frames.push(blob(
                &DeepFoldFrame::new(&context, index as u64, &trace.branch_outputs()[index])?
                    .to_bytes()?,
            ));
        }
    }
    let init_placements: Vec<_> = trace
        .init_layout()
        .placements()
        .iter()
        .map(|item| json!([u16::from(item.field()), item.slot()]))
        .collect();
    let round_placements: Vec<Vec<_>> = trace
        .round_layouts()
        .iter()
        .map(|plan| {
            plan.placements()
                .iter()
                .map(|item| json!([u16::from(item.field()), item.slot()]))
                .collect()
        })
        .collect();
    let branch_outputs: Vec<Vec<Value>> =
        if context.fields().round_profile == RoundProfileId::WideOnce {
            (0..trace.round_layouts().len())
                .map(|_| Vec::new())
                .collect()
        } else {
            trace
                .branch_outputs()
                .iter()
                .map(|group| blobs(group))
                .collect()
        };
    let outputs = json!({
        "suite_id":u16::from(context.fields().suite_id),"history_enabled":true,"context":blob(&context.to_bytes()?),
        "cardinality":blob(&binding.cardinality().to_bytes()?),"anchor":blob(&binding.anchor().to_bytes()?),"anchor_components":blobs(binding.anchor().components()),
        "length_signature":blob(&binding.length_signature().to_bytes()?),"joint":blob(&binding.joint_signature().to_bytes()?),"joint_components":blobs(binding.joint_signature().components()),
        "binding":blob(&binding.to_bytes()?),"target_round":evaluation.parameters().target_round(),"state_count":evaluation.parameters().state_count(),"parameters":blob(&evaluation.parameters().to_bytes()?),
        "init_layout":blob(&trace.init_layout().to_bytes()?),"init_placements":init_placements,
        "round_layouts":trace.round_layouts().iter().map(|value|value.to_bytes().map(|data|blob(&data))).collect::<Result<Vec<_>>>()?,"round_placements":round_placements,
        "histories":trace.histories().iter().map(|value|value.to_bytes().map(|data|blob(&data))).collect::<Result<Vec<_>>>()?,"round_bindings":round_bindings,
        "init_frame":init_frame,"round_frames":round_frames,"branch_frames":branch_frames,"branch_outputs":branch_outputs,"fold_frames":fold_frames,"states":blobs(trace.states()),
        "header":blob(&evaluation.header().to_bytes()?),"window":blob(&evaluation.window().to_bytes()?),"digest":blob(&digest_from_evaluation(&evaluation)?.to_bytes()?)
    });
    eprintln!(
        "{}",
        json!({"case_id":text(request,"case_id")?,"source_replays":source.replays.get(),"source_bytes_read":source.read_bytes.get(),"maximum_source_chunk":source.max_chunk.get(),"retention":"trace","client":"native-test"})
    );
    Ok(outputs)
}

pub(crate) fn route_request(request: &Value) -> Result<Value> {
    let route = text(request, "route")?;
    if route == "bytes" {
        return evaluate_request(request);
    }
    let context = Context::from_bytes(&unhex(text(request, "context_hex")?)?)?;
    let path = PathBuf::from(text(request, "message_file")?);
    let length = request["message_size"]
        .as_u64()
        .ok_or(Error::InvalidInput("missing input length"))?;
    if length > (1 << 20) + 1 {
        return Err(Error::LimitExceeded("operational baseline input"));
    }
    if path.metadata()?.len() != length {
        return Err(Error::SourceChanged("operational input length changed"));
    }
    let digest = match route {
        "file" => api::hash_file(
            &context,
            &path,
            FileOptions {
                snapshot: true,
                use_mmap: false,
            },
            None,
            None,
        )?,
        "reader-4096" | "reader-65536" => {
            let read_size = route[7..]
                .parse()
                .map_err(|_| Error::InvalidInput("invalid reader chunk size"))?;
            api::hash_reader(
                &context,
                &mut File::open(&path)?,
                SourcePolicy {
                    read_size,
                    ..SourcePolicy::default()
                },
                None,
                None,
            )?
        }
        "incremental-1" | "incremental-4096" | "incremental-1048576" => {
            let size: usize = route[12..]
                .parse()
                .map_err(|_| Error::InvalidInput("invalid incremental chunk size"))?;
            let mut input = File::open(&path)?;
            let mut buffer = vec![0; size];
            let mut hasher = Hasher::new(context.clone(), None, SourcePolicy::default())?;
            loop {
                let mut filled = 0;
                while filled < size {
                    match input.read(&mut buffer[filled..]) {
                        Ok(0) => break,
                        Ok(count) => filled += count,
                        Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
                        Err(error) => return Err(error.into()),
                    }
                }
                if filled == 0 {
                    break;
                }
                hasher.update(&buffer[..filled])?;
            }
            hasher.finalize(None)?
        }
        "thread-2" | "thread-4" => {
            let message = std::fs::read(&path)?;
            let workers = if route == "thread-2" { 2 } else { 4 };
            api::hash_bytes(
                &context,
                &message,
                Some(&ThreadDeepBranchBackend::new(workers)?),
                None,
            )?
        }
        "process-2" | "process-4" => {
            let message = std::fs::read(&path)?;
            let workers = if route == "process-2" { 2 } else { 4 };
            let backend = ProcessDeepBranchBackend::new(workers, text(request, "worker_file")?)?;
            api::hash_bytes(&context, &message, Some(&backend), None)?
        }
        _ => return Err(Error::InvalidInput("unknown operational route")),
    };
    Ok(json!({"context":blob(&context.to_bytes()?),"digest":blob(&digest.to_bytes()?)}))
}

pub(crate) fn codec_request(request: &Value) -> Result<Value> {
    let input = unhex(text(request, "input_hex")?)?;
    let result = match text(request, "parser")? {
        "context" => Context::from_bytes(&input).and_then(|value| value.to_bytes()),
        "binding" => PersistentBinding::from_bytes(&input).and_then(|value| value.to_bytes()),
        "window" => TrajectoryWindow::from_bytes(&input).and_then(|value| value.to_bytes()),
        "digest" => SigmaDigest::from_bytes(&input).and_then(|value| value.to_bytes()),
        "history" => HistoryCommitment::from_bytes(&input).and_then(|value| value.to_bytes()),
        "layout-plan" => HistoryLayoutPlan::from_bytes(&input).and_then(|value| value.to_bytes()),
        _ => return Err(Error::InvalidInput("unknown conformance parser")),
    };
    Ok(match result {
        Ok(canonical) => json!({"accepted":true,"canonical_hex":hex(&canonical)}),
        Err(_) => json!({"accepted":false,"canonical_hex":Value::Null}),
    })
}

fn run() -> std::result::Result<(), Box<dyn std::error::Error>> {
    let source_commit = env::args().nth(1).ok_or("source commit is required")?;
    if source_commit == "--build-id" {
        println!("{}", sigma_core::version::BUILD_ID);
        return Ok(());
    }
    if source_commit.len() != 40
        || !source_commit
            .bytes()
            .all(|byte| byte.is_ascii_hexdigit() && !byte.is_ascii_uppercase())
    {
        return Err("invalid source commit".into());
    }
    let mut executable = File::open(env::current_exe()?)?;
    let mut fingerprint = Sha256::new();
    let mut buffer = [0; 65536];
    loop {
        let count = executable.read(&mut buffer)?;
        if count == 0 {
            break;
        }
        fingerprint.update(&buffer[..count]);
    }
    let engine = json!({"implementation":"rust-core-native-test","artifact_sha256":hex(&fingerprint.finalize()),"source_commit":source_commit});
    let mut input = BufReader::new(io::stdin().lock());
    let mut output = BufWriter::new(io::stdout().lock());
    loop {
        let mut line = Vec::new();
        let count = input
            .by_ref()
            .take(MAX_REQUEST + 1)
            .read_until(b'\n', &mut line)?;
        if count == 0 {
            break;
        }
        if count as u64 > MAX_REQUEST {
            return Err("request exceeds record limit".into());
        }
        let request: Value = serde_json::from_slice(&line)?;
        if request["schema"] != "sigma-native-request-v1" {
            return Err("invalid request schema".into());
        }
        let case_id = text(&request, "case_id")?;
        if case_id.is_empty() {
            return Err("empty case identity".into());
        }
        let result = match text(&request, "mode")? {
            "evaluate" | "large" => evaluate_request(&request),
            "codec" => codec_request(&request),
            "route" => route_request(&request),
            _ => Err(Error::InvalidInput("unknown native request mode")),
        };
        let (status, outputs) = match result {
            Ok(value) => ("ok", value),
            Err(error) => {
                eprintln!("{}", json!({"case_id":case_id,"error":error.to_string()}));
                ("error", Value::Null)
            }
        };
        serde_json::to_writer(
            &mut output,
            &json!({"schema":"sigma-conformance-result-v1","case_id":case_id,"engine":engine,"status":status,"outputs":outputs}),
        )?;
        output.write_all(b"\n")?;
        output.flush()?;
    }
    Ok(())
}
fn main() {
    if let Err(error) = run() {
        eprintln!("{error}");
        std::process::exit(1);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hex_roundtrip_and_rejections() {
        assert_eq!(unhex(&hex(&[0, 255, 42])).unwrap(), [0, 255, 42]);
        assert!(unhex("0").is_err());
        assert!(unhex("gg").is_err());
        assert!(unhex("é").is_err());
    }
}
