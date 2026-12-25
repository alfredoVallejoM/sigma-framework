//! Package releases, wire containers and suite identifiers evolve separately.

pub const PACKAGE_VERSION: &str = env!("CARGO_PKG_VERSION");
pub const PYTHON_REFERENCE_PACKAGE_VERSION: &str = "3.0.0a1";
pub const REFERENCE_COMMIT: &str = "db8d3848a1e0c43d69837d2d9385464c481193df";
pub const CONTEXT_WIRE_VERSION: u16 = 3;
pub const DIGEST_WIRE_VERSION: u16 = 3;
pub const EVIDENCE_WIRE_VERSION: u16 = 3;
pub const ACTIVE_SUITE_FAMILIES: [&str; 3] = ["Sigma-Wide", "Sigma-Deep", "Sigma-DeepVector"];
