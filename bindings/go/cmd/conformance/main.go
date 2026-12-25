// Functional wrapper client. Frozen expectations are never supplied to Sigma.
package main

/*
#include "helpers.h"
*/
import "C"

import (
	"bytes"
	"fmt"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"unsafe"

	sigma "sigma.local/sigma"
)

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func read(path string) []byte { value, err := os.ReadFile(path); must(err); return value }
func status(err error) int32 {
	if err == nil {
		return 0
	}
	if value, ok := err.(sigma.Status); ok {
		return int32(value)
	}
	panic(err)
}
func field(result *sigma.Result, selector uint32, index uint64, branch uint32) []byte {
	value, err := result.Field(selector, index, branch)
	must(err)
	return value
}
func emit(result *sigma.Result, selector uint32, index uint64, branch uint32) {
	fmt.Printf("%d %d %d %x\n", selector, index, branch, field(result, selector, index, branch))
}
func input(message []byte, mode uint) *C.input_state {
	borrowed := C.CBytes(message)
	defer C.free(borrowed)
	state := C.input_new(borrowed, C.size_t(len(message)))
	if state == nil {
		panic("C callback storage allocation failed")
	}
	C.input_mode(state, C.uint(mode))
	return state
}
func reader(state *C.input_state) *sigma.Source {
	source, err := sigma.ReaderNative(C.read_address(), unsafe.Pointer(state))
	must(err)
	return source
}
func replay(state *C.input_state, n uint64) *sigma.Source {
	source, err := sigma.ReplayNative(n, C.read_address(), C.reset_address(), unsafe.Pointer(state))
	must(err)
	return source
}
func suffix(route, prefix string) uint {
	if !strings.HasPrefix(route, prefix) {
		return 0
	}
	value, err := strconv.ParseUint(strings.TrimPrefix(route, prefix), 10, 32)
	must(err)
	if value == 0 || value > 1<<24 {
		panic("invalid route chunk size")
	}
	return uint(value)
}
func produce(contextFile, messageFile, route string) {
	context, err := sigma.ParseContext(read(contextFile))
	must(err)
	defer context.Close()
	message := read(messageFile)
	options, err := sigma.NewOptions()
	must(err)
	defer options.Close()
	var result, direct *sigma.Result
	var source *sigma.Source
	var hasher *sigma.Hasher
	state := input(message, 0)
	defer C.input_free(state)
	switch {
	case route == "bytes":
		must(options.Observe(sigma.Trace, 0))
		direct, err = sigma.HashBytes(context, message, nil, nil)
		must(err)
		defer direct.Close()
		source, err = sigma.BytesSource(message)
		must(err)
		result, err = sigma.Evaluate(context, source, options, nil)
		fmt.Printf("direct %x\n", field(direct, sigma.Wire, 0, 0))
	case route == "file" || route == "mmap":
		flags := sigma.Snapshot
		if route == "mmap" {
			flags |= sigma.Mmap
		}
		source, err = sigma.FileSource(sigma.PathUnix, []byte(messageFile), flags)
		must(err)
		result, err = sigma.Evaluate(context, source, options, nil)
	case strings.HasPrefix(route, "reader-"):
		must(options.Limits(1<<20, 1<<30, suffix(route, "reader-")))
		source = reader(state)
		result, err = sigma.Evaluate(context, source, options, nil)
	case route == "replay":
		source = replay(state, uint64(len(message)))
		result, err = sigma.Evaluate(context, source, options, nil)
	case strings.HasPrefix(route, "incremental-"):
		step := int(suffix(route, "incremental-"))
		hasher, err = sigma.NewHasher(context, options)
		must(err)
		for offset := 0; offset < len(message); offset += step {
			end := offset + step
			if end > len(message) {
				end = len(message)
			}
			must(hasher.Update(message[offset:end]))
		}
		result, err = hasher.Finalize(nil)
	default:
		if route == "serial" {
			must(options.Backend(sigma.Serial, 0))
		} else if strings.HasPrefix(route, "thread-") {
			must(options.Backend(sigma.Threads, uint32(suffix(route, "thread-"))))
		} else if strings.HasPrefix(route, "process-") {
			must(options.Backend(sigma.Processes, uint32(suffix(route, "process-"))))
		} else {
			panic("unknown route")
		}
		result, err = sigma.HashBytes(context, message, options, nil)
	}
	must(err)
	defer result.Close()
	direct.Close()
	source.Close()
	hasher.Close()
	context.Close()
	options.Close()
	info, err := result.Info()
	must(err)
	fmt.Printf("info %d %d %d %d %d\n", info.Suite, info.TargetRound, info.StateCount, info.MessageBytes, info.Flags)
	for _, selector := range []uint32{sigma.Wire, sigma.ContextWire, sigma.Header, sigma.Window, sigma.Parameters} {
		emit(result, selector, 0, 0)
	}
	if info.Flags&sigma.Trace != 0 {
		must(result.ValidateTrace())
		for _, selector := range []uint32{sigma.Binding, sigma.InitPlan, sigma.SourceID} {
			emit(result, selector, 0, 0)
		}
		for round := uint64(0); round < info.TargetRound+info.StateCount; round++ {
			emit(result, sigma.History, round, 0)
			emit(result, sigma.StateBytes, round, 0)
			if round > 0 {
				emit(result, sigma.Plan, round-1, 0)
				if info.Suite != sigma.Wide {
					for branch := uint32(0); branch < 4; branch++ {
						emit(result, sigma.Branch, round-1, branch)
					}
				}
			}
		}
	}
}
func contract(name string, operation func() (bool, error)) {
	matched, err := operation()
	n := 0
	if matched {
		n = 1
	}
	fmt.Printf("contract %s %d %d\n", name, status(err), n)
}

