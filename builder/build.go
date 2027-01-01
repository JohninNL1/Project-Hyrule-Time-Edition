package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"runtime"
	"strconv"
	"strings"
	"time"
)

const (
	container     = "project-hyrule-builder"
	volume        = "project-hyrule-build"
	toolsImage    = "project-hyrule-build"
	shadersImage  = "johninnl/amdllpc:latest"
	platform      = "linux/amd64"
	needWork      = 55 // GB free for a build from nothing: Docker's volume and images took 48 (2026-12-31)
	needTitle     = 18 // GB for the finished title
	leastMemory   = 8  // GB for the build's container
	leastComputer = 12 // GB: one with 16 that keeps some for its graphics shows less
)

type build struct {
	options
	ui     *ui
	docker *docker
	ctx    context.Context
	pause  func(context.Context, time.Duration)
	free   func(string) int // GB free where a folder is
	total  func() int       // GB of memory in this computer
	ask    func(string) string

	home, source string
	image        string
	cpus, gb     int // what the containers may use
	share        int // 1; 2, 4...: a part of the jobs, after a step ran out of memory
}

func (b *build) all(checkOnly bool) error {
	version := "?"
	source, err := sourceFolder(b.home)
	if err != nil {
		return err
	}
	b.source = source
	if text, err := os.ReadFile(filepath.Join(source, "VERSION")); err == nil {
		version = strings.TrimSpace(string(text))
	}
	b.ui.say("Project Hyrule: Time Edition %s - builder for the PS5", version)
	unlock, err := onlyOne()
	if err != nil {
		return err
	}
	defer unlock()

	// everything that needs a person comes first; after this nothing is asked
	folders := []string{b.home, source}
	if b.game, err = findGame(b.game, folders, b.ask); err != nil && !(checkOnly && b.game == "") {
		return err
	} else if err != nil {
		b.ui.say("Game file: none yet. %v", err)
	} else {
		b.ui.say("Game file: %s", b.game)
	}
	if b.qssr, err = findQSSR(b.qssr, append(folders, filepath.Dir(b.game))); err != nil {
		return err
	}
	if b.qssr != "" {
		b.ui.say("QSSR module: %s", b.qssr)
	} else {
		b.ui.say("QSSR module: none. FSR 4 scales the picture up, the top mode is 4K at 30, and a PS VR2 cannot be used. For 4K at 60 and the\nPS VR2, put %s from your own PS5 beside this program and build again.", qssrName)
	}
	b.ui.say("PS5 Pro: the title uses the Pro's own upscaler (PSSR). That is experimental and not tested on a console.")
	b.ui.say("The title goes to: %s", filepath.Join(b.out, titleID))
	if err := b.ready(); err != nil {
		return err
	}
	if checkOnly {
		b.ui.say("\nThis computer can build the title: %d processors and %d GB of memory for it.", b.cpus, b.gb)
		return nil
	}
	b.ui.say("\nEverything is there. From here on the builder needs no one: the first build takes some hours, a later one much less.\nThe computer stays awake. Close this window or press Ctrl+C to stop; the next start goes on where it was.")
	awake := keepAwake()
	defer awake()
	defer b.docker.ask(time.Minute, "rm", "-f", container)
	if err := b.steps(); err != nil {
		return err
	}
	return nil
}

