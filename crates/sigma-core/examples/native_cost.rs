#[path = "../../../benchmarks/native/rust_client.rs"]
mod client;

fn main() -> std::process::ExitCode {
    client::main()
}
