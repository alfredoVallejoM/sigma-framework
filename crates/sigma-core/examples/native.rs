//! Run with cargo run --release -p sigma-core --example native
use sigma_core::{
    Context, Digest, Hasher, Result, Suite, hash_bytes, sources::SourcePolicy, verify_bytes,
};

fn main() -> Result<()> {
    let context = Context::for_suite(Suite::DeepVector, b"salt", b"challenge", b"document")?;
    let message = b"first block\0second block";
    let digest = hash_bytes(&context, message, None, None)?;
    let wire = digest.to_bytes()?;
    let restored = Digest::from_bytes(&wire)?;
    assert!(verify_bytes(message, &restored, &context)?);

    let mut hasher = Hasher::new(context, None, SourcePolicy::default())?;
    for chunk in message.chunks(8) {
        hasher.update(chunk)?;
    }
    let snapshot = hasher.checkpoint(None)?;
    assert!(snapshot.provisional());
    assert_eq!(snapshot.offset(), message.len() as u64);
    assert_eq!(snapshot.digest().to_bytes()?, wire);
    assert_eq!(hasher.finalize(None)?.to_bytes()?, wire);
    println!(
        "Sigma-DeepVector verified ({} bytes of evidence)",
        wire.len()
    );
    Ok(())
}
