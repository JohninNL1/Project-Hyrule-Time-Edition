package main

import (
	"fmt"
	"os"
	"regexp"
	"strings"
	"sync"
	"time"
)

// ui writes what the person reads to the window and everything to the log file.
type ui struct {
	mu       sync.Mutex
	file     *os.File
	path     string
	step     string
	begun    time.Time
	progress string // how far the running step is, as it last said
	shown    string // what of it is in the window
	spoke    time.Time
	tail     []string // the last lines of the running step, shown when it fails
}

func openLog(path string) (*ui, error) {
	if info, err := os.Stat(path); err == nil && info.Size() > 20<<20 {
		os.Rename(path, path+".old")
	}
	f, err := os.OpenFile(path, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		return nil, err
	}
	u := &ui{file: f, path: path, spoke: time.Now()}
	u.detail("==== the builder starts, %s", time.Now().Format("2006-01-02 15:04"))
	return u, nil
}

func (u *ui) close() { u.file.Close() }

func (u *ui) write(window bool, text string) {
	fmt.Fprintf(u.file, "%s %s\n", time.Now().Format("15:04:05"), text)
	if window {
		fmt.Println(text)
		u.spoke = time.Now()
	}
}

func (u *ui) say(format string, a ...any) {
	u.mu.Lock()
	defer u.mu.Unlock()
	u.write(true, fmt.Sprintf(format, a...))
}

func (u *ui) detail(format string, a ...any) {
	u.mu.Lock()
	defer u.mu.Unlock()
	u.write(false, fmt.Sprintf(format, a...))
}

func (u *ui) begin(format string, a ...any) {
	u.mu.Lock()
	defer u.mu.Unlock()
	u.step, u.begun, u.progress, u.shown, u.tail = fmt.Sprintf(format, a...), time.Now(), "", "", nil
	u.write(true, fmt.Sprintf("\n[%s] %s", time.Now().Format("15:04"), u.step))
}

var compiled = regexp.MustCompile(`^\[[^\]]*\]\s+(\d+)%\s+(\d+)/(\d+) `)

// line takes one line of a container: headlines and notes go to the window, how far it is is kept, the rest is for the log.
func (u *ui) line(text string) {
	text = strings.TrimRight(text, "\r\n ")
	if text == "" {
		return
	}
	u.mu.Lock()
	defer u.mu.Unlock()
	if u.tail = append(u.tail, text); len(u.tail) > 25 {
		u.tail = u.tail[1:]
	}
	switch m := compiled.FindStringSubmatch(text); {
	case strings.HasPrefix(text, "@@ "):
		u.progress = text[3:]
		u.write(false, text)
	case m != nil:
		u.progress = fmt.Sprintf("%s of %s program files compiled", m[2], m[3])
		u.write(false, text)
	case strings.HasPrefix(text, "==> "):
		u.progress, u.shown = "", ""
		u.write(true, "  "+time.Now().Format("15:04")+"  "+text[4:])
	default:
		u.write(false, text)
	}
}

// beat says now and then that the work goes on: when a number has changed, once a minute; otherwise every ten minutes.
func (u *ui) beat() {
	u.mu.Lock()
	defer u.mu.Unlock()
	quiet := time.Since(u.spoke)
	switch {
	case u.progress != u.shown && quiet >= time.Minute:
		u.shown = u.progress
		u.write(true, "         "+u.progress)
	case quiet >= 10*time.Minute:
		text := "still working, " + since(u.begun) + " in this step"
		if u.progress != "" {
			text += ": " + u.progress
		}
		u.write(true, "         "+text)
	}
}

func (u *ui) last() string {
	u.mu.Lock()
	defer u.mu.Unlock()
	return "    " + strings.Join(u.tail, "\n    ")
}