// ready: Docker is there, runs, can do this work, and there is room for it
func (b *build) ready() error {
	b.ui.begin("Docker")
	if !b.docker.find() {
		if b.ask(dockerQuestion) == "" && !b.yes {
			return errors.New("Docker Desktop is needed and is not installed. Install it from https://www.docker.com/products/docker-desktop and start the builder again, or use --yes to let the builder install it")
		}
		b.ui.say("Installing Docker Desktop")
		if err := installDocker(b.ctx, b.ui); err != nil {
			return fmt.Errorf("Docker Desktop could not be installed: %v. Install it from https://www.docker.com/products/docker-desktop and start the builder again", err)
		}
		if !b.docker.find() {
			return errors.New("Docker Desktop is installed. Restart the computer and start the builder again")
		}
	}
	if err := b.wake(); err != nil {
		return err
	}
	// (an earlier builder that was ended the hard way may have left its container at work)
	b.docker.ask(time.Minute, "rm", "-f", container)
	if kind, err := b.docker.ask(time.Minute, "version", "--format", "{{.Server.Arch}}"); runtime.GOOS == "windows" && err == nil && kind != "amd64" {
		return fmt.Errorf("this build needs a PC with an Intel or AMD processor; Docker here runs on %s", kind)
	}
	cpus, gb, err := b.docker.room()
	if err != nil {
		return err
	}
	total := b.total()
	b.cpus, b.gb = cpus, share(total, gb)
	if b.memory > 0 {
		b.gb = min(b.memory, gb)
	}
	if b.share == 0 {
		b.share = 1
	}
	if b.memory == 0 && total > 0 && total < leastComputer {
		return fmt.Errorf("this computer has %d GB of memory, and the build needs one with 16 GB or more", total)
	}
	if b.gb < leastMemory {
		return fmt.Errorf("the build needs %d GB of memory in Docker; this computer has %d GB and Docker may use %d. %s", leastMemory, total, gb, moreMemory)
	}
	old, _ := b.docker.ask(time.Minute, "volume", "ls", "--quiet", "--filter", "name=^"+volume+"$")
	if err := os.MkdirAll(b.out, 0o755); err != nil {
		return fmt.Errorf("the folder %s cannot be made: %v", b.out, err)
	}
	work, title := b.free(dockerDisk()), b.free(b.out)
	b.ui.detail("%d processors, %d of %d GB of memory, %d GB free for Docker, %d GB free for the title", b.cpus, b.gb, total, work, title)
	need := needWork
	if sameDisk(dockerDisk(), b.out) {
		need += needTitle
	} else if title < needTitle {
		return fmt.Errorf("the title needs %d GB; %s has %d GB free", needTitle, b.out, title)
	}
	if old == "" && work < need {
		return fmt.Errorf("a first build needs %d GB of free disk space; there are %d GB. Make some room and start the builder again", need, work)
	} else if old != "" && work < needTitle+10 {
		return fmt.Errorf("the build needs at least %d GB of free disk space to go on; there are %d GB", needTitle+10, work)
	}
	return b.emulation()
}

// share is how many GB the build takes: half of a small computer (and what it needs at the least), less of a large one, never more than Docker has
func share(total, docker int) int {
	want := max(leastMemory, total/2)
	if total > 32 {
		want = max(16, total*4/10)
	}
	return min(want, docker)
}

var launch = startDocker // (the tests have none to start)

// wake starts Docker when it is not running and waits until it answers
func (b *build) wake() error {
	err := b.docker.running()
	if err == nil {
		return nil
	}
	if errors.Is(err, errWindowsContainers) {
		linuxContainers()
	} else {
		b.ui.say("Starting Docker. The first time it can take some minutes, and Docker may show a window with its terms: accept them.")
		if err := launch(); err != nil {
			b.ui.detail("docker did not start: %v", err)
		}
	}
	for waited := 0; waited < 10*60; waited += 5 {
		b.pause(b.ctx, 5*time.Second)
		if b.ctx.Err() != nil {
			return b.ctx.Err()
		}
		if err = b.docker.running(); err == nil {
			return nil
		}
		if waited == 120 {
			b.ui.say("Docker is still starting. Look at its window: it may wait for an answer.")
			launch()
		}
	}
	return fmt.Errorf("Docker does not run (%v). Start Docker Desktop yourself, wait until it says it is running, and start the builder again", err)
}

// emulation: on a Mac with an Apple chip the tools run through Rosetta. Docker's other way (QEMU) is many times slower and its compilers fail.
func (b *build) emulation() error {
	if err := b.pull(); err != nil {
		return err
	}
	if runtime.GOOS != "darwin" || os.Getenv("HYRULE_NO_ROSETTA_CHECK") != "" {
		return nil
	}
	fast := func() (bool, error) {
		out, err := b.docker.ask(3*time.Minute, "run", "--rm", "--platform", platform, "--network", "none", shadersImage, "grep", "-m1", "vendor_id", "/proc/cpuinfo")
		return strings.Contains(out, "GenuineIntel") || strings.Contains(out, "AuthenticAMD") && !appleChip() || strings.Contains(out, "VirtualApple"), err
	}
	good, err := fast()
	if good {
		return nil
	}
	b.ui.detail("Rosetta is not used: %v", err)
	const byHand = "In Docker Desktop, open Settings, General, and turn on \"Use Rosetta for x86_64/amd64 emulation on Apple Silicon\". Then start the builder again"
	if !b.yes && b.ask("Docker has to use Rosetta for this build, and that is switched off. May the builder switch it on and restart Docker? [y/n]") != "y" {
		return errors.New("Docker does not use Rosetta. " + byHand)
	}
	b.ui.say("Switching Rosetta on in Docker, and restarting it")
	if err := useRosetta(b.docker); err != nil {
		return fmt.Errorf("Rosetta could not be switched on (%v). %s", err, byHand)
	}
	if err := b.wake(); err != nil {
		return err
	}
	if good, err = fast(); !good {
		return fmt.Errorf("Docker still does not use Rosetta (%v). %s", err, byHand)
	}
	return nil
}