var cancellation *sigma.Cancellation

//export goCancel
func goCancel() (out C.sigma_status) {
	defer func() {
		if recover() != nil {
			out = C.SIGMA_CALLBACK
		}
	}()
	done := make(chan error, 1)
	go func() { done <- cancellation.Request() }()
	return C.sigma_status(status(<-done))
}

//export goRun
func goRun(user unsafe.Pointer, raw *C.sigma_tasks) (out C.sigma_status) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	defer func() {
		if recover() != nil {
			out = C.SIGMA_CALLBACK
		}
	}()
	batch := sigma.BorrowTasks(unsafe.Pointer(raw))
	n, err := batch.Len()
	if err != nil || n != 4 {
		return C.SIGMA_CALLBACK
	}
	first, err := batch.Get(0)
	if err != nil || first.Position != 0 || len(first.Frame) == 0 {
		return C.SIGMA_CALLBACK
	}
	mode := C.mode_value(user)
	if mode == 1 {
		return C.SIGMA_IO
	}
	if mode == 2 {
		if batch.Submit(first.Position, make([]byte, 64)) != nil || batch.Submit(first.Position, make([]byte, 64)) != sigma.Backend {
			return C.SIGMA_CALLBACK
		}
	}
	return C.SIGMA_OK
}
func contracts(contextFile, messageFile string) {
	contextWire, message := read(contextFile), read(messageFile)
	context, err := sigma.ParseContext(contextWire)
	must(err)
	defer context.Close()
	options, err := sigma.NewOptions()
	must(err)
	defer options.Close()
	must(options.Observe(sigma.Trace|sigma.Counts|sigma.Capture|sigma.Audit, 16<<20))
	baseline, err := sigma.HashBytes(context, message, options, nil)
	must(err)
	defer baseline.Close()
	wire := field(baseline, sigma.Wire, 0, 0)
	contract("abi-version", func() (bool, error) {
		version, err := sigma.Version()
		return sigma.ABI() == 65536 && bytes.Equal(version, []byte("3.0.0-alpha.1")) && sigma.Capabilities()&31 == 31, err
	})
	contract("context-roundtrip", func() (bool, error) { value, err := context.Bytes(); return bytes.Equal(value, contextWire), err })
	contract("context-suite", func() (bool, error) {
		value, err := sigma.NewContext(0, nil, nil, nil)
		value.Close()
		return false, err
	})
	contract("context-oversize", func() (bool, error) {
		value, err := sigma.NewContext(sigma.Wide, make([]byte, 4097), nil, nil)
		value.Close()
		return false, err
	})
	contract("context-decode", func() (bool, error) {
		value, err := sigma.ParseContext(contextWire[:len(contextWire)-1])
		value.Close()
		return false, err
	})
	contract("bad-limits", func() (bool, error) { return false, options.Limits(1, 0, 0) })
	contract("bad-backend", func() (bool, error) { return false, options.Backend(99, 0) })
	contract("bad-observation", func() (bool, error) { return false, options.Observe(16, 0) })
	contract("nil-reader", func() (bool, error) { value, err := sigma.ReaderNative(nil, nil); value.Close(); return false, err })
	contract("nil-replay", func() (bool, error) {
		value, err := sigma.ReplayNative(0, C.read_address(), nil, nil)
		value.Close()
		return false, err
	})
	contract("nil-custom", func() (bool, error) { return false, options.CustomNative(nil, nil) })
	contract("inspect-roundtrip", func() (bool, error) {
		value, err := sigma.Inspect(sigma.Digest, wire)
		if err != nil {
			return false, err
		}
		defer value.Close()
		return bytes.Equal(field(value, sigma.Wire, 0, 0), wire), nil
	})
	contract("inspect-unprepared", func() (bool, error) {
		value, err := sigma.Inspect(sigma.Digest, wire)
		if err != nil {
			return false, err
		}
		defer value.Close()
		return value.VerifyPrepared(wire)
	})
	contract("inspect-no-trace", func() (bool, error) {
		value, err := sigma.Inspect(sigma.Digest, wire)
		if err != nil {
			return false, err
		}
		defer value.Close()
		return false, value.ValidateTrace()
	})
	contract("bad-field", func() (bool, error) { _, err := baseline.Field(99, 0, 0); return false, err })
	contract("bad-index", func() (bool, error) { _, err := baseline.Field(sigma.Wire, 1, 0); return false, err })
	contract("count-range", func() (bool, error) {
		n, err := baseline.CountsLen()
		must(err)
		_, err = baseline.Count(uint(n))
		return false, err
	})
	contract("capture-range", func() (bool, error) {
		n, err := baseline.CaptureLen()
		must(err)
		_, err = baseline.CaptureAlgorithm(uint(n))
		return false, err
	})
	contract("observations", func() (bool, error) {
		n, err := baseline.CountsLen()
		must(err)
		count, err := baseline.Count(0)
		must(err)
		m, err := baseline.CaptureLen()
		must(err)
		alg, err := baseline.CaptureAlgorithm(0)
		return n > 0 && count.Calls > 0 && m > 0 && alg != 0 && len(field(baseline, sigma.OracleInput, 0, 0)) > 0, err
	})
	contract("prepared", func() (bool, error) { return baseline.VerifyPrepared(wire) })
	contract("verify", func() (bool, error) {
		source, err := sigma.BytesSource(message)
		must(err)
		defer source.Close()
		return sigma.Verify(context, source, sigma.Digest, wire, nil)
	})
	contract("verify-wrong-message", func() (bool, error) {
		changed := append(append([]byte(nil), message...), 'x')
		source, err := sigma.BytesSource(changed)
		must(err)
		defer source.Close()
		matched, err := sigma.Verify(context, source, sigma.Digest, wire, nil)
		return !matched, err
	})
	contract("explicit-roundtrip", func() (bool, error) {
		audit := field(baseline, sigma.AuditWire, 0, 0)
		parsed, err := sigma.Inspect(sigma.Explicit, audit)
		must(err)
		defer parsed.Close()
		source, err := sigma.BytesSource(message)
		must(err)
		defer source.Close()
		matched, err := sigma.Verify(context, source, sigma.Explicit, audit, nil)
		return bytes.Equal(field(parsed, sigma.AuditWire, 0, 0), audit) && matched, err
	})
	contract("source-copies", func() (bool, error) {
		changed := append([]byte(nil), message...)
		source, err := sigma.BytesSource(changed)
		must(err)
		defer source.Close()
		for i := range changed {
			changed[i] = 0
		}
		value, err := sigma.Evaluate(context, source, nil, nil)
		if err != nil {
			return false, err
		}
		defer value.Close()
		return bytes.Equal(field(value, sigma.Wire, 0, 0), wire), nil
	})
	contract("reader-used", func() (bool, error) {
		state := input(message, 0)
		defer C.input_free(state)
		source := reader(state)
		defer source.Close()
		value, err := sigma.Evaluate(context, source, nil, nil)
		must(err)
		value.Close()
		value, err = sigma.Evaluate(context, source, nil, nil)
		value.Close()
		return false, err
	})
	for _, mode := range []uint{1, 2} {
		name := "callback-failure"
		if mode == 2 {
			name = "callback-capacity"
		}
		contract(name, func() (bool, error) {
			state := input(message, mode)
			defer C.input_free(state)
			source := reader(state)
			defer source.Close()
			value, err := sigma.Evaluate(context, source, nil, nil)
			value.Close()
			return false, err
		})
	}
	contract("replay-length", func() (bool, error) {
		state := input(message, 0)
		defer C.input_free(state)
		source := replay(state, uint64(len(message)+1))
		defer source.Close()
		value, err := sigma.Evaluate(context, source, nil, nil)
		value.Close()
		return false, err
	})
	contract("replay-changed", func() (bool, error) {
		state := input(message, 3)
		defer C.input_free(state)
		source := replay(state, uint64(len(message)))
		defer source.Close()
		value, err := sigma.Evaluate(context, source, nil, nil)
		value.Close()
		return false, err
	})
	contract("spool-limit", func() (bool, error) {
		state := input(message, 0)
		defer C.input_free(state)
		source := reader(state)
		defer source.Close()
		limited, err := sigma.NewOptions()
		must(err)
		defer limited.Close()
		must(limited.Limits(1, 0, 4096))
		value, err := sigma.Evaluate(context, source, limited, nil)
		value.Close()
		return false, err
	})
	contract("capture-limit", func() (bool, error) {
		limited, err := sigma.NewOptions()
		must(err)
		defer limited.Close()
		must(limited.Observe(sigma.Capture, 1))
		value, err := sigma.HashBytes(context, message, limited, nil)
		value.Close()
		return false, err
	})
	contract("cancel-before", func() (bool, error) {
		cancel, err := sigma.NewCancellation()
		must(err)
		defer cancel.Close()
		must(cancel.Request())
		value, err := sigma.HashBytes(context, message, nil, cancel)
		value.Close()
		return false, err
	})
	contract("cancel-reader", func() (bool, error) {
		cancel, err := sigma.NewCancellation()
		must(err)
		defer cancel.Close()
		cancellation = cancel
		defer func() { cancellation = nil }()
		state := input(message, 4)
		defer C.input_free(state)
		source := reader(state)
		defer source.Close()
		value, err := sigma.Evaluate(context, source, nil, cancel)
		value.Close()
		return false, err
	})
	contract("checkpoint", func() (bool, error) {
		value, err := sigma.NewHasher(context, nil)
		must(err)
		defer value.Close()
		must(value.Update(message))
		checkpoint, err := value.Checkpoint(nil)
		must(err)
		defer checkpoint.Result.Close()
		info, err := value.Info()
		must(err)
		final, err := value.Finalize(nil)
		if err != nil {
			return false, err
		}
		defer final.Close()
		return checkpoint.Provisional && checkpoint.Offset == uint64(len(message)) && info.Offset == uint64(len(message)) && bytes.Equal(field(checkpoint.Result, sigma.Wire, 0, 0), wire) && bytes.Equal(field(final, sigma.Wire, 0, 0), wire), nil
	})
	contract("cancel-checkpoint", func() (bool, error) {
		value, err := sigma.NewHasher(context, nil)
		must(err)
		defer value.Close()
		must(value.Update(message))
		cancel, err := sigma.NewCancellation()
		must(err)
		defer cancel.Close()
		must(cancel.Request())
		checkpoint, err := value.Checkpoint(cancel)
		if err == nil {
			checkpoint.Result.Close()
		}
		return false, err
	})
	contract("cancel-finalize", func() (bool, error) {
		value, err := sigma.NewHasher(context, nil)
		must(err)
		defer value.Close()
		must(value.Update(message))
		cancel, err := sigma.NewCancellation()
		must(err)
		defer cancel.Close()
		must(cancel.Request())
		final, err := value.Finalize(cancel)
		final.Close()
		return false, err
	})
	contract("hasher-consumed", func() (bool, error) {
		value, err := sigma.NewHasher(context, nil)
		must(err)
		defer value.Close()
		final, err := value.Finalize(nil)
		must(err)
		final.Close()
		return false, value.Update(nil)
	})
	contract("owner-independent", func() (bool, error) {
		copied, err := sigma.ParseContext(contextWire)
		must(err)
		local, err := sigma.NewOptions()
		must(err)
		value, err := sigma.NewHasher(copied, local)
		must(err)
		copied.Close()
		local.Close()
		defer value.Close()
		must(value.Update(message))
		result, err := value.Finalize(nil)
		must(err)
		defer result.Close()
		value.Close()
		return bytes.Equal(field(result, sigma.Wire, 0, 0), wire), nil
	})
	contract("closed-owner", func() (bool, error) {
		result, err := sigma.HashBytes(context, message, nil, nil)
		must(err)
		alias := *result
		result.Close()
		alias.Close()
		_, err = alias.Field(sigma.Wire, 0, 0)
		return false, err
	})
	contract("concurrent-immutable", func() (bool, error) {
		var wait sync.WaitGroup
		failures := make(chan error, 4)
		for i := 0; i < 4; i++ {
			wait.Add(1)
			go func() {
				defer wait.Done()
				for j := 0; j < 3; j++ {
					result, err := sigma.HashBytes(context, message, options, nil)
					if err != nil {
						failures <- err
						return
					}
					a, err := context.Bytes()
					if err != nil {
						result.Close()
						failures <- err
						return
					}
					n, err := result.CountsLen()
					must(err)
					m, err := baseline.CountsLen()
					must(err)
					ok := bytes.Equal(a, contextWire) && bytes.Equal(field(baseline, sigma.Wire, 0, 0), wire) && bytes.Equal(field(result, sigma.Wire, 0, 0), wire) && n == m
					result.Close()
					if !ok {
						failures <- fmt.Errorf("concurrent immutable contents changed")
						return
					}
				}
			}()
		}
		wait.Wait()
		close(failures)
		for err := range failures {
			return false, err
		}
		return true, nil
	})
	info, err := baseline.Info()
	must(err)
	if info.Suite != sigma.Wide {
		for _, mode := range []uint{0, 1, 2} {
			name := []string{"custom-incomplete", "custom-failure", "custom-duplicate"}[mode]
			contract(name, func() (bool, error) {
				user := C.mode_new(C.uint(mode))
				if user == nil {
					panic("custom state allocation")
				}
				defer C.free(user)
				custom, err := sigma.NewOptions()
				must(err)
				defer custom.Close()
				must(custom.CustomNative(C.run_address(), user))
				value, err := sigma.HashBytes(context, message, custom, nil)
				value.Close()
				return false, err
			})
		}
	}
}
func run(args []string) {
	if sigma.ABI() != 65536 {
		panic("ABI mismatch")
	}
	if len(args) == 5 && args[0] == "--context" {
		suite, err := strconv.ParseUint(args[1], 10, 16)
		must(err)
		context, err := sigma.NewContext(sigma.Suite(suite), read(args[2]), read(args[3]), read(args[4]))
		must(err)
		defer context.Close()
		wire, err := context.Bytes()
		must(err)
		fmt.Printf("status 0\nwire %x\n", wire)
		return
	}
	if len(args) == 3 && args[0] == "--contracts" {
		contracts(args[1], args[2])
		return
	}
	if len(args) == 3 && args[0] == "--inspect" {
		kind, err := strconv.ParseUint(args[1], 10, 32)
		must(err)
		value, err := sigma.Inspect(uint32(kind), read(args[2]))
		defer value.Close()
		fmt.Printf("status %d\n", status(err))
		if err == nil {
			selector := sigma.Wire
			if uint32(kind) == sigma.Explicit {
				selector = sigma.AuditWire
			}
			fmt.Printf("wire %x\n", field(value, selector, 0, 0))
		}
		return
	}
	if len(args) == 3 && args[0] == "--evidence" {
		context, err := sigma.ParseContext(read(args[1]))
		must(err)
		defer context.Close()
		options, err := sigma.NewOptions()
		must(err)
		defer options.Close()
		must(options.Observe(sigma.Audit, 0))
		result, err := sigma.HashBytes(context, read(args[2]), options, nil)
		must(err)
		defer result.Close()
		fmt.Printf("status 0\nwire %x\n", field(result, sigma.AuditWire, 0, 0))
		return
	}
	if len(args) == 5 && (args[0] == "--verify" || args[0] == "--verify-file") {
		context, err := sigma.ParseContext(read(args[1]))
		must(err)
		defer context.Close()
		var source *sigma.Source
		if args[0] == "--verify-file" {
			source, err = sigma.FileSource(sigma.PathUnix, []byte(args[2]), sigma.Snapshot)
		} else {
			source, err = sigma.BytesSource(read(args[2]))
		}
		must(err)
		defer source.Close()
		kind, err := strconv.ParseUint(args[3], 10, 32)
		must(err)
		matched, err := sigma.Verify(context, source, uint32(kind), read(args[4]), nil)
		fmt.Printf("status %d\n", status(err))
		if err == nil {
			n := 0
			if matched {
				n = 1
			}
			fmt.Printf("match %d\n", n)
		}
		return
	}
	if len(args) != 3 {
		panic("supply context message route, --inspect kind wire, --verify context message kind wire, or --contracts context message")
	}
	produce(args[0], args[1], args[2])
}
func main() {
	defer func() {
		if err := recover(); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(2)
		}
	}()
	run(os.Args[1:])
}
