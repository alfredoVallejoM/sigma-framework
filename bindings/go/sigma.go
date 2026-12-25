// Package sigma owns handles of the installed Sigma C ABI. It has no fallback.
package sigma

/*
#cgo LDFLAGS: -lsigma
#include <sigma.h>
*/
import "C"

import (
	"fmt"
	"runtime"
	"sync"
	"unsafe"
)

type Status int32

const (
	OK Status = iota
	Argument
	Decode
	Limit
	IO
	Changed
	State
	Cancelled
	Backend
	Buffer
	Unsupported
	Callback
	Internal
	Range
)

func (s Status) Error() string { return fmt.Sprintf("Sigma ABI status %d", s) }
func check(s C.sigma_status) error {
	if s == 0 {
		return nil
	}
	return Status(s)
}
func ABI() uint32          { return uint32(C.sigma_v1_abi()) }
func Capabilities() uint64 { return uint64(C.sigma_v1_capabilities()) }
func requireABI() error {
	if ABI()>>16 != 1 {
		return fmt.Errorf("incompatible Sigma ABI major")
	}
	return nil
}

type Suite uint16

const (
	Wide       Suite = 0x0321
	Deep       Suite = 0x0323
	DeepVector Suite = 0x0324
)
const (
	Default uint32 = iota
	Serial
	Threads
	Processes
)
const (
	Trace   uint32 = 1
	Counts  uint32 = 2
	Capture uint32 = 4
	Audit   uint32 = 8
)
const (
	Snapshot    uint32 = 1
	Mmap        uint32 = 2
	PathUnix    uint32 = 1
	PathWin16LE uint32 = 2
)
const (
	Digest   uint32 = 1
	Explicit uint32 = 2
)
const (
	Wire uint32 = iota + 1
	ContextWire
	Header
	Window
	Binding
	History
	StateBytes
	InitPlan
	Plan
	Branch
	AuditWire
	OracleInput
	Parameters
	SourceID
)
const (
	CapMmap    uint64 = 1
	CapProcess uint64 = 2
	CapThread  uint64 = 4
	CapCapture uint64 = 8
	CapCustom  uint64 = 16
)

// Copies share an owner; each call borrows it until all C access has finished.
type handle struct {
	mu      sync.Mutex
	p       unsafe.Pointer
	users   int
	closing chan struct{}
	idle    *sync.Cond
}

