# FFI options and external branch execution

Status: implementation prepared outside the active workspace checkpoint. No FFI
acceptance, distribution or cross-platform success is claimed.

`Options` owns a logical source policy, backend selection, observation flags and
explicit capture quota. Setters validate before replacing the previous value.
Clones retain custom callbacks through an `Arc`, without making their user state
Send or Sync. `Hasher` ownership therefore survives freeing the original options;
the client still owns the callback and its user storage for their documented
lifetime. Limits that depend on the concrete source remain checked at use.

`CallbackBackend` invokes the foreign function synchronously on the operation's
calling thread. Its `Tasks` batch exists only during that call. Every submission
must name one requested position exactly once and contain 64 bytes. Invalid
submissions poison the whole batch even if the callback ignores the returned
status. An export that rejects a pointer or numeric range before reading the
submitted buffer must call `Tasks::invalidate` as well. Query/short-buffer results
from task_get are ordinary buffer operations and do not submit a response.

A nonzero callback status produces `Error::Callback`; the language binding keeps
the originating exception itself. Missing, duplicate, malformed and incorrect
responses are backend failures. The safe core recomputes all values because the
callback is an external backend. No callback/user registry or internal lock is
used, and user state is never sent to native worker processes. Unwinding through
the C callback is outside the ABI contract.

The worker resolver is isolated in `worker_path.rs`. On Linux it calls `dladdr`
with a private data address in the FFI image. The loader identifies the containing
image, so a dynamic library resolves its own directory and a linked static library
resolves the executable that contains it. A data address avoids the function PLT
ambiguity documented by the Linux interface. The filename is copied as native
Unix bytes and canonicalized; the worker is its `sigma-worker` sibling.
See [Linux dladdr](https://man7.org/linux/man-pages/man3/dladdr.3.html).

There is no PATH search, Python worker or serial fallback. Absolute module paths
are the initially supported configuration. A relative loader filename is rejected
explicitly rather than resolved against a possibly changed current directory.
The packaged Python binding must load its library by an absolute controlled path.
Linux static/dynamic clients must be exercised from a different working directory
before this resolver is accepted. Fully static OS images without working loader
introspection and relative invocation/loading remain unaccredited configurations.

macOS and Windows process resolution currently return UNSUPPORTED. Their primary
interfaces are [dyld dladdr](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man3/dladdr.3.html)
and [GetModuleHandleExW with FROM_ADDRESS](https://learn.microsoft.com/en-us/windows/win32/api/libloaderapi/nf-libloaderapi-getmodulehandleexw)
followed by [GetModuleFileNameW](https://learn.microsoft.com/en-us/windows/win32/api/libloaderapi/nf-libloaderapi-getmodulefilenamew).
Those branches need native builds and lifecycle tests before advertising the
process capability on their platforms.
