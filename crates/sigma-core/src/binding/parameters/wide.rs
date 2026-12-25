//! Arbitrary-width compatibility for the public Python sampler, off the hot path.

use super::ByteReader;
use crate::{Error, Result};

fn trimmed(bytes: &[u8]) -> &[u8] {
    &bytes[bytes
        .iter()
        .position(|byte| *byte != 0)
        .unwrap_or(bytes.len())..]
}
fn compare(a: &[u8], b: &[u8]) -> std::cmp::Ordering {
    let (a, b) = (trimmed(a), trimmed(b));
    a.len().cmp(&b.len()).then_with(|| a.cmp(b))
}
fn subtract(a: &[u8], b: &[u8]) -> Vec<u8> {
    debug_assert!(!compare(a, b).is_lt());
    let mut result = a.to_vec();
    let mut borrow = 0i16;
    for (index, value) in result.iter_mut().rev().enumerate() {
        let other = b
            .len()
            .checked_sub(index + 1)
            .map_or(0, |i| i16::from(b[i]));
        let difference = i16::from(*value) - other - borrow;
        *value = difference.rem_euclid(256) as u8;
        borrow = i16::from(difference < 0);
    }
    trimmed(&result).to_vec()
}
fn add(a: &[u8], b: &[u8]) -> Vec<u8> {
    let mut result = vec![0; a.len().max(b.len()) + 1];
    let mut carry = 0u16;
    for (index, value) in result.iter_mut().rev().enumerate() {
        let left = a
            .len()
            .checked_sub(index + 1)
            .map_or(0, |i| u16::from(a[i]));
        let right = b
            .len()
            .checked_sub(index + 1)
            .map_or(0, |i| u16::from(b[i]));
        let sum = left + right + carry;
        *value = sum as u8;
        carry = sum >> 8;
    }
    trimmed(&result).to_vec()
}
fn remainder(value: &[u8], divisor: &[u8]) -> Vec<u8> {
    let mut current = Vec::new();
    for byte in value {
        for bit in (0..8).rev() {
            let mut carry = (byte >> bit) & 1;
            for value in current.iter_mut().rev() {
                let next = *value >> 7;
                *value = (*value << 1) | carry;
                carry = next;
            }
            if carry != 0 {
                current.insert(0, carry);
            } else if current.is_empty() && ((byte >> bit) & 1) != 0 {
                current.push(1);
            }
            if !compare(&current, divisor).is_lt() {
                current = subtract(&current, divisor);
            }
        }
    }
    current
}

/// Same rejection threshold and cursor consumption for nonnegative integers of
/// any width. Big-endian inputs may have leading zeroes; zero returns one byte.
pub fn sample_uniform_wide(
    reader: &mut dyn ByteReader,
    minimum: &[u8],
    maximum: &[u8],
) -> Result<Vec<u8>> {
    let (minimum, maximum) = (trimmed(minimum), trimmed(maximum));
    if compare(maximum, minimum).is_lt() {
        return Err(Error::InvalidInput("sample range is inverted"));
    }
    let difference = subtract(maximum, minimum);
    let width = add(&difference, &[1]);
    let byte_count = difference.len().max(1);
    let capacity = byte_count
        .checked_add(1)
        .ok_or(Error::LimitExceeded("sample width"))?;
    let mut space = Vec::new();
    space
        .try_reserve_exact(capacity)
        .map_err(|_| Error::LimitExceeded("sample width"))?;
    space.resize(capacity, 0);
    space[0] = 1;
    let limit = subtract(&space, &remainder(&space, &width));
    loop {
        let candidate = reader.read(byte_count)?;
        if candidate.len() != byte_count {
            return Err(Error::InvalidInput(
                "reader returned unexpected number of bytes",
            ));
        }
        if compare(&candidate, &limit).is_lt() {
            let result = add(minimum, &remainder(&candidate, &width));
            return Ok(if result.is_empty() { vec![0] } else { result });
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Reader {
        bytes: Vec<u8>,
        offset: usize,
    }
    impl ByteReader for Reader {
        fn read(&mut self, n: usize) -> Result<Vec<u8>> {
            let output = self
                .bytes
                .get(self.offset..self.offset + n)
                .unwrap_or_default()
                .to_vec();
            self.offset += n;
            Ok(output)
        }
    }
    #[test]
    fn arbitrary_minimum_and_width_preserve_rejection_cursor() {
        let minimum = [1, 0, 0, 0, 0, 0, 0, 0, 0, 0];
        let mut maximum = minimum;
        maximum[9] = 2;
        let mut reader = Reader {
            bytes: vec![255, 4, 5],
            offset: 0,
        };
        let mut expected = minimum;
        expected[9] = 1;
        assert_eq!(
            sample_uniform_wide(&mut reader, &minimum, &maximum).unwrap(),
            expected
        );
        assert_eq!(reader.offset, 2);
        // Full nine-byte range consumes nine bytes, including zero and maximum.
        let mut reader = Reader {
            bytes: vec![255; 9],
            offset: 0,
        };
        assert_eq!(
            sample_uniform_wide(&mut reader, &[0], &[255; 9]).unwrap(),
            vec![255; 9]
        );
        assert_eq!(reader.offset, 9);
    }
    #[test]
    fn bounded_ranges_agree_exhaustively_with_u64_sampler() {
        for maximum in 0u64..=256 {
            let width = maximum + 1;
            let n = if maximum < 256 { 1 } else { 2 };
            let space = 1u64 << (8 * n);
            for candidate in [0, 1, (space - space % width).saturating_sub(1)] {
                let bytes = candidate.to_be_bytes()[8 - n..].to_vec();
                let mut reader = Reader { bytes, offset: 0 };
                let value = sample_uniform_wide(&mut reader, &[0], &maximum.to_be_bytes()).unwrap();
                assert_eq!(
                    value.iter().fold(0u64, |v, b| (v << 8) | u64::from(*b)),
                    candidate % width
                );
            }
        }
    }
}