func (h *handle) acquire(request bool) (unsafe.Pointer, func(), error) {
	if h == nil {
		return nil, nil, State
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	// A pending close must still allow cancellation of existing token users.
	if h.p == nil || h.closing != nil && (!request || h.users == 0) {
		return nil, nil, State
	}
	h.users++
	return h.p, h.release, nil
}
func (h *handle) release() {
	h.mu.Lock()
	h.users--
	if h.users == 0 && h.idle != nil {
		h.idle.Broadcast()
	}
	h.mu.Unlock()
}
func (h *handle) close(free func(unsafe.Pointer)) {
	if h == nil {
		return
	}
	h.mu.Lock()
	if h.closing != nil {
		done := h.closing
		h.mu.Unlock()
		<-done
		return
	}
	done := make(chan struct{})
	h.closing = done
	if h.users != 0 {
		h.idle = sync.NewCond(&h.mu)
		for h.users != 0 {
			h.idle.Wait()
		}
	}
	p := h.p
	h.p = nil
	h.mu.Unlock()
	if p != nil {
		free(p)
	}
	close(done)
}
func bytePointer(b []byte) *C.uint8_t {
	if len(b) == 0 {
		return nil
	}
	return (*C.uint8_t)(unsafe.Pointer(&b[0]))
}
func checkedSize(n C.size_t) (int, error) {
	if uint64(n) > uint64(^uint(0)>>1) {
		return 0, Range
	}
	return int(n), nil
}
func copyBytes(copy func(*C.uint8_t, C.size_t, *C.size_t) C.sigma_status) ([]byte, error) {
	var n C.size_t
	if err := check(copy(nil, 0, &n)); err != nil {
		return nil, err
	}
	size, err := checkedSize(n)
	if err != nil {
		return nil, err
	}
	bytes := make([]byte, size)
	if size != 0 {
		needed := n
		err = check(copy(bytePointer(bytes), n, &needed))
		runtime.KeepAlive(bytes)
		if err != nil {
			return nil, err
		}
		if needed != n {
			return nil, fmt.Errorf("Sigma immutable copy length changed")
		}
	}
	return bytes, nil
}
func Version() ([]byte, error) {
	return copyBytes(func(p *C.uint8_t, cap C.size_t, n *C.size_t) C.sigma_status { return C.sigma_v1_version(p, cap, n) })
}

type Context struct{ h *handle }

func NewContext(suite Suite, salt, challenge, app []byte) (*Context, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_context
	err := check(C.sigma_v1_context_new(C.uint16_t(suite), bytePointer(salt), C.size_t(len(salt)), bytePointer(challenge), C.size_t(len(challenge)), bytePointer(app), C.size_t(len(app)), &p))
	runtime.KeepAlive(salt)
	runtime.KeepAlive(challenge)
	runtime.KeepAlive(app)
	if err != nil {
		return nil, err
	}
	return &Context{&handle{p: unsafe.Pointer(p)}}, nil
}
func ParseContext(wire []byte) (*Context, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_context
	err := check(C.sigma_v1_context_parse(bytePointer(wire), C.size_t(len(wire)), &p))
	runtime.KeepAlive(wire)
	if err != nil {
		return nil, err
	}
	return &Context{&handle{p: unsafe.Pointer(p)}}, nil
}
func (c *Context) pointer() (*C.sigma_context, func(), error) {
	if c == nil {
		return nil, nil, State
	}
	p, release, err := c.h.acquire(false)
	return (*C.sigma_context)(p), release, err
}
func (c *Context) Bytes() ([]byte, error) {
	p, pRelease, err := c.pointer()
	if err != nil {
		return nil, err
	}
	defer pRelease()
	return copyBytes(func(dst *C.uint8_t, cap C.size_t, n *C.size_t) C.sigma_status {
		return C.sigma_v1_context_copy(p, dst, cap, n)
	})
}
func (c *Context) Close() {
	if c != nil {
		c.h.close(func(p unsafe.Pointer) { C.sigma_v1_context_free((*C.sigma_context)(p)) })
	}
}

type Options struct{ h *handle }

func NewOptions() (*Options, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_options
	if err := check(C.sigma_v1_options_new(&p)); err != nil {
		return nil, err
	}
	return &Options{&handle{p: unsafe.Pointer(p)}}, nil
}
func optionsPointer(o *Options) (*C.sigma_options, func(), error) {
	if o == nil {
		return nil, func() {}, nil
	}
	p, release, err := o.h.acquire(false)
	return (*C.sigma_options)(p), release, err
}
func (o *Options) Limits(ram, spool uint64, readSize uint) error {
	if o == nil {
		return State
	}
	p, pRelease, err := optionsPointer(o)
	if err != nil {
		return err
	}
	defer pRelease()
	return check(C.sigma_v1_options_limits(p, C.uint64_t(ram), C.uint64_t(spool), C.size_t(readSize)))
}
func (o *Options) Backend(kind, workers uint32) error {
	if o == nil {
		return State
	}
	p, pRelease, err := optionsPointer(o)
	if err != nil {
		return err
	}
	defer pRelease()
	return check(C.sigma_v1_options_backend(p, C.uint32_t(kind), C.uint32_t(workers)))
}

// CustomNative borrows a C function address and C-owned user data through all
// inherited hashers. It does not accept a Go function or retain a Go pointer.
func (o *Options) CustomNative(run, user unsafe.Pointer) error {
	if o == nil {
		return State
	}
	p, pRelease, err := optionsPointer(o)
	if err != nil {
		return err
	}
	defer pRelease()
	return check(C.sigma_v1_options_custom(p, C.sigma_run_fn(run), user))
}
func (o *Options) Observe(flags uint32, captureLimit uint64) error {
	if o == nil {
		return State
	}
	p, pRelease, err := optionsPointer(o)
	if err != nil {
		return err
	}
	defer pRelease()
	return check(C.sigma_v1_options_observe(p, C.uint32_t(flags), C.uint64_t(captureLimit)))
}
func (o *Options) Close() {
	if o != nil {
		o.h.close(func(p unsafe.Pointer) { C.sigma_v1_options_free((*C.sigma_options)(p)) })
	}
}

type Cancellation struct{ h *handle }

func NewCancellation() (*Cancellation, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_cancel
	if err := check(C.sigma_v1_cancel_new(&p)); err != nil {
		return nil, err
	}
	return &Cancellation{&handle{p: unsafe.Pointer(p)}}, nil
}
func cancellationPointer(c *Cancellation) (*C.sigma_cancel, func(), error) {
	if c == nil {
		return nil, func() {}, nil
	}
	p, release, err := c.h.acquire(false)
	return (*C.sigma_cancel)(p), release, err
}
func (c *Cancellation) Request() error {
	if c == nil {
		return State
	}
	raw, release, err := c.h.acquire(true)
	if err != nil {
		return err
	}
	defer release()
	C.sigma_v1_cancel_request((*C.sigma_cancel)(raw))
	return nil
}
func (c *Cancellation) Close() {
	if c != nil {
		c.h.close(func(p unsafe.Pointer) { C.sigma_v1_cancel_free((*C.sigma_cancel)(p)) })
	}
}

type Source struct{ h *handle }

func BytesSource(bytes []byte) (*Source, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_source
	err := check(C.sigma_v1_source_bytes(bytePointer(bytes), C.size_t(len(bytes)), &p))
	runtime.KeepAlive(bytes)
	if err != nil {
		return nil, err
	}
	return &Source{&handle{p: unsafe.Pointer(p)}}, nil
}

// FileSource copies native path bytes; pass UTF-16LE units on Windows.
func FileSource(encoding uint32, path []byte, flags uint32) (*Source, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_source
	err := check(C.sigma_v1_source_file(C.uint32_t(encoding), bytePointer(path), C.size_t(len(path)), C.uint32_t(flags), &p))
	runtime.KeepAlive(path)
	if err != nil {
		return nil, err
	}
	return &Source{&handle{p: unsafe.Pointer(p)}}, nil
}

// ReaderNative borrows C callback/user addresses. Go-owned state must not be
// passed as user; an external cgo bridge may instead use runtime/cgo.Handle.
func ReaderNative(read, user unsafe.Pointer) (*Source, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_source
	if err := check(C.sigma_v1_source_reader(C.sigma_read_fn(read), user, &p)); err != nil {
		return nil, err
	}
	return &Source{&handle{p: unsafe.Pointer(p)}}, nil
}
func ReplayNative(length uint64, read, reset, user unsafe.Pointer) (*Source, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_source
	if err := check(C.sigma_v1_source_replay(C.uint64_t(length), C.sigma_read_fn(read), C.sigma_reset_fn(reset), user, &p)); err != nil {
		return nil, err
	}
	return &Source{&handle{p: unsafe.Pointer(p)}}, nil
}
func (s *Source) pointer() (*C.sigma_source, func(), error) {
	if s == nil {
		return nil, nil, State
	}
	p, release, err := s.h.acquire(false)
	return (*C.sigma_source)(p), release, err
}
func (s *Source) Close() {
	if s != nil {
		s.h.close(func(p unsafe.Pointer) { C.sigma_v1_source_free((*C.sigma_source)(p)) })
	}
}

type Result struct{ h *handle }

func result(p *C.sigma_result, status C.sigma_status) (*Result, error) {
	if err := check(status); err != nil {
		return nil, err
	}
	return &Result{&handle{p: unsafe.Pointer(p)}}, nil
}
func (r *Result) pointer() (*C.sigma_result, func(), error) {
	if r == nil {
		return nil, nil, State
	}
	p, release, err := r.h.acquire(false)
	return (*C.sigma_result)(p), release, err
}
func HashBytes(context *Context, bytes []byte, options *Options, cancel *Cancellation) (*Result, error) {
	c, cRelease, err := context.pointer()
	if err != nil {
		return nil, err
	}
	defer cRelease()
	o, oRelease, err := optionsPointer(options)
	if err != nil {
		return nil, err
	}
	defer oRelease()
	token, tokenRelease, err := cancellationPointer(cancel)
	if err != nil {
		return nil, err
	}
	defer tokenRelease()
	var p *C.sigma_result
	status := C.sigma_v1_hash_bytes(c, bytePointer(bytes), C.size_t(len(bytes)), o, token, &p)
	runtime.KeepAlive(bytes)
	return result(p, status)
}
func Evaluate(context *Context, source *Source, options *Options, cancel *Cancellation) (*Result, error) {
	c, cRelease, err := context.pointer()
	if err != nil {
		return nil, err
	}
	defer cRelease()
	s, sRelease, err := source.pointer()
	if err != nil {
		return nil, err
	}
	defer sRelease()
	o, oRelease, err := optionsPointer(options)
	if err != nil {
		return nil, err
	}
	defer oRelease()
	token, tokenRelease, err := cancellationPointer(cancel)
	if err != nil {
		return nil, err
	}
	defer tokenRelease()
	var p *C.sigma_result
	status := C.sigma_v1_evaluate(c, s, o, token, &p)
	return result(p, status)
}
func Inspect(kind uint32, wire []byte) (*Result, error) {
	if err := requireABI(); err != nil {
		return nil, err
	}
	var p *C.sigma_result
	status := C.sigma_v1_inspect(C.uint32_t(kind), bytePointer(wire), C.size_t(len(wire)), &p)
	runtime.KeepAlive(wire)
	return result(p, status)
}
func Verify(context *Context, source *Source, kind uint32, wire []byte, cancel *Cancellation) (bool, error) {
	c, cRelease, err := context.pointer()
	if err != nil {
		return false, err
	}
	defer cRelease()
	s, sRelease, err := source.pointer()
	if err != nil {
		return false, err
	}
	defer sRelease()
	token, tokenRelease, err := cancellationPointer(cancel)
	if err != nil {
		return false, err
	}
	defer tokenRelease()
	var matched C.uint8_t
	err = check(C.sigma_v1_verify(c, s, C.uint32_t(kind), bytePointer(wire), C.size_t(len(wire)), token, &matched))
	runtime.KeepAlive(wire)
	return err == nil && matched != 0, err
}
func (r *Result) VerifyPrepared(wire []byte) (bool, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return false, err
	}
	defer pRelease()
	var matched C.uint8_t
	err = check(C.sigma_v1_verify_prepared(p, bytePointer(wire), C.size_t(len(wire)), &matched))
	runtime.KeepAlive(wire)
	return err == nil && matched != 0, err
}
func (r *Result) ValidateTrace() error {
	p, pRelease, err := r.pointer()
	if err != nil {
		return err
	}
	defer pRelease()
	return check(C.sigma_v1_validate_trace(p))
}

