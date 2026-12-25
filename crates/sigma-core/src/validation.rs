//! Numeric preconditions for consumers of the native API.
use crate::{Error, Result};

/// Validate an inclusive integer interval. The parameter type rejects booleans
/// and floating-point values without an implicit conversion.
pub fn require_int(name: &'static str, value: i128, minimum: i128, maximum: i128) -> Result<i128> {
    if (minimum..=maximum).contains(&value) {
        Ok(value)
    } else {
        Err(Error::InvalidInput(name))
    }
}
