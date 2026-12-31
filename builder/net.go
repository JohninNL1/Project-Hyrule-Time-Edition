package main

import (
	"context"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"time"
)

// download gets a large file; a connection that drops goes on where it stopped.
func download(ctx context.Context, u *ui, address, path string) error {
	var err error
	for n := 1; n <= 8; n++ {
		if err = more(ctx, u, address, path); err == nil || ctx.Err() != nil {
			return err
		}
		u.detail("download, attempt %d: %v", n, err)
		pause(ctx, time.Duration(n)*5*time.Second)
	}
	return fmt.Errorf("the download did not work: %v", err)
}

func more(ctx context.Context, u *ui, address, path string) error {
	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	f, err := os.OpenFile(path, os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	defer f.Close()
	have, err := f.Seek(0, io.SeekEnd)
	if err != nil {
		return err
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, address, nil)
	if err != nil {
		return err
	}
	if have > 0 {
		request.Header.Set("Range", fmt.Sprintf("bytes=%d-", have))
	}
	answer, err := http.DefaultClient.Do(request)
	if err != nil {
		return err
	}
	defer answer.Body.Close()
	switch answer.StatusCode {
	case http.StatusOK: // (from the start: the server does not go on in the middle)
		if err := f.Truncate(0); err != nil {
			return err
		}
		if _, err := f.Seek(0, io.SeekStart); err != nil {
			return err
		}
		have = 0
	case http.StatusPartialContent:
	default:
		return fmt.Errorf("%s: %s", address, answer.Status)
	}
	all := have + answer.ContentLength
	stalled := time.AfterFunc(time.Minute, cancel)
	defer stalled.Stop()
	said := time.Now()
	for part := make([]byte, 1<<20); ; {
		n, err := answer.Body.Read(part)
		stalled.Reset(time.Minute)
		if _, err := f.Write(part[:n]); err != nil {
			return err
		}
		if have += int64(n); time.Since(said) > 20*time.Second && all > 0 {
			said = time.Now()
			u.say("  %s of %s", size(have), size(all))
		}
		if err == io.EOF {
			break
		} else if err != nil {
			return err
		}
	}
	if answer.ContentLength >= 0 && have != all {
		return fmt.Errorf("%d of %d bytes came", have, all)
	}
	return nil
}

const greeting = "hyrule-builder\n"

var door = "127.0.0.1:47339" // (the tests have another, so that they run beside a real build)

// onlyOne: two builders at once would write in the same Docker volume. The first holds a local port as long as it lives.
func onlyOne() (func(), error) {
	l, err := net.Listen("tcp", door)
	if err != nil {
		c, err := net.DialTimeout("tcp", door, 2*time.Second)
		if err != nil {
			return func() {}, nil
		}
		defer c.Close()
		c.SetDeadline(time.Now().Add(2 * time.Second))
		said := make([]byte, len(greeting))
		if io.ReadFull(c, said); string(said) == greeting {
			return nil, fmt.Errorf("the builder already runs in another window")
		}
		return func() {}, nil // (another program has that port)
	}
	go func() {
		for {
			c, err := l.Accept()
			if err != nil {
				return
			}
			io.WriteString(c, greeting)
			c.Close()
		}
	}()
	return func() { l.Close() }, nil
}
