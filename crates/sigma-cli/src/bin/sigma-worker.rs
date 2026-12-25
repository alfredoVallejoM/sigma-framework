//! Private native process worker. Stdout is exclusively the versioned IPC stream.

fn main() -> std::process::ExitCode {
    if std::env::args_os().len() != 1 {
        return std::process::ExitCode::FAILURE;
    }
    match sigma_core::backends::ipc::run_worker_stdio() {
        Ok(()) => std::process::ExitCode::SUCCESS,
        Err(_) => std::process::ExitCode::FAILURE,
    }
}
