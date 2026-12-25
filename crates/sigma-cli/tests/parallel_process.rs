use std::{
    collections::BTreeSet,
    path::{Path, PathBuf},
    sync::atomic::{AtomicU64, Ordering},
};

use sigma_core::{
    Context, Error, Suite,
    backends::{
        DeepBranchBackend, DeepBranchTask, ProcessDeepBranchBackend, SERIAL_DEEP_BRANCH_BACKEND,
        execute_deep_tasks,
    },
    instrumentation::{capture_oracle_inputs, count_primitives},
    rounds::{control::CancellationToken, evaluate::evaluate_bytes},
    spec::ids::{AlgorithmId, DomainId},
};

// Prevent a concurrent test's fork from inheriting an open file descriptor
// while an executable fixture is being written (Linux ETXTBSY). Workers in
// each pool still run concurrently. Tests using read-only binaries may overlap.
static EXECUTABLE_FIXTURES: std::sync::RwLock<()> = std::sync::RwLock::new(());

fn worker() -> &'static Path {
    Path::new(env!("CARGO_BIN_EXE_sigma-worker"))
}

struct Scratch(PathBuf);
impl Scratch {
    fn new() -> Self {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let path = std::env::temp_dir().join(format!(
            "sigma native process {} {}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        std::fs::create_dir(&path).unwrap();
        Self(path)
    }
    fn copied_worker(&self) -> PathBuf {
        let path = self.0.join("native worker with spaces");
        std::fs::copy(worker(), &path).unwrap();
        path
    }
}
impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[test]
fn native_processes_match_serial_values_and_observations() {
    let _fixture_guard = EXECUTABLE_FIXTURES
        .read()
        .unwrap_or_else(|e| e.into_inner());
    for suite in [Suite::Deep, Suite::DeepVector] {
        let context = Context::for_suite(suite, b"native process conformance", &[], &[]).unwrap();
        let (expected, counts, physical, inputs) = {
            let counter = count_primitives();
            let capture = capture_oracle_inputs(8 << 20);
            let result =
                evaluate_bytes(&context, b"fresh native processes", None, None, true).unwrap();
            (
                result,
                counter.counts(),
                counter.physical_counts(),
                capture.records(),
            )
        };
        for workers in [0, 1, 2, 4] {
            let backend = ProcessDeepBranchBackend::new(workers, worker()).unwrap();
            let counter = count_primitives();
            let capture = capture_oracle_inputs(8 << 20);
            let actual = evaluate_bytes(
                &context,
                b"fresh native processes",
                Some(&backend),
                None,
                true,
            )
            .unwrap();
            assert_eq!(actual, expected);
            assert_eq!(counter.counts(), counts);
            assert_eq!(counter.physical_counts(), physical);
            assert_eq!(capture.records(), inputs);
        }
    }
}

#[test]
fn native_ipc_streams_large_generic_frames_and_capture() {
    let _fixture_guard = EXECUTABLE_FIXTURES
        .read()
        .unwrap_or_else(|e| e.into_inner());
    let task = DeepBranchTask::new(
        0,
        AlgorithmId::Blake2b512,
        vec![0x6d; 2 * (1 << 20) + 77],
        DomainId::HistoryDeepBranchFrame,
    )
    .unwrap();
    let (expected, inputs) = {
        let capture = capture_oracle_inputs(task.frame().len() + 10);
        let values =
            execute_deep_tasks(&SERIAL_DEEP_BRANCH_BACKEND, std::slice::from_ref(&task)).unwrap();
        (values, capture.records())
    };
    let backend = ProcessDeepBranchBackend::new(2, worker()).unwrap();
    let capture = capture_oracle_inputs(task.frame().len() + 10);
    let rows = backend.execute(std::slice::from_ref(&task)).unwrap();
    assert_eq!(rows[0].value(), expected[0]);
    assert_eq!(rows[0].oracle_inputs(), inputs);
    assert!(capture.records().is_empty());
    assert_eq!(capture.retained_bytes(), 0);
    assert_eq!(execute_deep_tasks(&backend, &[task]).unwrap(), expected);
    assert_eq!(capture.records(), inputs);
}

#[cfg(target_os = "linux")]
fn children_for_worker(worker: &Path) -> BTreeSet<u32> {
    // Per-thread children files may be absent on Linux without CONFIG_CHECKPOINT_RESTORE.
    // Always check the parent identity; workers belonging to another test do not count.
    let mut matching = BTreeSet::new();
    let parent = std::process::id();
    for entry in std::fs::read_dir("/proc").unwrap() {
        let path = entry.unwrap().path();
        let Some(pid) = path
            .file_name()
            .and_then(|n| n.to_str())
            .and_then(|n| n.parse::<u32>().ok())
        else {
            continue;
        };
        let Ok(status) = std::fs::read_to_string(path.join("status")) else {
            continue;
        };
        if status
            .lines()
            .find_map(|line| line.strip_prefix("PPid:")?.trim().parse::<u32>().ok())
            != Some(parent)
        {
            continue;
        }
        let Ok(command) = std::fs::read(path.join("cmdline")) else {
            continue;
        };
        if command.split(|&byte| byte == 0).next() == Some(worker.as_os_str().as_encoded_bytes()) {
            matching.insert(pid);
        }
    }
    matching
}

#[cfg(target_os = "linux")]
#[test]
fn process_pool_is_reused_per_evaluation_and_reaped_before_return() {
    let _fixture_guard = EXECUTABLE_FIXTURES
        .write()
        .unwrap_or_else(|e| e.into_inner());
    use sigma_core::instrumentation::{Phase, PhaseEventKind, observe_phases};
    use std::{cell::RefCell, rc::Rc};
    let scratch = Scratch::new();
    let path = scratch.copied_worker();
    let backend = ProcessDeepBranchBackend::new(2, &path).unwrap();
    let observed = Rc::new(RefCell::new(Vec::new()));
    let target = observed.clone();
    let selected = path.clone();
    let _scope = observe_phases(move |event| {
        if event.phase == Phase::Branches && event.kind == PhaseEventKind::Exit {
            target.borrow_mut().push(children_for_worker(&selected));
        }
    });
    let context = Context::for_suite(Suite::Deep, b"one native pool", &[], &[]).unwrap();
    evaluate_bytes(&context, b"owned pool", Some(&backend), None, false).unwrap();
    let first = observed.borrow().first().cloned().unwrap();
    assert_eq!(first.len(), 2);
    assert!(observed.borrow().len() > 1);
    assert!(observed.borrow().iter().all(|pids| pids == &first));
    assert!(children_for_worker(&path).is_empty());
    for pid in first {
        assert!(!Path::new(&format!("/proc/{pid}")).exists());
    }
}

#[cfg(unix)]
fn script(path: &Path, contents: &str) {
    use std::os::unix::fs::PermissionsExt;
    std::fs::write(path, contents).unwrap();
    std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700)).unwrap();
}

