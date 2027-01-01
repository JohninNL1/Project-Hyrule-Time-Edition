// The builder of Project Hyrule: Time Edition, one program for macOS and Windows. It takes your own game file and makes the title folder
// for the PS5, from begin to end without questions in between: it finds or installs Docker, makes the tools, checks the game file, prepares
// the shaders, builds the title, checks what came out and says what to do on the PS5.
//
// All real work happens in a Linux container (ps5/container/), so both systems make the same title. Finished work stays in a Docker volume:
// a build that was stopped goes on where it was. docs/building.md explains it; the tests run the same flow against a stand-in for Docker.
package main

import (
	"bufio"
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"syscall"
	"time"
)

const usage = `Project Hyrule: Time Edition - builder

  hyrule-builder [GAME.nup] [options]   build the title for your PS5
  hyrule-builder check                  only check this computer, Docker and the files
  hyrule-builder guide                  show how to install the finished title on the PS5
  hyrule-builder clean                  delete the builder's work in Docker (tens of GB); the finished title stays

GAME.nup is your own copy of Ocarina of Time for Nintendo Switch 2, version 1.1.1. You can also put it beside this
program, or drag it into this window when it is asked for.

  --qssr FILE    your own libScePsmlMfsr2b.prx, copied from your PS5: 4K at 60 and the PS VR2 need it. A PS5 Pro does not use it
                 (PS5 Pro support is experimental and not tested)
  --out DIR      where the title goes (otherwise: the folder "PS5 title" beside this program)
  --yes          ask nothing: accept what has to be installed, and Docker's terms
  --jobs N       how many files are compiled at once (otherwise chosen from the processor and the memory)
  --memory GB    how much memory the build may use (otherwise chosen from the computer's memory)
`

type options struct {
	command, game, qssr, out string
	yes                      bool
	jobs, memory             int
}

func parse(args []string) (options, error) {
	o := options{command: "build"}
	flags := flag.NewFlagSet("hyrule-builder", flag.ContinueOnError)
	flags.SetOutput(io.Discard)
	flags.StringVar(&o.qssr, "qssr", "", "")
	flags.StringVar(&o.out, "out", "", "")
	flags.BoolVar(&o.yes, "yes", false, "")
	flags.IntVar(&o.jobs, "jobs", 0, "")
	flags.IntVar(&o.memory, "memory", 0, "")
	var words []string
	for len(args) > 0 { // (options may stand before and after the file)
		if err := flags.Parse(args); err != nil {
			if errors.Is(err, flag.ErrHelp) {
				o.command = "help"
				return o, nil
			}
			return o, err
		}
		if args = flags.Args(); len(args) > 0 {
			words, args = append(words, args[0]), args[1:]
		}
	}
	for _, word := range words {
		switch {
		case word == "check" || word == "clean" || word == "guide" || word == "help" || word == "build":
			o.command = word
		case o.game == "":
			o.game = word
		default:
			return o, fmt.Errorf("one game file at a time: %q and %q", o.game, word)
		}
	}
	if o.jobs < 0 || o.memory < 0 {
		return o, errors.New("--jobs and --memory take a number above 0")
	}
	return o, nil
}

func main() {
	code := run(os.Args[1:])
	if ownWindow() { // (started with a double click: the window would close with the last words in it)
		fmt.Print("\nPress Enter to close this window.")
		bufio.NewReader(os.Stdin).ReadString('\n')
	}
	os.Exit(code)
}

func run(args []string) int {
	o, err := parse(args)
	if err != nil {
		fmt.Fprintf(os.Stderr, "%v\n\n%s", err, usage)
		return 2
	}
	if o.command == "help" {
		fmt.Print(usage)
		return 0
	}
	home := programFolder()
	if o.out == "" {
		o.out = filepath.Join(home, outName)
	}
	if o.out, err = filepath.Abs(o.out); err != nil {
		fmt.Fprintln(os.Stderr, err)
		return 1
	}
	if o.command == "guide" {
		place := filepath.Join(o.out, titleID)
		if !exists(filepath.Join(place, "eboot.bin")) {
			fmt.Printf("There is no finished title in %s yet. This is what to do when there is one:\n\n", o.out)
		}
		fmt.Print(guideText(place, exists(filepath.Join(place, "psml"))))
		return 0
	}
	log, err := openLog(filepath.Join(home, "hyrule-builder.log"))
	if err != nil {
		fmt.Fprintln(os.Stderr, "This folder cannot be written. Move the builder to a folder of your own and start it again:", err)
		return 1
	}
	defer log.close()
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	b := &build{options: o, ui: log, home: home, docker: &docker{ui: log}, ctx: ctx, pause: pause, free: freeDisk, total: func() int { return int(totalMemory() / 1e9) },
		ask: asker(os.Stdin, terminal(os.Stdin) && !o.yes)}
	started := time.Now()
	switch o.command {
	case "clean":
		err = b.clean()
	default:
		err = b.all(o.command == "check")
	}
	switch {
	case err == nil:
		log.detail("finished after %s", since(started))
		return 0
	case ctx.Err() != nil:
		log.say("\nStopped. Nothing is lost: start the builder again and it goes on where it was.")
		return 130
	default:
		log.say("\nTHE BUILDER STOPPED: %v\n\nEverything it did is in %s", err, log.path)
		return 1
	}
}

// asker returns what puts a question to the person at the computer; "" when nobody is asked.
func asker(in io.Reader, there bool) func(string) string {
	lines := bufio.NewReader(in)
	return func(question string) string {
		if !there {
			return ""
		}
		fmt.Print("\n" + question + " ")
		answer, _ := lines.ReadString('\n')
		return strings.TrimSpace(answer)
	}
}

// pause waits, and is over at once when the builder is stopped.
func pause(ctx context.Context, d time.Duration) {
	select {
	case <-ctx.Done():
	case <-time.After(d):
	}
}

func terminal(f *os.File) bool {
	info, err := f.Stat()
	return err == nil && info.Mode()&os.ModeCharDevice != 0
}

func since(t time.Time) string {
	d := time.Since(t).Round(time.Minute)
	if d < time.Minute {
		return "less than a minute"
	}
	if d < time.Hour {
		return fmt.Sprintf("%d min", int(d.Minutes()))
	}
	return fmt.Sprintf("%d h %02d min", int(d.Hours()), int(d.Minutes())%60)
}
