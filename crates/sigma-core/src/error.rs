use std::{fmt, io};

pub type Result<T> = std::result::Result<T, Error>;

#[derive(Debug)]
#[non_exhaustive]
pub enum Error {
    InvalidInput(&'static str),
    Decode(&'static str),
    LimitExceeded(&'static str),
    Io(io::Error),
    SourceChanged(&'static str),
    SourceClosed(&'static str),
    Cancelled,
    InvalidState(&'static str),
    Backend(Box<Error>),
    Callback(&'static str),
}

impl fmt::Display for Error {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidInput(message) => write!(formatter, "invalid input: {message}"),
            Self::Decode(message) => write!(formatter, "invalid encoding: {message}"),
            Self::LimitExceeded(message) => write!(formatter, "limit exceeded: {message}"),
            Self::Io(error) => write!(formatter, "I/O error: {error}"),
            Self::SourceChanged(message) => write!(formatter, "source changed: {message}"),
            Self::SourceClosed(message) => write!(formatter, "source closed: {message}"),
            Self::Cancelled => formatter.write_str("operation cancelled"),
            Self::InvalidState(message) => write!(formatter, "invalid state: {message}"),
            Self::Backend(error) => write!(formatter, "backend execution failed: {error}"),
            Self::Callback(message) => write!(formatter, "callback failed: {message}"),
        }
    }
}

impl std::error::Error for Error {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(error) => Some(error),
            Self::Backend(error) => Some(error.as_ref()),
            _ => None,
        }
    }
}

pub(crate) fn backend_error(error: Error) -> Error {
    match error {
        Error::Cancelled | Error::LimitExceeded(_) | Error::Backend(_) | Error::Callback(_) => {
            error
        }
        other => Error::Backend(Box::new(other)),
    }
}

impl From<io::Error> for Error {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}
