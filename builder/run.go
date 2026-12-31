package main

import (
	"context"
	"errors"
	"fmt"
	"os/exec"
	"strconv"
	"strings"
	"sync/atomic"
	"time"
)

// step is one container that does a part of the build. Every script keeps what is finished, so a step can be run again.
type step struct {
	image   string
	mounts  []string
	env     func() []string
	command func() []string
	network bool
	tries   int
	idle    time.Duration
	final   map[int]string // exit codes that trying again does not change, and what they mean
}

const (
	lowMemory   = 15 // percent: under this the Mac is about to stop responding
	enoughAgain = 35
	leastRoom   = 8 // GB: a full disk can damage Docker's own files and stops the whole computer
	roomAgain   = 16
)

// run runs a step until it is done. What it survives: a failure (tries), too little memory (fewer jobs), a computer that runs short of
// memory (wait, then go on), and a Docker that stops or restarts.
func (b *build) run(s step) error {
	failures, others := 0, 0
	for {
		b.docker.ask(time.Minute, "rm", "-f", container)
		code, short, err := b.once(s)
		if b.ctx.Err() != nil {
			b.docker.ask(time.Minute, "stop", "-t", "10", container)
			return b.ctx.Err()
		}
		if code == 0 && err == nil {
			return nil
		}
		if why, stop := s.final[code]; stop {
			return fmt.Errorf("%s\n%s", why, b.ui.last())
		}
		state, gone := b.docker.ask(time.Minute, "inspect", "--format", "{{.State.OOMKilled}} {{.State.Running}}", container)
		b.ui.detail("the step ended: code %d, %v, container %q %v", code, err, state, gone)
		if others++; others > 30 {
			return fmt.Errorf("this step was interrupted %d times: %v\n%s", others, err, b.ui.last())
		}
		switch {
		case short:
			b.docker.ask(time.Minute, "stop", "-t", "5", container)
			b.ui.say("  This computer is short of memory, so the build waits. Close some programs; it goes on by itself.")
			for n := 0; n < 6 && b.ctx.Err() == nil; { // (a minute of enough memory)
				b.pause(b.ctx, 10*time.Second)
				if n++; freeMemory() < enoughAgain {
					n = 0
				}
			}
			b.share = min(8, b.share*2)
			b.ui.say("  The build goes on, with fewer files at once.")
			continue
		case gone != nil && b.docker.running() != nil:
			b.ui.say("  Docker stopped. The builder starts it again and goes on.")
			if err := b.wake(); err != nil {
				return err
			}
			continue
		case strings.HasPrefix(state, "true") && b.share < 8:
			b.share *= 2
			b.ui.say("  This step ran out of memory. Once more, with fewer files at once.")
			continue
		}
		if failures++; failures >= s.tries {
			return fmt.Errorf("this step did not work after %d attempts (%s). Its last lines:\n%s", failures, ending(code, err), b.ui.last())
		}
		b.ui.say("  That did not work (%s). Attempt %d of %d follows.", ending(code, err), failures+1, s.tries)
		b.pause(b.ctx, time.Duration(failures)*30*time.Second)
	}
}

func ending(code int, err error) string {
	if code >= 0 {
		return "code " + strconv.Itoa(code)
	}
	return err.Error()
}

// room is how many GB are free where the build writes
func (b *build) room() int { return min(b.free(dockerDisk()), b.free(b.out)) }

// waitForRoom holds the container still while the disk is almost full: another program can fill it during a build of hours.
func (b *build) waitForRoom(ctx context.Context, idle time.Duration) {
	if b.room() >= leastRoom {
		return
	}
	if _, err := b.docker.ask(time.Minute, "pause", container); err != nil {
		return // (it is not running yet, or not any more)
	}
	b.ui.say("  Only %d GB of disk space are left, so the build waits. Make some room; it goes on by itself at %d GB.", b.room(), roomAgain)
	for ctx.Err() == nil && b.room() < roomAgain {
		b.docker.heard(idle)
		b.pause(ctx, 10*time.Second)
	}
	b.docker.ask(time.Minute, "unpause", container)
	if ctx.Err() == nil {
		b.ui.say("  There is room again. The build goes on.")
	}
}

// once runs the container one time. short: the computer ran short of memory and the container was stopped for it.
func (b *build) once(s step) (code int, short bool, err error) {
	limit := strconv.Itoa(b.gb) + "g"
	args := []string{"run", "--name", container, "--init", "--platform", platform, "--memory", limit, "--memory-swap", limit,
		"--mount", bind(b.source, "/proj", false), "--mount", mount("type=volume", "source="+volume, "target=/b")}
	if !s.network {
		args = append(args, "--network", "none")
	}
	for _, m := range s.mounts {
		args = append(args, "--mount", m)
	}
	if s.env != nil {
		for _, e := range s.env() {
			args = append(args, "--env", e)
		}
	}
	args = append(append(args, s.image), s.command()...)

	ctx, cancel := context.WithCancel(b.ctx)
	watched := make(chan struct{})
	defer func() { cancel(); <-watched }() // (the next step has a watch of its own)
	var low atomic.Bool
	go func() { // (says how far it is, and looks after the computer's memory and disk)
		defer close(watched)
		for bad := 0; ctx.Err() == nil; {
			b.pause(ctx, 3*time.Second)
			b.ui.beat()
			if bad++; freeMemory() >= lowMemory {
				bad = 0
			}
			if bad == 2 {
				low.Store(true)
				cancel()
			}
			b.waitForRoom(ctx, s.idle)
		}
	}()
	err = b.docker.stream(ctx, s.idle, nil, args...)
	var exit *exec.ExitError
	switch {
	case err == nil:
		return 0, false, nil
	case errors.As(err, &exit) && !low.Load():
		return exit.ExitCode(), false, err
	default:
		return -1, low.Load(), err
	}
}
