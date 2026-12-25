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
    Cancelled,
    InvalidState(&'static str),
}

impl fmt::Display for Error {
    fn fmt(&self, formatter: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidInput(message) => write!(formatter, "invalid input: {message}"),
            Self::Decode(message) => write!(formatter, "invalid encoding: {message}"),
            Self::LimitExceeded(message) => write!(formatter, "limit exceeded: {message}"),
            Self::Io(error) => write!(formatter, "I/O error: {error}"),
            Self::SourceChanged(message) => write!(formatter, "source changed: {message}"),
            Self::Cancelled => formatter.write_str("operation cancelled"),
            Self::InvalidState(message) => write!(formatter, "invalid state: {message}"),
        }
    }
}

impl std::error::Error for Error {
    fn source(&self) -> Option<&(dyn std::error::Error + 'static)> {
        match self {
            Self::Io(error) => Some(error),
            _ => None,
        }
    }
}

impl From<io::Error> for Error {
    fn from(error: io::Error) -> Self {
        Self::Io(error)
    }
}