// pull gets the image with AMD's shader compiler; an older copy that is there will do when the internet does not
func (b *build) pull() error {
	err := b.tries(5, func() error {
		return b.docker.stream(b.ctx, time.Hour, nil, "pull", "--platform", platform, shadersImage)
	})
	if err == nil || b.ctx.Err() != nil {
		return b.ctx.Err()
	}
	if _, there := b.docker.ask(time.Minute, "image", "inspect", "--format", "{{.Id}}", shadersImage); there == nil {
		b.ui.say("%s could not be renewed; the copy that is here is used", shadersImage)
		return nil
	}
	return fmt.Errorf("%s could not be downloaded: %v", shadersImage, err)
}

func (b *build) tries(most int, try func() error) (err error) {
	for n := 1; n <= most; n++ {
		if err = try(); err == nil || b.ctx.Err() != nil {
			return err
		}
		b.ui.detail("attempt %d of %d: %v", n, most, err)
		if n < most {
			b.pause(b.ctx, time.Duration(n)*20*time.Second)
			if b.docker.running() != nil {
				b.wake()
			}
		}
	}
	return err
}

// tools makes the Linux image with the compilers, once for every version of its recipe
func (b *build) tools() error {
	recipe, err := os.Open(filepath.Join(b.source, "ps5", "container", "Dockerfile"))
	if err != nil {
		return err
	}
	recipe.Close()
	text, err := os.ReadFile(recipe.Name())
	if err != nil {
		return err
	}
	text = []byte(strings.ReplaceAll(string(text), "\r\n", "\n"))
	sum := sha256.Sum256(text)
	b.image = toolsImage + ":" + hex.EncodeToString(sum[:6])
	if _, err := b.docker.ask(time.Minute, "image", "inspect", "--format", "{{.Id}}", b.image); err == nil {
		return nil
	}
	err = b.tries(4, func() error {
		return b.docker.stream(b.ctx, 40*time.Minute, strings.NewReader(string(text)), "build", "--progress", "plain", "--platform", platform, "-t", b.image, "-")
	})
	if err != nil && b.ctx.Err() == nil {
		return fmt.Errorf("the build tools could not be made: %v\n%s", err, b.ui.last())
	}
	return err
}

func (b *build) jobs(most int) int {
	if b.options.jobs > 0 {
		most = min(most, b.options.jobs)
	}
	return max(1, min(most, b.cpus-2)/b.share)
}

