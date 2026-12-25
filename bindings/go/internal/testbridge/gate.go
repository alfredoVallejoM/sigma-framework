// Package testbridge supplies a gated C reader for binding lifetime tests.
package testbridge

/*
#include <sigma.h>
#include <stdint.h>
extern sigma_status sigmaGoTestRead(uintptr_t id);
static sigma_status SIGMA_CALL gated_read(void *user, uint8_t *dst, size_t cap, size_t *written) {
    (void)dst; (void)cap;
    *written = 0;
    return sigmaGoTestRead((uintptr_t)user);
}
static void *read_address(void) { return (void *)gated_read; }
static void *user_address(uintptr_t id) { return (void *)id; }
*/
import "C"

import (
	"runtime/cgo"
	"sync"
	"unsafe"
)

type Gate struct {
	Entered, Resume chan struct{}
	once            sync.Once
	id              cgo.Handle
}

func NewGate() (*Gate, unsafe.Pointer, unsafe.Pointer) {
	g := &Gate{Entered: make(chan struct{}), Resume: make(chan struct{})}
	g.id = cgo.NewHandle(g)
	return g, C.read_address(), C.user_address(C.uintptr_t(g.id))
}

// Close follows source.Close and completion of every callback.
func (g *Gate) Close() { g.id.Delete() }

//export sigmaGoTestRead
func sigmaGoTestRead(id C.uintptr_t) (status C.sigma_status) {
	defer func() {
		if recover() != nil {
			status = C.SIGMA_CALLBACK
		}
	}()
	g := cgo.Handle(id).Value().(*Gate)
	g.once.Do(func() {
		close(g.Entered)
		<-g.Resume
	})
	return C.SIGMA_OK
}
