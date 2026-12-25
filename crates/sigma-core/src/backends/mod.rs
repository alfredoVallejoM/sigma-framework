//! Scheduling-only branch executors; the trajectory owns all binding semantics.

pub mod branches;

pub use branches::{
    DeepBranchBackend, DeepBranchResult, DeepBranchTask, SERIAL_DEEP_BRANCH_BACKEND,
    SerialDeepBranchBackend, execute_deep_tasks,
};
