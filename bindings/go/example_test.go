package sigma_test

import (
	"context"
	"fmt"

	sigma "sigma.local/sigma"
)

func ExampleCancellation() {
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	owner, err := sigma.NewContext(sigma.Wide, nil, nil, nil)
	if err != nil {
		panic(err)
	}
	defer owner.Close()
	token, err := sigma.NewCancellation()
	if err != nil {
		panic(err)
	}
	defer token.Close()
	stop, done := make(chan struct{}), make(chan struct{})
	go func() {
		defer close(done)
		select {
		case <-ctx.Done():
			_ = token.Request()
		case <-stop:
		}
	}()
	defer func() { close(stop); <-done }()

	cancel()
	<-done
	result, err := sigma.HashBytes(owner, nil, nil, token)
	defer result.Close()
	fmt.Println(err == sigma.Cancelled)
	// Output: true
}
