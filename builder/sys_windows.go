package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"time"
	"unsafe"
)

const (
	moreMemory     = `Put these two lines in the file .wslconfig in your user folder, restart the computer and start the builder again: [wsl2] and memory=12GB.`
	dockerQuestion = "Docker Desktop is needed and is not installed. May the builder download and install it (about 0.6 GB)? Windows may ask for your\npermission. By saying yes you accept Docker's terms: https://www.docker.com/legal/docker-subscription-service-agreement [y/n]"
)

var (
	kernel       = syscall.NewLazyDLL("kernel32.dll")
	diskSpace    = kernel.NewProc("GetDiskFreeSpaceExW")
	memoryStatus = kernel.NewProc("GlobalMemoryStatusEx")
	threadState  = kernel.NewProc("SetThreadExecutionState")
	consoleUsers = kernel.NewProc("GetConsoleProcessList")
)

// quiet: a program started from here gets no window of its own
func quiet(c *exec.Cmd) { c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true} }

// ownWindow: nothing else is in this window, so it was opened for the builder alone, by a double click
func ownWindow() bool {
	var ids [4]uint32
	n, _, _ := consoleUsers.Call(uintptr(unsafe.Pointer(&ids[0])), uintptr(len(ids)))
	return n == 1
}

type memory struct {
	length, load                                                uint32
	total, free, totalPage, freePage, totalVirtual, freeVirtual uint64
	freeExtended                                                uint64
}

func memoryNow() memory {
	m := memory{}
	m.length = uint32(unsafe.Sizeof(m))
	memoryStatus.Call(uintptr(unsafe.Pointer(&m)))
	return m
}

func totalMemory() uint64 { return memoryNow().total }

// freeMemory: percent. Windows moves other programs' memory to the disk, and Docker has its own limit: only an empty page file is an alarm
func freeMemory() int {
	m := memoryNow()
	if m.totalPage == 0 || m.freePage*100/m.totalPage >= 6 {
		return 100
	}
	return int(m.freePage * 100 / m.totalPage)
}

func appleChip() bool { return false }

func freeDisk(path string) int {
	for len(path) > 3 && !exists(path) {
		path = filepath.Dir(path)
	}
	name, err := syscall.UTF16PtrFromString(path)
	if err != nil {
		return 1 << 20
	}
	var free uint64
	if ok, _, _ := diskSpace.Call(uintptr(unsafe.Pointer(name)), uintptr(unsafe.Pointer(&free)), 0, 0); ok == 0 {
		return 1 << 20
	}
	return int(free / 1e9)
}
func sameDisk(a, b string) bool {
	return strings.EqualFold(filepath.VolumeName(a), filepath.VolumeName(b))
}
func dockerDisk() string { return os.Getenv("LOCALAPPDATA") }

func dockerFolders() []string {
	return []string{filepath.Join(os.Getenv("ProgramFiles"), `Docker\Docker`), filepath.Join(os.Getenv("LOCALAPPDATA"), `Programs\DockerDesktop`)}
}

func dockerPlaces() (places []string) {
	for _, folder := range dockerFolders() {
		places = append(places, filepath.Join(folder, `resources\bin\docker.exe`))
	}
	return places
}

func keepAwake() func() {
	done := make(chan struct{})
	go func() { // (the wish belongs to one thread, and ends with it)
		runtime.LockOSThread()
		threadState.Call(0x80000001) // ES_CONTINUOUS | ES_SYSTEM_REQUIRED
		<-done
		threadState.Call(0x80000000)
	}()
	return func() { close(done) }
}

func startDocker() error {
	for _, folder := range dockerFolders() {
		if app := filepath.Join(folder, "Docker Desktop.exe"); exists(app) {
			return exec.Command(app).Start()
		}
	}
	return errors.New("Docker Desktop is not found")
}

func linuxContainers() {
	for _, folder := range dockerFolders() {
		if app := filepath.Join(folder, "DockerCli.exe"); exists(app) {
			exec.Command(app, "-SwitchLinuxEngine").Run()
		}
	}
}

func powershell(ctx context.Context, script string) (string, error) {
	c := exec.CommandContext(ctx, "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script)
	quiet(c)
	out, err := c.CombinedOutput()
	return strings.TrimSpace(string(out)), err
}

func installDocker(ctx context.Context, u *ui) error {
	// (Docker runs in Windows' own Linux, WSL 2: without it that comes first, and Windows wants to restart for it)
	c := exec.CommandContext(ctx, "wsl.exe", "--version")
	quiet(c)
	if c.Run() != nil {
		u.say("Windows' part for Linux programs (WSL 2) is switched on first. Windows asks for your permission.")
		if out, err := powershell(ctx, `$p = Start-Process wsl.exe -ArgumentList '--install','--no-distribution' -Verb RunAs -Wait -PassThru; exit $p.ExitCode`); err != nil {
			return fmt.Errorf("WSL 2 was not switched on: %s", firstOf(out, err.Error()))
		}
		c = exec.CommandContext(ctx, "wsl.exe", "--status")
		quiet(c)
		if c.Run() != nil {
			return errors.New("WSL 2 is installed now, and Windows has to restart. Restart the computer and start the builder again; it goes on from here")
		}
	}
	folder, err := os.MkdirTemp("", "docker-desktop-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(folder)
	setup := filepath.Join(folder, "Docker Desktop Installer.exe")
	if err := download(ctx, u, "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe", setup); err != nil {
		return err
	}
	signer, err := powershell(ctx, `$s = Get-AuthenticodeSignature -LiteralPath '`+strings.ReplaceAll(setup, "'", "''")+`'; if ($s.Status -ne 'Valid') { exit 1 }; $s.SignerCertificate.Subject`)
	if err != nil || !strings.Contains(signer, "Docker Inc") {
		return fmt.Errorf("the download is not signed by Docker: %s", signer)
	}
	u.say("Docker's installer runs now. This takes some minutes.")
	limited, cancel := context.WithTimeout(ctx, time.Hour)
	defer cancel()
	if out, err := exec.CommandContext(limited, setup, "install", "--user", "--quiet", "--accept-license", "--backend=wsl-2").CombinedOutput(); err != nil {
		return fmt.Errorf("Docker's installer failed: %s", firstOf(strings.TrimSpace(string(out)), err.Error()))
	}
	return nil
}

func useRosetta(*docker) error { return nil }