#[cfg(unix)]
#[test]
fn startup_eof_and_invalid_protocol_fail_without_fallback() {
    let _fixture_guard = EXECUTABLE_FIXTURES
        .write()
        .unwrap_or_else(|e| e.into_inner());
    let scratch = Scratch::new();
    for (name, body) in [
        ("exit worker", "#!/bin/sh\nexit 37\n"),
        ("bad protocol", "#!/bin/sh\nprintf '\\377\\377\\377\\377'\n"),
    ] {
        let path = scratch.0.join(name);
        script(&path, body);
        let backend = ProcessDeepBranchBackend::new(2, &path).unwrap();
        let context = Context::for_suite(Suite::DeepVector, b"fail closed", &[], &[]).unwrap();
        assert!(matches!(
            evaluate_bytes(&context, b"no serial fallback", Some(&backend), None, false),
            Err(sigma_core::Error::Backend(_))
        ));
        #[cfg(target_os = "linux")]
        assert!(children_for_worker(&path).is_empty());
    }
}

#[cfg(target_os = "linux")]
#[test]
fn cancellation_kills_and_waits_children_blocked_before_handshake() {
    let _fixture_guard = EXECUTABLE_FIXTURES
        .write()
        .unwrap_or_else(|e| e.into_inner());
    use std::time::{Duration, Instant};
    let scratch = Scratch::new();
    let path = scratch.0.join("blocked worker");
    let marker = scratch.0.join("pid");
    let quoted = marker.to_string_lossy().replace('\'', "'\\''");
    script(
        &path,
        &format!("#!/bin/sh\nprintf '%s' \"$$\" > '{quoted}'\nexec /bin/sleep 60\n"),
    );
    let token = CancellationToken::new();
    let cancel = token.clone();
    let marker_copy = marker.clone();
    let cancellation = std::thread::spawn(move || {
        let deadline = Instant::now() + Duration::from_secs(5);
        while !marker_copy.exists() && Instant::now() < deadline {
            std::thread::sleep(Duration::from_millis(1));
        }
        cancel.cancel();
    });
    let backend = ProcessDeepBranchBackend::new(1, &path).unwrap();
    let context = Context::for_suite(Suite::Deep, b"kill blocked native worker", &[], &[]).unwrap();
    let result = evaluate_bytes(&context, b"cancel", Some(&backend), Some(&token), false);
    cancellation.join().unwrap();
    assert!(matches!(result, Err(Error::Cancelled)));
    let pid: u32 = std::fs::read_to_string(marker).unwrap().parse().unwrap();
    assert!(!Path::new(&format!("/proc/{pid}")).exists());
    assert!(children_for_worker(&path).is_empty());
}
