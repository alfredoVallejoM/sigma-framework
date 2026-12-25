//! File and borrowed-reader evaluation with operation-owned resources.

use std::{io::Read, path::Path};

use crate::{
    Error, Result,
    backends::DeepBranchBackend,
    outputs::digest::{Digest, digest_from_evaluation},
    rounds::{
        control::{CancellationToken, check_cancellation},
        evaluate::{Evaluation, evaluate},
    },
};

use super::{
    MmapFileSource, SourcePolicy, SpoolingStreamSource, StableFileSource,
    spool::private_file_snapshot,
};

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct FileOptions {
    pub use_mmap: bool,
    pub snapshot: bool,
}

impl Default for FileOptions {
    fn default() -> Self {
        Self {
            use_mmap: false,
            snapshot: true,
        }
    }
}

pub fn evaluate_file(
    context: &crate::Context,
    path: impl AsRef<Path>,
    options: FileOptions,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    check_cancellation(cancellation)?;
    let result = if options.snapshot {
        let stable = StableFileSource::new(path)?;
        let snapshot = private_file_snapshot(&stable, cancellation)?;
        check_cancellation(cancellation)?;
        if options.use_mmap {
            let mapped = MmapFileSource::from_source(&snapshot)?;
            evaluate(context, &mapped, backend, cancellation, retain_trace)
        } else {
            evaluate(context, &snapshot, backend, cancellation, retain_trace)
        }
    } else if options.use_mmap {
        let mapped = MmapFileSource::new(path)?;
        evaluate(context, &mapped, backend, cancellation, retain_trace)
    } else {
        let stable = StableFileSource::new(path)?;
        evaluate(context, &stable, backend, cancellation, retain_trace)
    }?;
    check_cancellation(cancellation)?;
    Ok(result)
}

pub fn digest_file(
    context: &crate::Context,
    path: impl AsRef<Path>,
    options: FileOptions,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
) -> Result<Digest> {
    digest_from_evaluation(&evaluate_file(
        context,
        path,
        options,
        backend,
        cancellation,
        false,
    )?)
}

pub fn evaluate_reader(
    context: &crate::Context,
    reader: &mut dyn Read,
    policy: SourcePolicy,
    backend: Option<&dyn DeepBranchBackend>,
    cancellation: Option<&CancellationToken>,
    retain_trace: bool,
) -> Result<Evaluation> {
    check_cancellation(cancellation)?;
    let mut reader = CancellableReader {
        reader,
        cancellation,
        observed_cancel: false,
    };
    let captured = SpoolingStreamSource::new(&mut reader, policy);
    if reader.observed_cancel {
        return Err(Error::Cancelled);
    }
    let source = captured?;
    let result = evaluate(context, &source, backend, cancellation, retain_trace)?;
    check_cancellation(cancellation)?;
    Ok(result)
}

struct CancellableReader<'a> {
    reader: &'a mut dyn Read,
    cancellation: Option<&'a CancellationToken>,
    observed_cancel: bool,
}

impl CancellableReader<'_> {
    fn check(&mut self) -> std::io::Result<()> {
        if check_cancellation(self.cancellation).is_err() {
            self.observed_cancel = true;
            return Err(std::io::Error::other("Sigma reader cancelled"));
        }
        Ok(())
    }
}

impl Read for CancellableReader<'_> {
    fn read(&mut self, data: &mut [u8]) -> std::io::Result<usize> {
        self.check()?;
        // An I/O error keeps precedence over cancellation that races with a
        // failing user read, matching Python's before/read/after sequence.
        let count = self.reader.read(data)?;
        self.check()?;
        Ok(count)
    }
}
