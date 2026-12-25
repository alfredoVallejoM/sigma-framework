//! Sigma C ABI v1. Pointer validity, ownership and reentry follow include/sigma.h and ABI.md.
#![deny(unsafe_op_in_unsafe_fn)]

mod backend;
mod buffer;
mod context;
mod exports;
mod handles;
mod incremental;
mod operations;
mod options;
mod python_bridge;
mod result;
mod sources;
mod status;
