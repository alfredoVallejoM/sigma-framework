use sha2::{Digest, Sha256};
use std::{
    env, fs,
    path::{Path, PathBuf},
};

fn source_files(directory: &Path, files: &mut Vec<PathBuf>) {
    println!("cargo:rerun-if-changed={}", directory.display());
    for entry in fs::read_dir(directory).expect("read native source directory") {
        let entry = entry.expect("read native source entry");
        let kind = entry.file_type().expect("read native source type");
        if kind.is_dir() {
            source_files(&entry.path(), files);
        } else if kind.is_file() {
            files.push(entry.path());
        }
    }
}

fn field(hasher: &mut Sha256, value: &[u8]) {
    hasher.update((value.len() as u64).to_be_bytes());
    hasher.update(value);
}

fn main() {
    let manifest =
        PathBuf::from(env::var_os("CARGO_MANIFEST_DIR").expect("Cargo manifest directory"));
    let root = manifest.parent().unwrap().parent().unwrap();
    let mut files = [
        "Cargo.toml",
        "Cargo.lock",
        "rust-toolchain.toml",
        ".cargo/config.toml",
    ]
    .map(|name| root.join(name))
    .to_vec();
    for name in ["sigma-core", "sigma-mmap", "sigma-cli"] {
        let directory = root.join("crates").join(name);
        files.push(directory.join("Cargo.toml"));
        source_files(&directory.join("src"), &mut files);
    }
    files.push(manifest.join("build.rs"));
    files.push(manifest.join("examples/conformance.rs"));
    // The independent runner orders normalized path strings, not Path components.
    files.sort_by_cached_key(|path| {
        path.strip_prefix(root)
            .unwrap()
            .to_string_lossy()
            .replace('\\', "/")
    });
    let mut hash = Sha256::new();
    field(&mut hash, b"sigma-native-build-v1");
    for path in files {
        println!("cargo:rerun-if-changed={}", path.display());
        let relative = path
            .strip_prefix(root)
            .unwrap()
            .to_string_lossy()
            .replace('\\', "/");
        field(&mut hash, relative.as_bytes());
        field(&mut hash, &fs::read(path).expect("read native build input"));
    }
    for key in ["TARGET", "PROFILE"] {
        field(
            &mut hash,
            env::var(key).expect("Cargo build identity").as_bytes(),
        );
    }
    println!("cargo:rustc-env=SIGMA_BUILD_ID={:x}", hash.finalize());
}
