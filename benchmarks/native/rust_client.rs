//! Native cost client B. Acquisition belongs to the external paired harness.
//! The only unsafe calls collect Linux OS resource metrics outside the timer.

use std::{
    ffi::{OsStr, OsString},
    fs::{self, File},
    io,
    path::PathBuf,
    sync::Arc,
    time::Instant,
};

use serde_json::{Value, json};
use sigma_core::{
    Context, api,
    backends::{DeepBranchBackend, ProcessDeepBranchBackend, ThreadDeepBranchBackend},
    instrumentation::{PrimitiveCount, count_primitives},
    outputs::Digest,
    sources::{BytesSource, FileOptions, Hasher, SourcePolicy},
};

type ClientResult<T> = Result<T, Box<dyn std::error::Error>>;

struct Config {
    operation: String,
    context: Context,
    message: Vec<u8>,
    message_path: PathBuf,
    evidence: Vec<u8>,
    backend: Option<Arc<dyn DeepBranchBackend>>,
    backend_requested: String,
    backend_used: String,
    lot: usize,
    chunk_size: usize,
}

struct Outcome {
    wire: Option<Vec<u8>>,
    verdict: bool,
}

fn policy() -> SourcePolicy {
    SourcePolicy {
        max_memory_bytes: 1 << 20,
        max_spool_bytes: 1 << 30,
        read_size: 1 << 20,
        temp_dir: None,
    }
}

fn text(value: &OsStr) -> ClientResult<&str> {
    value
        .to_str()
        .ok_or_else(|| "operation, backend and numbers must be ASCII".into())
}

fn backend(name: &str) -> ClientResult<(Option<Arc<dyn DeepBranchBackend>>, String)> {
    match name {
        "serial" => Ok((None, "serial".into())),
        "threads2" | "threads4" => {
            let workers = if name == "threads2" { 2 } else { 4 };
            let executor = ThreadDeepBranchBackend::new(workers)?;
            let used = format!("threads{}", executor.workers());
            Ok((Some(Arc::new(executor)), used))
        }
        "processes2" | "processes4" => {
            let workers = if name == "processes2" { 2 } else { 4 };
            // The harness installs this client beside its matching native worker.
            // No executable search path or Python runtime is used.
            let worker = std::env::current_exe()?.with_file_name("sigma-worker");
            let executor = ProcessDeepBranchBackend::new(workers, worker)?;
            let used = format!("processes{}", executor.workers());
            Ok((Some(Arc::new(executor)), used))
        }
        _ => Err("invalid backend".into()),
    }
}

impl Config {
    fn parse(arguments: Vec<OsString>) -> ClientResult<Self> {
        if arguments.len() != 7 {
            return Err(
                "expected: operation context.bin message.bin evidence.bin|- backend lot chunk_size"
                    .into(),
            );
        }
        let operation = text(&arguments[0])?.to_owned();
        if !matches!(
            operation.as_str(),
            "hash_bytes"
                | "observe_hash_bytes"
                | "hash_reader"
                | "incremental"
                | "structure_from_wire"
                | "verify_from_wire"
                | "hash_file_snapshot"
        ) {
            return Err("invalid operation".into());
        }
        let lot = text(&arguments[5])?.parse::<usize>()?;
        let chunk_size = text(&arguments[6])?.parse::<usize>()?;
        if !(1..=8192).contains(&lot) {
            return Err("invalid lot".into());
        }
        if operation == "observe_hash_bytes" && lot != 1 {
            return Err("observed operation requires lot1".into());
        }
        if (operation == "incremental" && !matches!(chunk_size, 4096 | 1048576))
            || (operation != "incremental" && chunk_size != 0)
        {
            return Err("invalid chunk_size for operation".into());
        }
        if matches!(
            operation.as_str(),
            "hash_reader" | "incremental" | "hash_file_snapshot"
        ) && lot != 1
        {
            return Err("streaming operations require lot1".into());
        }
        let backend_requested = text(&arguments[4])?.to_owned();
        if matches!(
            operation.as_str(),
            "structure_from_wire" | "verify_from_wire"
        ) && backend_requested != "serial"
        {
            return Err("wire verification requires serial backend".into());
        }
        let (backend, backend_used) = backend(&backend_requested)?;
        let context = Context::from_bytes(&fs::read(PathBuf::from(arguments[1].clone()))?)?;
        let message_path = PathBuf::from(arguments[2].clone());
        let message = if matches!(operation.as_str(), "hash_reader" | "hash_file_snapshot") {
            Vec::new()
        } else {
            fs::read(&message_path)?
        };
        let evidence = if matches!(
            operation.as_str(),
            "structure_from_wire" | "verify_from_wire"
        ) {
            if arguments[3].as_os_str() == OsStr::new("-") {
                return Err("wire verification requires evidence".into());
            }
            fs::read(PathBuf::from(arguments[3].clone()))?
        } else {
            Vec::new()
        };
        Ok(Self {
            operation,
            context,
            message,
            message_path,
            evidence,
            backend,
            backend_requested,
            backend_used,
            lot,
            chunk_size,
        })
    }