type ResultInfo struct {
	Suite                                 Suite
	TargetRound, StateCount, MessageBytes uint64
	Flags                                 uint32
}

func (r *Result) Info() (ResultInfo, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return ResultInfo{}, err
	}
	defer pRelease()
	var suite C.uint16_t
	var t, k, n C.uint64_t
	var flags C.uint32_t
	err = check(C.sigma_v1_result_info(p, &suite, &t, &k, &n, &flags))
	if err != nil {
		return ResultInfo{}, err
	}
	return ResultInfo{Suite(suite), uint64(t), uint64(k), uint64(n), uint32(flags)}, nil
}
func (r *Result) Field(field uint32, index uint64, branch uint32) ([]byte, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return nil, err
	}
	defer pRelease()
	return copyBytes(func(dst *C.uint8_t, cap C.size_t, n *C.size_t) C.sigma_status {
		return C.sigma_v1_result_copy(p, C.uint32_t(field), C.uint64_t(index), C.uint32_t(branch), dst, cap, n)
	})
}

type Count struct {
	Algorithm, Domain              uint16
	Calls, InputBytes, OutputBytes uint64
}

func (r *Result) CountsLen() (int, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return 0, err
	}
	defer pRelease()
	var n C.size_t
	if err = check(C.sigma_v1_counts_len(p, &n)); err != nil {
		return 0, err
	}
	return checkedSize(n)
}
func (r *Result) Count(index uint) (Count, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return Count{}, err
	}
	defer pRelease()
	var alg, domain C.uint16_t
	var calls, in, out C.uint64_t
	err = check(C.sigma_v1_counts_get(p, C.size_t(index), &alg, &domain, &calls, &in, &out))
	if err != nil {
		return Count{}, err
	}
	return Count{uint16(alg), uint16(domain), uint64(calls), uint64(in), uint64(out)}, nil
}
func (r *Result) CaptureLen() (int, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return 0, err
	}
	defer pRelease()
	var n C.size_t
	if err = check(C.sigma_v1_capture_len(p, &n)); err != nil {
		return 0, err
	}
	return checkedSize(n)
}
func (r *Result) CaptureAlgorithm(index uint) (uint16, error) {
	p, pRelease, err := r.pointer()
	if err != nil {
		return 0, err
	}
	defer pRelease()
	var alg C.uint16_t
	err = check(C.sigma_v1_capture_algorithm(p, C.size_t(index), &alg))
	return uint16(alg), err
}
func (r *Result) Close() {
	if r != nil {
		r.h.close(func(p unsafe.Pointer) { C.sigma_v1_result_free((*C.sigma_result)(p)) })
	}
}

