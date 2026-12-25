package sigma

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func mustNoError(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
func fixture(t *testing.T, directory, suite, name string) []byte {
	t.Helper()
	value, err := os.ReadFile(filepath.Join(directory, suite, name+".bin"))
	mustNoError(t, err)
	return value
}

func TestFrozenKATAndOwnership(t *testing.T) {
	directory := os.Getenv("SIGMA_KAT_DIR")
	if directory == "" {
		t.Fatal("SIGMA_KAT_DIR must name the three frozen original KATs")
	}
	if ABI() != 0x00010000 {
		t.Fatal("ABI version")
	}
	for _, suite := range []string{"0321", "0323", "0324"} {
		t.Run(suite, func(t *testing.T) {
			context, err := ParseContext(fixture(t, directory, suite, "context"))
			mustNoError(t, err)
			defer context.Close()
			message := fixture(t, directory, suite, "message")
			expected := fixture(t, directory, suite, "digest")
			options, err := NewOptions()
			mustNoError(t, err)
			defer options.Close()
			mustNoError(t, options.Observe(Trace|Counts|Capture|Audit, 16*1024*1024))
			direct, err := HashBytes(context, message, options, nil)
			mustNoError(t, err)
			defer direct.Close()
			wire, err := direct.Field(Wire, 0, 0)
			mustNoError(t, err)
			if !bytes.Equal(wire, expected) {
				t.Fatal("full external digest differs")
			}
			mustNoError(t, direct.ValidateTrace())
			counts, err := direct.CountsLen()
			mustNoError(t, err)
			if counts == 0 {
				t.Fatal("missing counts")
			}
			captures, err := direct.CaptureLen()
			mustNoError(t, err)
			if captures == 0 {
				t.Fatal("missing capture")
			}
			_, err = direct.Count(0)
			mustNoError(t, err)
			_, err = direct.CaptureAlgorithm(0)
			mustNoError(t, err)
			source, err := BytesSource(message)
			mustNoError(t, err)
			defer source.Close()
			matched, err := Verify(context, source, Digest, expected, nil)
			mustNoError(t, err)
			if !matched {
				t.Fatal("verify")
			}
			hasher, err := NewHasher(context, options)
			mustNoError(t, err)
			defer hasher.Close()
			context.Close()
			options.Close()
			source.Close()
			mustNoError(t, hasher.Update(message))
			checkpoint, err := hasher.Checkpoint(nil)
			mustNoError(t, err)
			defer checkpoint.Result.Close()
			if !checkpoint.Provisional || checkpoint.Offset != uint64(len(message)) {
				t.Fatal("checkpoint metadata")
			}
			final, err := hasher.Finalize(nil)
			mustNoError(t, err)
			defer final.Close()
			hasher.Close()
			wire, err = final.Field(Wire, 0, 0)
			mustNoError(t, err)
			if !bytes.Equal(wire, expected) {
				t.Fatal("result owner lifetime")
			}
			alias := *final
			final.Close()
			alias.Close()
			if _, err = alias.Field(Wire, 0, 0); err != State {
				t.Fatalf("closed alias: %v", err)
			}
			view, err := Inspect(Digest, expected)
			mustNoError(t, err)
			defer view.Close()
			if _, err = view.VerifyPrepared(expected); err != State {
				t.Fatalf("inspect provenance: %v", err)
			}
		})
	}
}

func TestErrorsCancellationAndEmptyInput(t *testing.T) {
	context, err := NewContext(Wide, []byte{0, 0xff}, nil, nil)
	mustNoError(t, err)
	defer context.Close()
	options, err := NewOptions()
	mustNoError(t, err)
	defer options.Close()
	if err = options.CustomNative(nil, nil); err != Argument {
		t.Fatal(err)
	}
	if _, err = ReaderNative(nil, nil); err != Argument {
		t.Fatal(err)
	}
	if _, err = BorrowTasks(nil).Len(); err != Argument {
		t.Fatal(err)
	}
	result, err := HashBytes(context, nil, options, nil)
	mustNoError(t, err)
	result.Close()
	token, err := NewCancellation()
	mustNoError(t, err)
	defer token.Close()
	done := make(chan error, 1)
	go func() { done <- token.Request() }()
	mustNoError(t, <-done)
	if result, err = HashBytes(context, nil, nil, token); err != Cancelled || result != nil {
		t.Fatalf("cancel: %v", err)
	}
	options.Close()
	if err = options.Observe(0, 0); err != State {
		t.Fatal(err)
	}
}