    fn invoke(&self) -> ClientResult<Outcome> {
        let executor = self.backend.as_deref();
        let digest = match self.operation.as_str() {
            "hash_bytes" | "observe_hash_bytes" => {
                api::hash_bytes(&self.context, &self.message, executor, None)?
            }
            "hash_reader" => {
                // Open, capture, spool, evaluate and close belong to this operation.
                let mut reader = File::open(&self.message_path)?;
                api::hash_reader(&self.context, &mut reader, policy(), executor, None)?
            }
            "hash_file_snapshot" => api::hash_file(
                &self.context,
                &self.message_path,
                FileOptions {
                    snapshot: true,
                    use_mmap: false,
                },
                executor,
                None,
            )?,
            "incremental" => {
                let mut hasher = Hasher::new(self.context.clone(), self.backend.clone(), policy())?;
                for chunk in self.message.chunks(self.chunk_size) {
                    hasher.update(chunk)?;
                }
                hasher.finalize(None)?
            }
            "structure_from_wire" => {
                let inspection = api::verify_structure(&self.evidence)?;
                return Ok(Outcome {
                    wire: None,
                    verdict: inspection.structure_valid(),
                });
            }
            "verify_from_wire" => {
                // Parse inside every operation, not during common input preparation.
                let evidence = Digest::from_bytes(&self.evidence)?;
                let source = BytesSource::new(self.message.clone());
                return Ok(Outcome {
                    wire: None,
                    verdict: api::verify(&source, &evidence, &self.context)?,
                });
            }
            _ => unreachable!("operation was validated"),
        };
        Ok(Outcome {
            wire: Some(digest.to_bytes()?),
            verdict: true,
        })
    }
}

#[cfg(target_os = "linux")]
fn usage(who: libc::c_int) -> ClientResult<libc::rusage> {
    // SAFETY: Linux rusage consists of integer/timeval fields; zero is a valid
    // value. Its exclusive aligned storage remains live through getrusage.
    let mut value = unsafe { std::mem::zeroed::<libc::rusage>() };
    // SAFETY: `who` is SELF or CHILDREN and `value` is writable, disjoint storage.
    if unsafe { libc::getrusage(who, &mut value) } != 0 {
        return Err(io::Error::last_os_error().into());
    }
    Ok(value)
}

#[cfg(target_os = "linux")]
fn cpu_ns(usage: &libc::rusage) -> ClientResult<u64> {
    let seconds = u64::try_from(usage.ru_utime.tv_sec)?
        .checked_add(u64::try_from(usage.ru_stime.tv_sec)?)
        .ok_or("CPU seconds overflow")?;
    let micros = u64::try_from(usage.ru_utime.tv_usec)?
        .checked_add(u64::try_from(usage.ru_stime.tv_usec)?)
        .ok_or("CPU microseconds overflow")?;
    seconds
        .checked_mul(1_000_000_000)
        .and_then(|value| {
            micros
                .checked_mul(1000)
                .and_then(|part| value.checked_add(part))
        })
        .ok_or_else(|| "CPU resource counter overflow".into())
}