type Hasher struct{ h *handle }

func NewHasher(context *Context, options *Options) (*Hasher, error) {
	c, cRelease, err := context.pointer()
	if err != nil {
		return nil, err
	}
	defer cRelease()
	o, oRelease, err := optionsPointer(options)
	if err != nil {
		return nil, err
	}
	defer oRelease()
	var p *C.sigma_hasher
	if err = check(C.sigma_v1_hasher_new(c, o, &p)); err != nil {
		return nil, err
	}
	return &Hasher{&handle{p: unsafe.Pointer(p)}}, nil
}
func (h *Hasher) pointer() (*C.sigma_hasher, func(), error) {
	if h == nil {
		return nil, nil, State
	}
	p, release, err := h.h.acquire(false)
	return (*C.sigma_hasher)(p), release, err
}
func (h *Hasher) Update(bytes []byte) error {
	p, pRelease, err := h.pointer()
	if err != nil {
		return err
	}
	defer pRelease()
	err = check(C.sigma_v1_hasher_update(p, bytePointer(bytes), C.size_t(len(bytes))))
	runtime.KeepAlive(bytes)
	return err
}

type HasherInfo struct {
	Offset uint64
	Rolled bool
}

func (h *Hasher) Info() (HasherInfo, error) {
	p, pRelease, err := h.pointer()
	if err != nil {
		return HasherInfo{}, err
	}
	defer pRelease()
	var offset C.uint64_t
	var rolled C.uint8_t
	err = check(C.sigma_v1_hasher_info(p, &offset, &rolled))
	if err != nil {
		return HasherInfo{}, err
	}
	return HasherInfo{uint64(offset), rolled != 0}, nil
}

