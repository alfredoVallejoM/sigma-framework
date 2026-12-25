//! Scheduling-only branch executors; the trajectory owns all binding semantics.

pub mod branches;
#[doc(hidden)]
pub mod ipc;
pub mod process;
mod session;
pub mod thread;

pub use process::ProcessDeepBranchBackend;
pub(crate) use session::BackendEvaluation;
#[doc(hidden)]
pub use session::ParallelBackendSession;
pub use thread::{MAX_DEEP_WORKERS, ThreadDeepBranchBackend};

pub use branches::{
    DeepBranchBackend, DeepBranchResult, DeepBranchTask, SERIAL_DEEP_BRANCH_BACKEND,
    SerialDeepBranchBackend, execute_deep_tasks,
};
