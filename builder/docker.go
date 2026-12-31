package main

import (
	"bufio"
	"bytes"
	"context"
	"encoding/csv"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

// docker runs Docker's own command line program.
type docker struct {
	exe     string
	ui      *ui
	silence atomic.Pointer[time.Timer] // ends a command that says nothing for too long
}

// find looks for the program where Docker Desktop puts it: right after an installation it is not on the PATH yet.
func (d *docker) find() bool {
	places := dockerPlaces()
	if path := os.Getenv("HYRULE_DOCKER"); path != "" { // (another docker program: the tests' stand-in)
		places = []string{path}
	} else if path, err := exec.LookPath("docker"); err == nil {
		places = append([]string{path}, places...)
	}
	for _, path := range places {
		if exists(path) {
			d.exe = path
			// (docker starts helpers of its own by name)
			os.Setenv("PATH", filepath.Dir(path)+string(os.PathListSeparator)+os.Getenv("PATH"))
			return true
		}
	}
	return false
}

// ask runs a short docker command and gives what it printed.
func (d *docker) ask(limit time.Duration, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(context.Background(), limit)
	defer cancel()
	var out, errs bytes.Buffer
	c := exec.CommandContext(ctx, d.exe, args...)
	c.Stdout, c.Stderr, c.WaitDelay = &out, &errs, 5*time.Second
	quiet(c)
	if err := c.Run(); err != nil {
		if ctx.Err() != nil {
			return "", errors.New("Docker does not answer")
		}
		return "", fmt.Errorf("%s", firstOf(strings.TrimSpace(errs.String()), strings.TrimSpace(out.String()), err.Error()))
	}
	return strings.TrimSpace(out.String()), nil
}

// heard starts the count of a silent command anew
func (d *docker) heard(idle time.Duration) {
	if t := d.silence.Load(); t != nil {
		t.Reset(idle)
	}
}

// stream runs a long docker command; every line goes to the log. It ends early when ctx does, or when nothing was said for idle.
func (d *docker) stream(ctx context.Context, idle time.Duration, in io.Reader, args ...string) error {
	ctx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)
	c := exec.CommandContext(ctx, d.exe, args...)
	r, w := io.Pipe()
	c.Stdin, c.Stdout, c.Stderr, c.WaitDelay = in, w, w, 10*time.Second
	quiet(c)
	d.ui.detail("docker %s", strings.Join(args, " "))
	if err := c.Start(); err != nil {
		return err
	}
	timer := time.AfterFunc(idle, func() { cancel(errors.New("nothing came for " + idle.String())) })
	defer timer.Stop()
	d.silence.Store(timer)
	read := make(chan struct{})
	go func() {
		defer close(read)
		lines := bufio.NewReaderSize(r, 1<<16)
		for {
			text, more, err := lines.ReadLine()
			if err != nil {
				return
			}
			timer.Reset(idle)
			d.ui.line(string(text))
			for more { // (the rest of a very long line)
				if _, more, err = lines.ReadLine(); err != nil {
					return
				}
			}
		}
	}()
	err := c.Wait()
	w.Close()
	<-read
	if cause := context.Cause(ctx); err != nil && cause != nil {
		return cause
	}
	return err
}

func (d *docker) running() error {
	system, err := d.ask(40*time.Second, "version", "--format", "{{.Server.Os}}")
	if err != nil {
		return err
	}
	if system != "linux" {
		return errWindowsContainers
	}
	return nil
}

var errWindowsContainers = errors.New("Docker is set to Windows containers; this build needs Linux containers")

// room is what Docker may use: processors, and memory in GB
func (d *docker) room() (cpus, gb int, err error) {
	out, err := d.ask(time.Minute, "info", "--format", "{{.NCPU}} {{.MemTotal}}")
	if err != nil {
		return 0, 0, err
	}
	fields := strings.Fields(out)
	if len(fields) != 2 {
		return 0, 0, fmt.Errorf("Docker's answer is not understood: %q", out)
	}
	cpus, _ = strconv.Atoi(fields[0])
	bytes, _ := strconv.ParseInt(fields[1], 10, 64)
	return cpus, int(bytes / 1e9), nil
}

// mount is one --mount value; a comma or a quote in a folder's name is put as Docker reads it (one line of CSV).
func mount(fields ...string) string {
	var out bytes.Buffer
	w := csv.NewWriter(&out)
	w.Write(fields)
	w.Flush()
	return strings.TrimRight(out.String(), "\r\n")
}

func bind(source, target string, write bool) string {
	fields := []string{"type=bind", "source=" + source, "target=" + target}
	if !write {
		fields = append(fields, "readonly")
	}
	return mount(fields...)
}

func firstOf(texts ...string) string {
	for _, t := range texts {
		if t != "" {
			return t
		}
	}
	return ""
}
