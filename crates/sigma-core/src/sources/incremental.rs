//! Prefix checkpoints retain state; finalization consumes it even on failure.

use std::sync::Arc;

use crate::{
    Context, Error, Result,
    backends::DeepBranchBackend,
    outputs::digest::{Digest, digest_from_evaluation},
    rounds::{
        control::{CancellationToken, check_cancellation},
        evaluate::{Evaluation, evaluate},
    },
};

use super::{IncrementalSpoolSource, SourcePolicy};

#[derive(Clone, Debug, Eq, PartialEq)]
pub struct Checkpoint {
    offset: u64,
    digest: Digest,
}

impl Checkpoint {
    pub fn new(offset: u64, digest: Digest) -> Self {
        Self { offset, digest }
    }
    pub fn offset(&self) -> u64 {
        self.offset
    }
    pub fn digest(&self) -> &Digest {
        &self.digest
    }
    pub fn provisional(&self) -> bool {
        true
    }
}

pub struct Hasher {
    context: Context,
    backend: Option<Arc<dyn DeepBranchBackend>>,
    source: IncrementalSpoolSource,
    finalized: bool,
    closed: bool,
}

impl Hasher {
    pub fn new(
        context: Context,
        backend: Option<Arc<dyn DeepBranchBackend>>,
        policy: SourcePolicy,
    ) -> Result<Self> {
        Ok(Self {
            context,
            backend,
            source: IncrementalSpoolSource::new(policy)?,
            finalized: false,
            closed: false,
        })
    }

    fn ensure_active(&self) -> Result<()> {
        if self.closed {
            return Err(Error::InvalidState("incremental Sigma is closed"));
        }
        if self.finalized {
            return Err(Error::InvalidState("incremental Sigma is finalized"));
        }
        self.source.current_length()?;
        Ok(())
    }

    pub fn context(&self) -> &Context {
        &self.context
    }
    pub fn offset(&self) -> Result<u64> {
        self.ensure_active()?;
        self.source.current_length()
    }
    pub fn rolled_to_disk(&self) -> Result<bool> {
        self.ensure_active()?;
        self.source.rolled_to_disk()
    }
    pub fn update(&mut self, data: &[u8]) -> Result<()> {
        self.ensure_active()?;
        self.source.update(data)
    }

    pub fn checkpoint_evaluation(
        &mut self,
        cancellation: Option<&CancellationToken>,
        retain_trace: bool,
    ) -> Result<(u64, Evaluation)> {
        self.ensure_active()?;
        check_cancellation(cancellation)?;
        let snapshot = self.source.snapshot()?;
        check_cancellation(cancellation)?;
        let evaluation = evaluate(
            &self.context,
            &snapshot,
            self.backend.as_deref(),
            cancellation,
            retain_trace,
        )?;
        check_cancellation(cancellation)?;
        Ok((self.source.current_length()?, evaluation))
    }

    pub fn checkpoint(&mut self, cancellation: Option<&CancellationToken>) -> Result<Checkpoint> {
        let (offset, evaluation) = self.checkpoint_evaluation(cancellation, false)?;
        Ok(Checkpoint::new(
            offset,
            digest_from_evaluation(&evaluation)?,
        ))
    }

    pub fn finalize_evaluation(
        &mut self,
        cancellation: Option<&CancellationToken>,
        retain_trace: bool,
    ) -> Result<Evaluation> {
        self.ensure_active()?;
        self.finalized = true;
        let result = (|| {
            self.source.finalize()?;
            evaluate(
                &self.context,
                &self.source,
                self.backend.as_deref(),
                cancellation,
                retain_trace,
            )
        })();
        self.source.close();
        let evaluation = result?;
        check_cancellation(cancellation)?;
        Ok(evaluation)
    }

    pub fn finalize(&mut self, cancellation: Option<&CancellationToken>) -> Result<Digest> {
        digest_from_evaluation(&self.finalize_evaluation(cancellation, false)?)
    }

    pub fn close(&mut self) {
        if !self.closed {
            self.source.close();
            self.closed = true;
        }
    }
}