type Checkpoint struct {
	Offset      uint64
	Provisional bool
	Result      *Result
}

func (h *Hasher) Checkpoint(cancel *Cancellation) (Checkpoint, error) {
	p, pRelease, err := h.pointer()
	if err != nil {
		return Checkpoint{}, err
	}
	defer pRelease()
	token, tokenRelease, err := cancellationPointer(cancel)
	if err != nil {
		return Checkpoint{}, err
	}
	defer tokenRelease()
	var offset C.uint64_t
	var provisional C.uint8_t
	var out *C.sigma_result
	status := C.sigma_v1_hasher_checkpoint(p, token, &offset, &provisional, &out)
	r, err := result(out, status)
	if err != nil {
		return Checkpoint{}, err
	}
	return Checkpoint{uint64(offset), provisional != 0, r}, nil
}
func (h *Hasher) Finalize(cancel *Cancellation) (*Result, error) {
	p, pRelease, err := h.pointer()
	if err != nil {
		return nil, err
	}
	defer pRelease()
	token, tokenRelease, err := cancellationPointer(cancel)
	if err != nil {
		return nil, err
	}
	defer tokenRelease()
	var out *C.sigma_result
	status := C.sigma_v1_hasher_finalize(p, token, &out)
	return result(out, status)
}
func (h *Hasher) Close() {
	if h != nil {
		h.h.close(func(p unsafe.Pointer) { C.sigma_v1_hasher_free((*C.sigma_hasher)(p)) })
	}
}

// Tasks is borrowed only in the callback's thread and lifetime, never owned.
type Tasks struct{ p unsafe.Pointer }

func BorrowTasks(p unsafe.Pointer) Tasks { return Tasks{p} }
func (t Tasks) Len() (int, error) {
	var n C.size_t
	if err := check(C.sigma_v1_tasks_len((*C.sigma_tasks)(t.p), &n)); err != nil {
		return 0, err
	}
	return checkedSize(n)
}

type Task struct {
	Position, Algorithm, Domain uint16
	Frame                       []byte
}

func (t Tasks) Get(index uint) (Task, error) {
	var position, alg, domain C.uint16_t
	bytes, err := copyBytes(func(dst *C.uint8_t, cap C.size_t, n *C.size_t) C.sigma_status {
		return C.sigma_v1_task_get((*C.sigma_tasks)(t.p), C.size_t(index), &position, &alg, &domain, dst, cap, n)
	})
	if err != nil {
		return Task{}, err
	}
	return Task{uint16(position), uint16(alg), uint16(domain), bytes}, nil
}
func (t Tasks) Submit(position uint16, bytes []byte) error {
	err := check(C.sigma_v1_task_submit((*C.sigma_tasks)(t.p), C.uint16_t(position), bytePointer(bytes), C.size_t(len(bytes))))
	runtime.KeepAlive(bytes)
	return err
}
