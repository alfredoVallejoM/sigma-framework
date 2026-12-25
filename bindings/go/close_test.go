package sigma

import (
	"context"
	"runtime"
	"sync"
	"sync/atomic"
	"testing"
	"unsafe"

	"sigma.local/sigma/internal/testbridge"
)

func waitClosing(h *handle) {
	for {
		h.mu.Lock()
		closing := h.closing != nil
		h.mu.Unlock()
		if closing {
			return
		}
		runtime.Gosched()
	}
}

func TestCloseWaitsForLeaseAndAllAliases(t *testing.T) {
	value := byte(0)
	h := &handle{p: unsafe.Pointer(&value)}
	_, release, err := h.acquire(false)
	mustNoError(t, err)
	freed, allowFree, done := make(chan struct{}), make(chan struct{}), make(chan struct{})
	var frees int32
	free := func(p unsafe.Pointer) {
		if p != unsafe.Pointer(&value) {
			t.Error("wrong pointer freed")
		}
		atomic.AddInt32(&frees, 1)
		close(freed)
		<-allowFree
	}
	go func() { h.close(free); close(done) }()
	waitClosing(h)
	if _, _, err := h.acquire(false); err != State {
		t.Errorf("new lease during close: %v", err)
	}
	select {
	case <-freed:
		t.Error("freed before lease ended")
	default:
	}
	release()
	<-freed
	aliasDone := make(chan struct{})
	go func() { h.close(free); close(aliasDone) }()
	select {
	case <-aliasDone:
		t.Error("alias Close returned before free completed")
	default:
	}
	close(allowFree)
	<-done
	<-aliasDone
	var aliases sync.WaitGroup
	for i := 0; i < 32; i++ {
		aliases.Add(1)
		go func() { defer aliases.Done(); h.close(free) }()
	}
	aliases.Wait()
	if atomic.LoadInt32(&frees) != 1 {
		t.Fatal("free must run once")
	}
	if _, _, err := h.acquire(true); err != State {
		t.Fatalf("closed request lease: %v", err)
	}
}

func TestConsumerContextCancellationDuringClose(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	owner, err := NewContext(Wide, nil, nil, nil)
	mustNoError(t, err)
	defer owner.Close()
	options, err := NewOptions()
	mustNoError(t, err)
	defer options.Close()
	token, err := NewCancellation()
	mustNoError(t, err)
	defer token.Close()
	gate, read, user := testbridge.NewGate()
	defer gate.Close()
	source, err := ReaderNative(read, user)
	mustNoError(t, err)
	defer source.Close()
	stop, joined := make(chan struct{}), make(chan error, 1)
	go func() {
		select {
		case <-ctx.Done():
			joined <- token.Request()
		case <-stop:
			joined <- nil
		}
	}()
	defer close(stop)
	operation := make(chan error, 1)
	go func() {
		result, err := Evaluate(owner, source, options, token)
		result.Close()
		operation <- err
	}()
	<-gate.Entered
	closed := make(chan struct{}, 4)
	for _, entry := range []struct {
		h     *handle
		close func()
	}{{owner.h, owner.Close}, {source.h, source.Close}, {options.h, options.Close}, {token.h, token.Close}} {
		go func(closeOwner func()) { closeOwner(); closed <- struct{}{} }(entry.close)
		waitClosing(entry.h)
		select {
		case <-closed:
			t.Error("Close returned during the native reader callback")
		default:
		}
	}
	// These calls reject without entering C while Evaluate retains the owners.
	if _, err := owner.Bytes(); err != State {
		t.Errorf("closing context: %v", err)
	}
	if err := options.Observe(0, 0); err != State {
		t.Errorf("closing options: %v", err)
	}
	cancel()
	requestErr := <-joined // Join the translator before token release.
	close(gate.Resume)
	mustNoError(t, requestErr)
	if err := <-operation; err != Cancelled {
		t.Errorf("consumer cancellation did not reach native operation: %v", err)
	}
	for i := 0; i < 4; i++ {
		<-closed
	}
	if err := token.Request(); err != State {
		t.Errorf("closed token: %v", err)
	}
	if _, err := Evaluate(owner, source, nil, nil); err != State {
		t.Errorf("closed context/source: %v", err)
	}
}

func TestAcquisitionErrorsReleaseEarlierOwners(t *testing.T) {
	owner, err := NewContext(Wide, nil, nil, nil)
	mustNoError(t, err)
	defer owner.Close()
	source, err := BytesSource(nil)
	mustNoError(t, err)
	defer source.Close()
	options, err := NewOptions()
	mustNoError(t, err)
	options.Close()
	token, err := NewCancellation()
	mustNoError(t, err)
	token.Close()
	if _, err := HashBytes(owner, nil, options, nil); err != State {
		t.Errorf("closed options: %v", err)
	}
	if _, err := Evaluate(owner, source, nil, token); err != State {
		t.Errorf("closed token: %v", err)
	}
	if _, err := Verify(owner, source, Digest, nil, token); err != State {
		t.Errorf("verify closed token: %v", err)
	}
	if _, err := NewHasher(owner, options); err != State {
		t.Errorf("hasher closed options: %v", err)
	}
	hasher, err := NewHasher(owner, nil)
	mustNoError(t, err)
	defer hasher.Close()
	if _, err := hasher.Checkpoint(token); err != State {
		t.Errorf("checkpoint closed token: %v", err)
	}
	if _, err := hasher.Finalize(token); err != State {
		t.Errorf("finalize closed token: %v", err)
	}
	for _, h := range []*handle{owner.h, source.h, hasher.h} {
		h.mu.Lock()
		users := h.users
		h.mu.Unlock()
		if users != 0 {
			t.Errorf("error path leaked %d leases", users)
		}
	}
}
