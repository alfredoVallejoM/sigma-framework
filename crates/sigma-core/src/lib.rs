#![forbid(unsafe_code)]

pub mod api;
pub mod backends;
pub mod binding;
pub mod crypto;
pub mod error;
pub mod instrumentation;
pub mod layout;
pub mod outputs;
pub mod sources;
pub mod rounds {
    pub mod control;
    pub mod evaluate;
    pub mod framing;
    pub mod trajectory;
}
pub mod spec;
pub mod suites;
pub mod validation;
pub mod version;

pub use error::{Error, Result};
pub use spec::context::{Context, ContextFields};
pub use spec::ids::Suite;

pub use api::verify_bytes;
/// Primary application surface. All entry points operate directly in Rust.
pub use api::{
    Checkpoint, Digest, Hasher, evaluate, hash_bytes, hash_file, hash_reader, verify,
    verify_structure,
};
pub use rounds::evaluate::{Evaluation, evaluate_bytes};
pub use sources::SliceSource;
pub const AUTHOR: &str = "Alfredo Vallejo Martín";
