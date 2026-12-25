//! The fixed Sigma primitive registry, provided by RustCrypto.

use blake2::Blake2b512;
use sha2::{Digest, Sha512};
use sha3::{
    Sha3_512, Shake256,
    digest::{ExtendableOutput, Update, XofReader},
};

use crate::{
    Error, Result,
    instrumentation::{CaptureBuffer, record_primitive_call, record_provider_call},
    spec::{
        ids::{ALGORITHM_OUTPUT_SIZE, AlgorithmId, DomainId},
        transcript::TranscriptSink,
    },
};

pub const MAX_SHAKE_READER_BYTES: usize = 1 << 20;

pub fn domain_tag(domain: DomainId) -> [u8; 10] {
    let mut tag = *b"SIGMA3DS\0\0";
    tag[8..].copy_from_slice(&u16::from(domain).to_be_bytes());
    tag
}

#[derive(Clone)]
enum HashState {
    Sha512(Sha512),
    Sha3(Sha3_512),
    Blake2(Blake2b512),
    Shake(Shake256),
}

impl HashState {
    fn new(algorithm: AlgorithmId) -> Self {
        match algorithm {
            AlgorithmId::Sha512 => Self::Sha512(Sha512::new()),
            AlgorithmId::Sha3_512 => Self::Sha3(Sha3_512::new()),
            AlgorithmId::Blake2b512 => Self::Blake2(Blake2b512::new()),
            AlgorithmId::Shake256_512 => Self::Shake(Shake256::default()),
        }
    }

    fn update(&mut self, data: &[u8]) {
        match self {
            Self::Sha512(hash) => Update::update(hash, data),
            Self::Sha3(hash) => Update::update(hash, data),
            Self::Blake2(hash) => Update::update(hash, data),
            Self::Shake(hash) => Update::update(hash, data),
        }
    }

    fn digest(self) -> [u8; ALGORITHM_OUTPUT_SIZE] {
        match self {
            Self::Sha512(hash) => hash.finalize().into(),
            Self::Sha3(hash) => hash.finalize().into(),
            Self::Blake2(hash) => hash.finalize().into(),
            Self::Shake(hash) => {
                let mut output = [0; ALGORITHM_OUTPUT_SIZE];
                hash.finalize_xof().read(&mut output);
                output
            }
        }
    }
}

/// A raw provider snapshot for the original Python `_new_hash` factory.
///
/// This adapter has no Sigma domain or prefix. Like the original factory, its
/// work is outside both the logical and physical ledgers of Sigma operations;
/// assigning an artificial DomainId would misattribute raw provider work.
/// Only the incremental provider state is retained, never its input transcript.
#[doc(hidden)]
#[derive(Clone)]
pub struct RawHashAdapter {
    algorithm: AlgorithmId,
    hash: HashState,
}

impl RawHashAdapter {
    pub fn new(algorithm: AlgorithmId) -> Self {
        Self {
            algorithm,
            hash: HashState::new(algorithm),
        }
    }

    pub fn update(&mut self, data: &[u8]) {
        self.hash.update(data);
    }

    /// Return a snapshot without finalizing or advancing this provider.
    pub fn digest(&self, length: usize) -> Result<Vec<u8>> {
        if self.algorithm != AlgorithmId::Shake256_512 {
            if length != ALGORITHM_OUTPUT_SIZE {
                return Err(Error::InvalidInput(
                    "fixed hash output must contain 64 bytes",
                ));
            }
            return Ok(self.hash.clone().digest().to_vec());
        }
        let mut output = Vec::new();
        output
            .try_reserve_exact(length)
            .map_err(|_| Error::LimitExceeded("raw SHAKE output allocation"))?;
        output.resize(length, 0);
        let HashState::Shake(hash) = self.hash.clone() else {
            unreachable!("raw provider algorithm matches its state");
        };
        hash.finalize_xof().read(&mut output);
        Ok(output)
    }
}

pub struct HashAccumulator {
    algorithm: AlgorithmId,
    domain: DomainId,
    hash: Option<HashState>,
    input_bytes: u64,
    capture: Option<CaptureBuffer>,
}

impl HashAccumulator {
    pub fn new(algorithm: AlgorithmId, domain: DomainId) -> Result<Self> {
        let mut hash = HashState::new(algorithm);
        let prefix = domain_tag(domain);
        let capture = CaptureBuffer::new(&prefix)?;
        hash.update(&prefix);
        Ok(Self {
            algorithm,
            domain,
            hash: Some(hash),
            input_bytes: prefix.len() as u64,
            capture,
        })
    }

