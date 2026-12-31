package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/user"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	moreMemory     = "In Docker Desktop, open Settings, Resources, and give it more memory."
	dockerQuestion = "Docker Desktop is needed and is not installed. May the builder download and install it (about 0.6 GB)? Your Mac asks for your\npassword once. By saying yes you accept Docker's terms: https://www.docker.com/legal/docker-subscription-service-agreement [y/n]"
	dockerTeam     = "9BNSXJN65R" // (Docker Inc's signature)
)

func quiet(*exec.Cmd) {}
func ownWindow() bool { return false }

func sysctl(name string) string {
	out, _ := exec.Command("/usr/sbin/sysctl", "-n", name).Output()
	return strings.TrimSpace(string(out))
}

func totalMemory() uint64 { n, _ := strconv.ParseUint(sysctl("hw.memsize"), 10, 64); return n }

// freeMemory: percent, as macOS itself judges it
func freeMemory() int {
	n, err := strconv.Atoi(sysctl("kern.memorystatus_level"))
	if err != nil {
		return 100
	}
	return n
}

func appleChip() bool { return sysctl("hw.optional.arm64") == "1" }

func disk(path string) (free int, device int32) {
	for path != "/" && !exists(path) {
		path = filepath.Dir(path)
	}
	var fs syscall.Statfs_t
	var st syscall.Stat_t
	if syscall.Statfs(path, &fs) != nil || syscall.Stat(path, &st) != nil {
		return 1 << 20, -1
	}
	return int(fs.Bavail * uint64(fs.Bsize) / 1e9), st.Dev
}
func freeDisk(path string) int  { free, _ := disk(path); return free }
func sameDisk(a, b string) bool { _, x := disk(a); _, y := disk(b); return x == y }
func dockerDisk() string        { home, _ := os.UserHomeDir(); return home }
func appOf(name string) []string {
	return []string{"/Applications/" + name, filepath.Join(dockerDisk(), "Applications", name)}
}

func dockerPlaces() []string {
	places := []string{"/usr/local/bin/docker", filepath.Join(dockerDisk(), ".docker/bin/docker")}
	for _, app := range appOf("Docker.app") {
		places = append(places, app+"/Contents/Resources/bin/docker")
	}
	return places
}

func keepAwake() func() {
	c := exec.Command("/usr/bin/caffeinate", "-i", "-m", "-s", "-w", strconv.Itoa(os.Getpid()))
	if c.Start() != nil {
		return func() {}
	}
	return func() { c.Process.Kill(); c.Wait() }
}

func startDocker() error {
	for _, app := range appOf("Docker.app") {
		if exists(app) {
			return exec.Command("/usr/bin/open", "-g", "-a", app).Run()
		}
	}
	return errors.New("Docker Desktop is not in Applications")
}

func linuxContainers() {}

func installDocker(ctx context.Context, u *ui) error {
	kind := "amd64"
	if appleChip() {
		kind = "arm64"
	}
	folder, err := os.MkdirTemp("", "docker-desktop-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(folder)
	image, place := filepath.Join(folder, "Docker.dmg"), filepath.Join(folder, "image")
	if err := download(ctx, u, "https://desktop.docker.com/mac/main/"+kind+"/Docker.dmg", image); err != nil {
		return err
	}
	if out, err := exec.CommandContext(ctx, "/usr/bin/hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", place, image).CombinedOutput(); err != nil {
		return fmt.Errorf("the download cannot be opened: %s", out)
	}
	defer exec.Command("/usr/bin/hdiutil", "detach", "-force", place).Run()
	app := filepath.Join(place, "Docker.app")
	rule := `=anchor apple generic and certificate leaf[subject.OU] = "` + dockerTeam + `"`
	if out, err := exec.CommandContext(ctx, "/usr/bin/codesign", "--verify", "--deep", "--strict", "-R", rule, app).CombinedOutput(); err != nil {
		return fmt.Errorf("the download is not signed by Docker: %s", out)
	}
	me, err := user.Current()
	if err != nil {
		return err
	}
	c := exec.CommandContext(ctx, "/usr/bin/sudo", app+"/Contents/MacOS/install", "--accept-license", "--user="+me.Username)
	c.Stdin, c.Stdout, c.Stderr = os.Stdin, os.Stdout, os.Stderr
	return c.Run()
}

// useRosetta sets the one switch in Docker Desktop's settings; everything else in them stays
func useRosetta(d *docker) error {
	path := filepath.Join(dockerDisk(), "Library/Group Containers/group.com.docker/settings-store.json")
	text, err := os.ReadFile(path)
	if err != nil && !os.IsNotExist(err) {
		return err
	}
	settings := map[string]json.RawMessage{}
	if len(text) > 0 {
		if err := json.Unmarshal(text, &settings); err != nil {
			return err
		}
	}
	settings["UseVirtualizationFramework"], settings["UseVirtualizationFrameworkRosetta"] = json.RawMessage("true"), json.RawMessage("true")
	if text, err = json.MarshalIndent(settings, "", "  "); err != nil {
		return err
	}
	exec.Command("/usr/sbin/softwareupdate", "--install-rosetta", "--agree-to-license").Run() // (there already on most Macs)
	d.ask(3*time.Minute, "desktop", "stop")
	if err := os.WriteFile(path, append(text, '\n'), 0o644); err != nil {
		return err
	}
	return startDocker()
}