func (b *build) steps() error {
	b.ui.begin("1 of 6: the build tools (about 3 GB to download the first time)")
	if err := b.tools(); err != nil {
		return err
	}
	bash := func(script string, more ...string) func() []string {
		return func() []string { return append([]string{"bash", "/proj/ps5/container/" + script}, more...) }
	}
	game := bind(b.game, "/game/game.nup", false)

	b.ui.begin("2 of 6: your game file is checked, all of it that the build reads (some minutes)")
	err := b.run(step{image: b.image, mounts: []string{game}, command: bash("check-game.sh", "/game/game.nup"), tries: 3, idle: 3 * time.Hour,
		final: map[int]string{3: "this game file cannot be used:"}})
	if err != nil {
		return err
	}

	b.ui.begin("3 of 6: the renderer's own shaders are compiled for the PS5's graphics chip (%s)", shadersImage)
	err = b.run(step{image: shadersImage, command: func() []string { return []string{"python3", "-I", "/proj/ps5/container/check-shaders.py"} }, tries: 2, idle: time.Hour})
	if b.ctx.Err() != nil {
		return err
	} else if err != nil { // (the title's own shaders come from the driver's compiler, later: that one decides)
		b.ui.say("  Not all of them compiled with this tool. The build goes on: the PS5's own compiler checks them again in step 5.\n%s", b.ui.last())
	}

	b.ui.begin("4 of 6: the PS5 SDK, the graphics driver and the libraries, from their source code (about an hour the first time)")
	err = b.run(step{image: b.image, network: true, tries: 5, idle: 3 * time.Hour, command: bash("deps.sh"),
		env: func() []string { return []string{"JOBS=" + strconv.Itoa(b.jobs(b.gb))} }})
	if err != nil {
		return err
	}

	b.ui.begin("5 of 6: the game is translated, its shaders are prepared and the title is built (some hours the first time)")
	made := filepath.Join(b.out, ".new")
	if err := os.RemoveAll(made); err != nil {
		return fmt.Errorf("the folder of a build that was stopped cannot be emptied: %v", err)
	}
	if err := os.MkdirAll(made, 0o755); err != nil {
		return err
	}
	mounts := []string{game, bind(made, "/out", true)}
	// (PS5_QSSR=1 compiles the native upscaler path on every build: system PSSR on PS5 Pro, and Base QSSR when the owner's
	// module is present; PS5_QSSR_PRX stages that module only when it was supplied)
	env := func() []string {
		return []string{"PS5_PREPARE_JOBS=" + strconv.Itoa(b.jobs(min(16, b.gb*2/5))), "PS5_QSSR=1"}
	}
	if b.qssr != "" {
		mounts = append(mounts, bind(b.qssr, "/game/qssr.prx", false))
		plain := env
		env = func() []string { return append(plain(), "PS5_QSSR_PRX=/game/qssr.prx") }
	}
	err = b.run(step{image: b.image, network: true, mounts: mounts, env: env, tries: 4, idle: 8 * time.Hour,
		command: func() []string {
			return bash("title.sh", "/game/game.nup", "--jobs", strconv.Itoa(b.jobs(b.gb*10/18)), "--out", "/out")()
		}})
	if err != nil {
		return err
	}

	b.ui.begin("6 of 6: the finished title is checked and put in its place")
	folder := filepath.Join(made, titleID)
	qssr := exists(filepath.Join(folder, "psml", qssrName))
	if err := checkTitle(folder, qssr); err != nil {
		return err
	}
	if b.qssr != "" && !qssr {
		b.ui.say("  The title is made without QSSR: %s is not a module it can use. The log says why, after \"QSSR module:\".\n  FSR 4 scales the picture up instead.", b.qssr)
	}
	kept, err := publish(folder, b.out)
	if err != nil {
		return fmt.Errorf("the title is ready in %s, but could not be put in its place: %v", folder, err)
	}
	os.RemoveAll(made)
	if kept != "" {
		b.ui.say("  The folder that was there held other files too. It is kept as %s", kept)
	}
	place := filepath.Join(b.out, titleID)
	text := guideText(place, qssr)
	if err := os.WriteFile(filepath.Join(b.out, "HOW TO INSTALL.txt"), []byte(strings.ReplaceAll(text, "\n", newline)), 0o644); err != nil {
		b.ui.detail("the guide was not written: %v", err)
	}
	b.ui.say("\n%s", text)
	return nil
}

func (b *build) clean() error {
	unlock, err := onlyOne()
	if err != nil {
		return err
	}
	defer unlock()
	if !b.docker.find() {
		return errors.New("Docker is not installed, so there is nothing of the builder in it")
	}
	if err := b.wake(); err != nil {
		return err
	}
	b.docker.ask(time.Minute, "rm", "-f", container)
	if _, err := b.docker.ask(time.Minute, "volume", "inspect", volume); err == nil {
		if _, err := b.docker.ask(20*time.Minute, "volume", "rm", volume); err != nil {
			return err
		}
	}
	images, _ := b.docker.ask(time.Minute, "image", "ls", "--format", "{{.Repository}}:{{.Tag}}", toolsImage)
	for _, image := range append(strings.Fields(images), shadersImage) {
		b.docker.ask(10*time.Minute, "image", "rm", image)
	}
	os.RemoveAll(filepath.Join(b.out, ".new"))
	b.ui.say("The builder's work in Docker is deleted. Your finished title is still in %s", b.out)
	return nil
}
