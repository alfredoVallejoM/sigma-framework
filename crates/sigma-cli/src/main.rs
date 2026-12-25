fn main() -> std::process::ExitCode {
    sigma_cli::run(env!("CARGO_BIN_NAME"), std::env::args_os().skip(1))
}