fn hex(bytes: &[u8]) -> String {
    const DIGITS: &[u8; 16] = b"0123456789abcdef";
    let mut value = String::with_capacity(bytes.len() * 2);
    for &byte in bytes {
        value.push(char::from(DIGITS[usize::from(byte >> 4)]));
        value.push(char::from(DIGITS[usize::from(byte & 15)]));
    }
    value
}

fn count_rows(counts: &[PrimitiveCount]) -> Vec<Value> {
    counts
        .iter()
        .map(|count| {
            json!({
                "algorithm": u16::from(count.algorithm), "domain": u16::from(count.domain),
                "calls": count.calls, "input_bytes": count.input_bytes,
                "output_bytes": count.output_bytes,
            })
        })
        .collect()
}

#[cfg(target_os = "linux")]
fn run() -> ClientResult<Value> {
    let config = Config::parse(std::env::args_os().skip(1).collect())?;
    for _ in 0..2 {
        drop(std::hint::black_box(config.invoke()?));
    }
    let observation = (config.operation == "observe_hash_bytes").then(count_primitives);
    let mut last = None;
    let own_before = usage(libc::RUSAGE_SELF)?;
    let child_before = usage(libc::RUSAGE_CHILDREN)?;
    let start = Instant::now();
    for _ in 0..config.lot {
        last = Some(std::hint::black_box(config.invoke()?));
    }
    let elapsed_ns = u64::try_from(start.elapsed().as_nanos())?;
    let own_after = usage(libc::RUSAGE_SELF)?;
    let child_after = usage(libc::RUSAGE_CHILDREN)?;
    let last = last.expect("lot is positive");
    let counts = observation
        .as_ref()
        .map(|scope| count_rows(&scope.counts()));
    let physical_counts = observation
        .as_ref()
        .map(|scope| count_rows(&scope.physical_counts()));
    drop(observation);
    Ok(json!({
        "client": "B", "operation": config.operation,
        "backend_requested": config.backend_requested, "backend_used": config.backend_used,
        "lot": config.lot, "elapsed_ns": elapsed_ns,
        "own_cpu_ns": cpu_ns(&own_after)?.checked_sub(cpu_ns(&own_before)?).ok_or("own CPU counter decreased")?,
        "child_cpu_ns": cpu_ns(&child_after)?.checked_sub(cpu_ns(&child_before)?).ok_or("child CPU counter decreased")?,
        "rss_bytes": u64::try_from(own_after.ru_maxrss)?.checked_mul(1024).ok_or("RSS overflow")?,
        "child_rss_bytes": u64::try_from(child_after.ru_maxrss)?.checked_mul(1024).ok_or("RSS overflow")?,
        "rss_method": "Linux getrusage ru_maxrss KiB; process-lifetime peaks, including warmups",
        "aggregate_rss_bytes": null, "allocations": null, "copies": null,
        "source_bytes": null, "internal_bytes": null, "source_replays": null,
        "spool_bytes": null, "aggregate_temporary_bytes": null,
        "wire_hex": last.wire.as_deref().map(hex), "verdict": last.verdict,
        "counts": counts, "physical_counts": physical_counts,
    }))
}

#[cfg(target_os = "linux")]
pub(crate) fn main() -> std::process::ExitCode {
    match run() {
        Ok(value) => {
            println!("{value}");
            std::process::ExitCode::SUCCESS
        }
        Err(error) => {
            eprintln!("native-cost B: {error}");
            std::process::ExitCode::from(2)
        }
    }
}

#[cfg(not(target_os = "linux"))]
pub(crate) fn main() -> std::process::ExitCode {
    eprintln!("native-cost B: this resource collector is prepared only for Linux");
    std::process::ExitCode::from(2)
}
