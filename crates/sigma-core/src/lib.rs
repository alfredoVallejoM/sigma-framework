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
pub mod version;

pub use error::{Error, Result};
pub use spec::context::{Context, ContextFields};
pub use spec::ids::Suite;