    pub fn update(&mut self, data: &[u8]) -> Result<()> {
        let hash = self
            .hash
            .as_mut()
            .ok_or(Error::InvalidState("hash accumulator is finalized"))?;
        let next = self
            .input_bytes
            .checked_add(data.len() as u64)
            .ok_or(Error::LimitExceeded("primitive input length overflow"))?;
        if let Some(capture) = self.capture.as_mut() {
            capture.extend(data)?;
        }
        hash.update(data);
        self.input_bytes = next;
        Ok(())
    }

    pub fn digest(&mut self) -> Result<[u8; ALGORITHM_OUTPUT_SIZE]> {
        let hash = self
            .hash
            .take()
            .ok_or(Error::InvalidState("hash accumulator is finalized"))?;
        let output = hash.digest();
        record_provider_call(
            self.algorithm,
            self.domain,
            self.input_bytes,
            ALGORITHM_OUTPUT_SIZE as u64,
        )?;
        record_primitive_call(
            self.algorithm,
            self.domain,
            self.input_bytes,
            ALGORITHM_OUTPUT_SIZE as u64,
        )?;
        if let Some(capture) = self.capture.take() {
            capture.record(self.algorithm)?;
        }
        Ok(output)
    }
}

impl TranscriptSink for HashAccumulator {
    fn update(&mut self, data: &[u8]) -> Result<()> {
        self.update(data)
    }
}

pub fn hash_bytes(
    algorithm: AlgorithmId,
    domain: DomainId,
    data: &[u8],
) -> Result<[u8; ALGORITHM_OUTPUT_SIZE]> {
    let mut accumulator = HashAccumulator::new(algorithm, domain)?;
    accumulator.update(data)?;
    accumulator.digest()
}

pub struct ShakeReader {
    domain: DomainId,
    shake: Shake256,
    input_bytes: u64,
    capture: Option<CaptureBuffer>,
    output: Vec<u8>,
    offset: usize,
    failed: bool,
}

impl ShakeReader {
    pub fn new(domain: DomainId, seed: &[u8]) -> Result<Self> {
        let prefix = domain_tag(domain);
        let mut capture = CaptureBuffer::new(&prefix)?;
        if let Some(buffer) = capture.as_mut() {
            buffer.extend(seed)?;
        }
        let input_bytes = (seed.len() as u64)
            .checked_add(prefix.len() as u64)
            .ok_or(Error::LimitExceeded("primitive input length overflow"))?;
        let mut shake = Shake256::default();
        shake.update(&prefix);
        shake.update(seed);
        Ok(Self {
            domain,
            shake,
            input_bytes,
            capture,
            output: Vec::new(),
            offset: 0,
            failed: false,
        })
    }

    pub fn read(&mut self, length: usize) -> Result<Vec<u8>> {
        if self.failed {
            return Err(Error::InvalidState("SHAKE reader is invalid"));
        }
        if length > MAX_SHAKE_READER_BYTES {
            return Err(Error::InvalidInput("length is out of range"));
        }
        let end = self
            .offset
            .checked_add(length)
            .filter(|end| *end <= MAX_SHAKE_READER_BYTES)
            .ok_or(Error::LimitExceeded(
                "total SHAKE reader output exceeds limit",
            ))?;
        if end > self.output.len() {
            self.failed = true;
            let produced = end
                .next_power_of_two()
                .clamp(ALGORITHM_OUTPUT_SIZE, MAX_SHAKE_READER_BYTES);
            self.output.resize(produced, 0);
            self.shake.clone().finalize_xof().read(&mut self.output);
            record_provider_call(
                AlgorithmId::Shake256_512,
                self.domain,
                self.input_bytes,
                produced as u64,
            )?;
            record_primitive_call(
                AlgorithmId::Shake256_512,
                self.domain,
                self.input_bytes,
                produced as u64,
            )?;
            if let Some(capture) = self.capture.as_ref() {
                capture.record_clone(AlgorithmId::Shake256_512)?;
            }
            self.failed = false;
        }
        let output = self.output[self.offset..end].to_vec();
        self.offset = end;
        Ok(output)
    }

    pub fn buffered_bytes(&self) -> usize {
        self.output.len()
    }
}
