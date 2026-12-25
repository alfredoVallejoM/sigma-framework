use std::{error::Error as _, io};

use sigma_core::{
    Error,
    backends::{
        DeepBranchBackend, DeepBranchResult, DeepBranchTask, ThreadDeepBranchBackend,
        execute_deep_tasks,
    },
    instrumentation::capture_oracle_inputs,
    spec::ids::{AlgorithmId, DomainId},
};

fn task() -> DeepBranchTask {
    DeepBranchTask::new(
        0,
        AlgorithmId::Sha512,
        vec![7; 12],
        DomainId::HistoryDeepBranchFrame,
    )
    .unwrap()
}

struct Extension(u8);
impl DeepBranchBackend for Extension {
    fn name(&self) -> &str {
        "thread"
    }
    fn execute(&self, tasks: &[DeepBranchTask]) -> sigma_core::Result<Vec<DeepBranchResult>> {
        match self.0 {
            0 => Err(io::Error::from(io::ErrorKind::BrokenPipe).into()),
            1 => Err(Error::Cancelled),
            2 => Err(Error::LimitExceeded("external quota")),
            4 => Err(Error::Callback(
                "foreign callback exception retained by its owner",
            )),
            _ => tasks
                .iter()
                .map(|task| DeepBranchResult::new(task.position(), vec![0; 64]))
                .collect(),
        }
    }
}

#[test]
fn external_failure_and_invalid_results_are_backend_errors_with_causes() {
    let task = task();
    let error = execute_deep_tasks(&Extension(0), std::slice::from_ref(&task)).unwrap_err();
    assert!(matches!(error, Error::Backend(_)));
    let cause = error.source().unwrap().downcast_ref::<Error>().unwrap();
    assert!(matches!(cause, Error::Io(_)));
    assert!(cause.source().is_some());
    let error = execute_deep_tasks(&Extension(3), &[task]).unwrap_err();
    assert!(matches!(error, Error::Backend(_)));
    assert!(matches!(
        error.source().unwrap().downcast_ref::<Error>().unwrap(),
        Error::InvalidState(_)
    ));
    assert!(error.to_string().contains("incorrect component"));
}

#[test]
fn cancellation_quota_and_public_task_errors_keep_their_categories() {
    let task = task();
    assert!(matches!(
        execute_deep_tasks(&Extension(1), std::slice::from_ref(&task)),
        Err(Error::Cancelled)
    ));
    assert!(matches!(
        execute_deep_tasks(&Extension(2), std::slice::from_ref(&task)),
        Err(Error::LimitExceeded(_))
    ));
    assert!(matches!(
        execute_deep_tasks(&Extension(4), std::slice::from_ref(&task)),
        Err(Error::Callback(_))
    ));
    let _capture = capture_oracle_inputs(0);
    assert!(matches!(
        execute_deep_tasks(&ThreadDeepBranchBackend::new(1).unwrap(), &[task]),
        Err(Error::LimitExceeded(_))
    ));
    assert!(matches!(
        execute_deep_tasks(&Extension(0), &[]),
        Err(Error::InvalidInput(_))
    ));
    assert!(matches!(
        ThreadDeepBranchBackend::new(65),
        Err(Error::InvalidInput(_))
    ));
}

#[cfg(unix)]
#[test]
fn native_worker_startup_failure_has_backend_category_and_io_cause() {
    use sigma_core::backends::ProcessDeepBranchBackend;
    use std::os::unix::fs::PermissionsExt;
    let scratch = tempfile::tempdir().unwrap();
    let path = scratch.path().join("not executable");
    std::fs::write(&path, b"").unwrap();
    std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).unwrap();
    let backend = ProcessDeepBranchBackend::new(1, path).unwrap();
    let error = execute_deep_tasks(&backend, &[task()]).unwrap_err();
    assert!(matches!(error, Error::Backend(_)));
    let cause = error.source().unwrap().downcast_ref::<Error>().unwrap();
    assert!(matches!(cause, Error::Io(_)));
    assert!(cause.source().is_some());
}
