package main

import (
	"context"
	"encoding/csv"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"
)

// The tests run the builder against a stand-in for Docker: this same test program, which answers as docker does and keeps what it was asked.
func TestMain(m *testing.M) {
	if folder := os.Getenv("HYRULE_FAKE_DOCKER"); folder != "" && len(os.Args) > 1 && !strings.HasPrefix(os.Args[1], "-test.") {
		os.Exit(fakeDocker(folder, os.Args[1:]))
	}
	door = "127.0.0.1:47340"
	os.Exit(m.Run())
}

// fakeDocker: FOLDER/calls has every call; FOLDER/<script> the outcomes of that script's next runs, one a line (nothing: it works).
func fakeDocker(folder string, args []string) int {
	call := strings.Join(args, " ")
	f, _ := os.OpenFile(filepath.Join(folder, "calls"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	fmt.Fprintln(f, call)
	f.Close()
	next := func(name string) string {
		path := filepath.Join(folder, name)
		text, _ := os.ReadFile(path)
		line, rest, _ := strings.Cut(string(text), "\n")
		os.WriteFile(path, []byte(rest), 0o644)
		return line
	}
	state := filepath.Join(folder, "state")
	switch {
	case strings.HasPrefix(call, "version"):
		if exists(filepath.Join(folder, "asleep")) {
			fmt.Fprintln(os.Stderr, "Cannot connect to the Docker daemon")
			if next("naps") == "" {
				os.Remove(filepath.Join(folder, "asleep"))
			}
			return 1
		}
		if strings.Contains(call, "Arch") {
			fmt.Println("amd64")
		} else {
			fmt.Println("linux")
		}
	case strings.HasPrefix(call, "info"):
		fmt.Println("10 24000000000")
	case strings.HasPrefix(call, "image inspect"):
		if !exists(filepath.Join(folder, "image")) {
			return 1
		}
	case args[0] == "pull":
		if next("pull") != "" {
			return 1
		}
	case args[0] == "build":
		io.Copy(io.Discard, os.Stdin)
		if next("build") != "" {
			fmt.Println("E: Failed to fetch")
			return 1
		}
		os.WriteFile(filepath.Join(folder, "image"), nil, 0o644)
	case args[0] == "inspect":
		text, err := os.ReadFile(state)
		if err != nil {
			return 1
		}
		fmt.Print(string(text))
	case args[0] == "rm":
		os.Remove(state)
	case args[0] == "run" && strings.Contains(call, "vendor_id"):
		fmt.Println("vendor_id\t: VirtualApple")
	case args[0] == "run":
		os.WriteFile(state, []byte("false false"), 0o644)
		script := ""
		for _, a := range args {
			if name := filepath.Base(a); strings.HasPrefix(a, "/proj/ps5/container/") {
				script = name
			}
		}
		fmt.Println("==> " + script + " at work")
		switch outcome := next(script); outcome {
		case "":
		case "memory":
			os.WriteFile(state, []byte("true false"), 0o644)
			return 137
		case "docker stops":
			os.Remove(state)
			os.WriteFile(filepath.Join(folder, "asleep"), nil, 0o644)
			return 125
		case "goes on after a pause":
			for n := 0; n < 1000; n++ {
				if text, _ := os.ReadFile(filepath.Join(folder, "calls")); strings.Contains(string(text), "\nunpause ") {
					return 0
				}
				time.Sleep(5 * time.Millisecond)
			}
			return 1
		case "wrong game":
			fmt.Println("check: this .nup is another game")
			return 3
		default:
			fmt.Println(outcome)
			return 1
		}
		if script == "title.sh" {
			fmt.Println("[=====     ]  50% 5/10 host/hos_main.c (3 s; 0m03s so far)")
			fakeTitle(filepath.Join(mounted(args, "/out"), titleID), strings.Contains(call, "PS5_QSSR_PRX=/game/qssr.prx") && !exists(filepath.Join(folder, "another module")))
		}
	}
	return 0
}

// mounted finds what a container's folder is on this computer, as Docker reads it
func mounted(args []string, target string) string {
	for i, a := range args {
		if a != "--mount" {
			continue
		}
		fields, _ := csv.NewReader(strings.NewReader(args[i+1])).Read()
		source, here := "", false
		for _, field := range fields {
			if v, ok := strings.CutPrefix(field, "source="); ok {
				source = v
			}
			here = here || field == "target="+target
		}
		if here {
			return source
		}
	}
	return ""
}

func fakeTitle(folder string, qssr bool) {
	names := wanted
	if qssr {
		names = append(append([]string{}, wanted...), "psml/"+qssrName)
	}
	for _, name := range names {
		path := filepath.Join(folder, filepath.FromSlash(name))
		os.MkdirAll(filepath.Dir(path), 0o755)
		os.WriteFile(path, []byte("new"), 0o644)
	}
}

type try struct {
	*testing.T
	fake, home, game string
	b                *build
	waited           time.Duration
}

func start(t *testing.T) *try {
	d := t.TempDir()
	x := &try{T: t, fake: filepath.Join(d, "fake"), home: filepath.Join(d, "a folder, with a comma"), game: filepath.Join(d, "My Game.nup")}
	container := filepath.Join(x.home, "source", "ps5", "container")
	for _, folder := range []string{x.fake, container} {
		if err := os.MkdirAll(folder, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	os.WriteFile(filepath.Join(container, "title.sh"), nil, 0o644)
	os.WriteFile(filepath.Join(container, "Dockerfile"), []byte("FROM x\n"), 0o644)
	os.WriteFile(filepath.Join(x.home, "source", "VERSION"), []byte("v1.0.0\n"), 0o644)
	f, err := os.Create(x.game)
	if err == nil {
		err = f.Truncate(leastGame + 1)
		f.Close()
	}
	if err != nil {
		t.Fatal(err)
	}
	me, _ := os.Executable()
	t.Setenv("HYRULE_FAKE_DOCKER", x.fake)
	t.Setenv("HYRULE_DOCKER", me)
	t.Setenv("PATH", os.Getenv("PATH"))
	log, err := openLog(filepath.Join(d, "log"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(log.close)
	x.b = &build{options: options{game: x.game, out: filepath.Join(x.home, outName)}, ui: log, home: x.home, docker: &docker{ui: log}, ctx: context.Background(),
		ask: func(string) string { return "" }, free: func(string) int { return 500 }, total: func() int { return 48 },
		pause: func(ctx context.Context, d time.Duration) { x.waited += d; pause(ctx, min(d, 2*time.Millisecond)) }}
	return x
}

func (x *try) outcomes(script string, lines ...string) {
	os.WriteFile(filepath.Join(x.fake, script), []byte(strings.Join(lines, "\n")+"\n"), 0o644)
}
func (x *try) calls(with string) (found []string) {
	text, _ := os.ReadFile(filepath.Join(x.fake, "calls"))
	for _, line := range strings.Split(string(text), "\n") {
		if strings.Contains(line, with) {
			found = append(found, line)
		}
	}
	return found
}
func (x *try) works() {
	x.Helper()
	if err := x.b.all(false); err != nil {
		x.Fatal(err)
	}
	if err := checkTitle(filepath.Join(x.b.out, titleID), false); err != nil {
		x.Fatal(err)
	}
}
func (x *try) fails(words ...string) {
	x.Helper()
	err := x.b.all(false)
	if err == nil {
		x.Fatal("it did not fail")
	}
	for _, w := range words {
		if !strings.Contains(err.Error(), w) {
			x.Fatalf("%q is not in: %v", w, err)
		}
	}
}

func TestWholeBuild(t *testing.T) {
	x := start(t)
	x.works()
	var order []string
	for _, call := range x.calls("run --name") {
		order = append(order, filepath.Base(strings.Fields(call[strings.Index(call, "/proj/ps5/container/"):])[0]))
		if !strings.Contains(call, "--memory ") || !strings.Contains(call, "target=/proj,readonly") {
			t.Fatal("no memory limit, or the source can be changed: " + call)
		}
	}
	if got := strings.Join(order, " "); got != "check-game.sh check-shaders.py deps.sh title.sh" {
		t.Fatal(got)
	}
	if len(x.calls("PS5_QSSR=1")) != 1 || len(x.calls("PS5_QSSR_PRX")) != 0 || len(x.calls("pull --platform linux/amd64 johninnl/amdllpc:latest")) != 1 {
		t.Fatal("not the calls that were expected")
	}
	guide, err := os.ReadFile(filepath.Join(x.b.out, "HOW TO INSTALL.txt"))
	for _, w := range []string{"oot.nup", "/data/homebrew/PPSA93339/", "Project Hyrule: Time Edition", "L1 + R1"} {
		if err != nil || !strings.Contains(string(guide), w) {
			t.Fatalf("the guide does not say %q", w)
		}
	}
	if exists(filepath.Join(x.b.out, ".new")) {
		t.Fatal("the working folder was left")
	}
}

// a newer build takes the place of the older one, and the game file that the person put there stays
func TestSecondBuild(t *testing.T) {
	x := start(t)
	x.works()
	place := filepath.Join(x.b.out, titleID)
	os.WriteFile(filepath.Join(place, gameName), []byte("my game"), 0o644)
	os.WriteFile(filepath.Join(place, "eboot.bin"), []byte("old"), 0o644)
	x.works()
	game, _ := os.ReadFile(filepath.Join(place, gameName))
	eboot, _ := os.ReadFile(filepath.Join(place, "eboot.bin"))
	if string(game) != "my game" || string(eboot) != "new" {
		t.Fatalf("%q %q", game, eboot)
	}
	// something the builder did not make is never deleted
	os.MkdirAll(filepath.Join(place, "user"), 0o755)
	os.WriteFile(filepath.Join(place, "user", "save"), []byte("forty hearts"), 0o644)
	x.works()
	if text, _ := os.ReadFile(filepath.Join(place+" before 1", "user", "save")); string(text) != "forty hearts" || exists(filepath.Join(place, "user")) {
		t.Fatal("the save is gone")
	}
	if text, _ := os.ReadFile(filepath.Join(place, gameName)); string(text) != "my game" {
		t.Fatal("the game file did not come along")
	}
}

func TestTriesAgain(t *testing.T) {
	x := start(t)
	x.outcomes("pull", "no route", "no route")
	x.outcomes("build", "no route")
	x.outcomes("deps.sh", "curl: (56) connection reset", "curl: (56) connection reset")
	x.works()
	if n := len(x.calls("deps.sh")); n != 3 {
		t.Fatal(n)
	}
	if x.waited < time.Minute {
		t.Fatal("it did not wait between the attempts")
	}
}

func TestShaderCheckDoesNotStopTheBuild(t *testing.T) {
	x := start(t)
	x.outcomes("check-shaders.py", "79 of 80", "79 of 80")
	x.works()
}

func TestGivesUpAndSaysWhy(t *testing.T) {
	x := start(t)
	x.outcomes("deps.sh", "a", "b", "c", "d", "the driver archive is another one")
	x.fails("5 attempts", "the driver archive is another one")
	if len(x.calls("title.sh")) != 0 {
		t.Fatal("it went on")
	}
}

func TestWrongGameIsNotTriedAgain(t *testing.T) {
	x := start(t)
	x.outcomes("check-game.sh", "wrong game")
	x.fails("cannot be used", "another game")
	if n := len(x.calls("check-game.sh")); n != 1 {
		t.Fatal(n)
	}
}

func TestLessAtOnceAfterRunningOutOfMemory(t *testing.T) {
	x := start(t)
	x.b.docker.exe, x.b.memory = "", 20
	x.outcomes("title.sh", "memory", "memory")
	x.works()
	var jobs []string
	for _, call := range x.calls("title.sh") {
		fields := strings.Fields(call)
		for i, f := range fields {
			if f == "--jobs" {
				jobs = append(jobs, fields[i+1])
			}
		}
	}
	if got := strings.Join(jobs, " "); got != "8 4 2" {
		t.Fatal(got)
	}
}

func TestDockerStopsHalfway(t *testing.T) {
	x := start(t)
	started := 0
	launch = func() error { started++; return nil }
	defer func() { launch = startDocker }()
	x.outcomes("title.sh", "docker stops")
	x.outcomes("naps", "z", "z")
	x.works()
	if n := len(x.calls("title.sh")); n != 2 || started != 1 {
		t.Fatal(n, started)
	}
}

func TestStops(t *testing.T) {
	x := start(t)
	ctx, stop := context.WithCancel(context.Background())
	x.b.ctx = ctx
	wait := x.b.pause
	x.b.pause = func(c context.Context, d time.Duration) { wait(c, d); stop() } // (Ctrl+C during a wait)
	x.outcomes("deps.sh", "a", "b", "c", "d")
	if err := x.b.all(false); err == nil || ctx.Err() == nil {
		t.Fatal(err)
	}
	if len(x.calls("title.sh")) != 0 {
		t.Fatal("it went on")
	}
}

func TestSmallComputer(t *testing.T) {
	x := start(t)
	x.b.total = func() int { return 7 }
	x.fails("this computer has 7 GB", "16 GB")
	if err := x.b.all(false); moreMemory != "" && strings.Contains(err.Error(), moreMemory) {
		t.Fatalf("more memory for Docker does not help here: %v", err)
	}
}

func TestAsksForRoomFirst(t *testing.T) {
	x := start(t)
	x.b.free = func(string) int { return 20 }
	x.fails("free disk space")
	x = start(t)
	x.b.memory = 4
	x.fails("GB of memory")
	if len(x.calls("run ")) != 0 {
		t.Fatal("work was started")
	}
}

// Another program fills the disk while the build runs
func TestWaitsForDiskSpace(t *testing.T) {
	x := start(t)
	x.outcomes("deps.sh", "goes on after a pause")
	asked := 0
	x.b.free = func(string) int {
		if len(x.calls("deps.sh")) == 0 {
			return 500
		}
		if asked++; asked < 12 {
			return leastRoom - 1
		}
		return roomAgain
	}
	x.works()
	if len(x.calls("deps.sh")) != 1 || len(x.calls("unpause "+container)) != 1 || len(x.calls("pause "+container)) != 2 { // ("unpause" has "pause" in it)
		t.Fatal(x.calls(""))
	}
}

func TestFindGame(t *testing.T) {
	x := start(t)
	none := func(string) string { return "" }
	dir := filepath.Dir(x.game)
	if got, err := findGame("", []string{x.home, dir, dir}, none); err != nil || got != x.game {
		t.Fatal(got, err)
	}
	second := filepath.Join(dir, "Other.NUP")
	os.Link(x.game, second)
	if _, err := findGame("", []string{dir}, none); err == nil || !strings.Contains(err.Error(), "more than one") {
		t.Fatal(err)
	}
	answers := []string{filepath.Join(dir, "absent.nup"), `"` + second + `"`}
	if got, err := findGame("", []string{dir}, func(string) string { a := answers[0]; answers = answers[1:]; return a }); err != nil || got != second {
		t.Fatal(got, err)
	}
	if _, err := findGame("", nil, none); err == nil || !strings.Contains(err.Error(), "no game file") {
		t.Fatal(err)
	}
	small := filepath.Join(dir, "small.nup")
	os.WriteFile(small, []byte("x"), 0o644)
	for _, bad := range []string{small, dir, filepath.Join(dir, "log")} {
		if _, err := findGame(bad, nil, none); err == nil {
			t.Fatal(bad)
		}
	}
	if runtime.GOOS != "windows" {
		if got := typed(strings.ReplaceAll(x.game, " ", `\ `) + " "); got != x.game {
			t.Fatal(got)
		}
	} else if got := typed(`& "C:\My Games\oot.nup"`); got != `C:\My Games\oot.nup` {
		t.Fatal(got)
	}
}

func TestFindQSSR(t *testing.T) {
	d := t.TempDir()
	if got, err := findQSSR("", []string{d}); got != "" || err != nil {
		t.Fatal(got, err)
	}
	path := filepath.Join(d, qssrName)
	for _, n := range []int{927782, 930010, 969078, 973174} { // (backports, a dump, one with padding: the build looks into it, not this)
		os.WriteFile(path, make([]byte, n), 0o644)
		if got, err := findQSSR("", []string{d}); got != path || err != nil {
			t.Fatal(n, got, err)
		}
	}
	if _, err := findQSSR(d, nil); err == nil {
		t.Fatal("a folder was taken")
	}
	if _, err := findQSSR(filepath.Join(d, "absent"), nil); err == nil {
		t.Fatal("an absent file was taken")
	}
}

// Any copy of the module is handed to the build. When the build leaves it out, the title is still made, and the guide does not promise QSSR.
func TestBuildWithQSSR(t *testing.T) {
	for _, used := range []bool{true, false} {
		x := start(t)
		x.b.qssr = filepath.Join(x.home, "a backport.prx")
		os.WriteFile(x.b.qssr, []byte("some bytes"), 0o644)
		if !used {
			os.WriteFile(filepath.Join(x.fake, "another module"), nil, 0o644)
		}
		x.works()
		if len(x.calls("PS5_QSSR_PRX=/game/qssr.prx")) != 1 {
			t.Fatal("the build was not given the module")
		}
		guide, _ := os.ReadFile(filepath.Join(x.b.out, "HOW TO INSTALL.txt"))
		if strings.Contains(string(guide), "Base/Slim with QSSR") != used {
			t.Fatalf("used %v, and the guide says: %s", used, guide)
		}
	}
}

func TestOnlyOneAtATime(t *testing.T) {
	first, err := onlyOne()
	if err != nil {
		t.Skip(err)
	}
	if _, err := onlyOne(); err == nil {
		t.Fatal("a second builder started")
	}
	first()
	again, err := onlyOne()
	if err != nil {
		t.Fatal(err)
	}
	again()
}

func TestOptions(t *testing.T) {
	o, err := parse([]string{"my game.nup", "--qssr", "x.prx", "--jobs", "4", "--yes"})
	if err != nil || o.command != "build" || o.game != "my game.nup" || o.qssr != "x.prx" || o.jobs != 4 || !o.yes {
		t.Fatal(o, err)
	}
	if o, _ := parse([]string{"check"}); o.command != "check" {
		t.Fatal(o)
	}
	for _, bad := range [][]string{{"a.nup", "b.nup"}, {"--jobs", "-1"}, {"--nonsense"}} {
		if _, err := parse(bad); err == nil {
			t.Fatal(bad)
		}
	}
	for _, c := range [][3]int{{12, 24, 8}, {14, 24, 8}, {16, 8, 8}, {16, 16, 8}, {32, 24, 16}, {48, 24, 19}, {64, 32, 25}, {128, 20, 20}} {
		if got := share(c[0], c[1]); got != c[2] {
			t.Fatal(c, got)
		}
	}
}

func TestDownloadGoesOn(t *testing.T) {
	text := strings.Repeat("Hyrule ", 1000)
	at, asked := serve(t, text)
	x := start(t)
	path := filepath.Join(t.TempDir(), "file")
	os.WriteFile(path, []byte(text[:3000]), 0o644)
	if err := more(context.Background(), x.b.ui, at, path); err != nil {
		t.Fatal(err)
	}
	if got, _ := os.ReadFile(path); string(got) != text || *asked != "bytes=3000-" {
		t.Fatal(len(got), *asked)
	}
}
