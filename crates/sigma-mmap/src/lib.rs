//! Private platform adapter: no caller-provided file is ever mapped.

use std::{
    fs::File,
    io::{self, Write},
};

use memmap2::{Mmap, MmapOptions};

/// An owned snapshot without a public pathname, descriptor or writable view.
pub struct PrivateSnapshot {
    view: Option<Mmap>,
    _file: File,
}

impl PrivateSnapshot {
    /// The callback can only borrow a bounded writer, never the underlying file.
    /// It must finish writing exactly `length` bytes before a map is created.
    pub fn capture<E, F>(length: u64, fill: F) -> Result<Self, E>
    where
        E: From<io::Error>,
        F: FnOnce(&mut dyn Write) -> Result<(), E>,
    {
        if length > isize::MAX as u64 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "snapshot is too large to map",
            )
            .into());
        }
        let mut file = tempfile::tempfile()?;
        let mut writer = BoundedWriter {
            file: &mut file,
            remaining: length,
        };
        fill(&mut writer)?;
        if writer.remaining != 0 {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "incomplete private snapshot",
            )
            .into());
        }
        file.flush()?;
        let view = if length == 0 {
            None
        } else {
            // SAFETY: this adapter created the anonymous temporary file and has
            // never exposed its handle/path or an owned writer. The callback's
            // sole mutable borrow has ended. Nothing writes or truncates this
            // file again. The immutable map is dropped before its owned file.
            Some(unsafe { MmapOptions::new().len(length as usize).map(&file)? })
        };
        Ok(Self { view, _file: file })
    }

    pub fn as_bytes(&self) -> &[u8] {
        self.view.as_deref().unwrap_or(&[])
    }
}

struct BoundedWriter<'a> {
    file: &'a mut File,
    remaining: u64,
}

impl Write for BoundedWriter<'_> {
    fn write(&mut self, data: &[u8]) -> io::Result<usize> {
        if data.len() as u64 > self.remaining {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "private snapshot grew",
            ));
        }
        let count = self.file.write(data)?;
        self.remaining -= count as u64;
        Ok(count)
    }

    fn flush(&mut self) -> io::Result<()> {
        self.file.flush()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn empty_and_exact_snapshots_are_owned_immutable_bytes() {
        let empty = PrivateSnapshot::capture::<io::Error, _>(0, |_| Ok(())).unwrap();
        assert!(empty.as_bytes().is_empty());
        let mut input = b"ab\0c".to_vec();
        let value =
            PrivateSnapshot::capture::<io::Error, _>(4, |writer| writer.write_all(&input)).unwrap();
        input.fill(0);
        assert_eq!(value.as_bytes(), b"ab\0c");
        assert_eq!(&value.as_bytes()[1..3], b"b\0");
    }

    #[test]
    fn incomplete_excessive_and_failed_capture_never_publish_a_map() {
        let short = PrivateSnapshot::capture::<io::Error, _>(4, |writer| writer.write_all(b"ab"));
        assert!(matches!(short, Err(error) if error.kind() == io::ErrorKind::UnexpectedEof));
        let long = PrivateSnapshot::capture::<io::Error, _>(1, |writer| writer.write_all(b"ab"));
        assert!(matches!(long, Err(error) if error.kind() == io::ErrorKind::InvalidData));
        let failed =
            PrivateSnapshot::capture::<io::Error, _>(1, |_| Err(io::Error::other("sentinel")));
        assert!(matches!(failed, Err(error) if error.to_string() == "sentinel"));
    }
}
