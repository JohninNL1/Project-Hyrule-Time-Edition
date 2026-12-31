//go:build !darwin && !windows

package main

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"syscall"
)

// Linux: not a system this builder is made for, but its tests run there too, and with Docker installed it works.
const (
	moreMemory     = ""
	dockerQuestion = "Docker is needed and is not installed."
)

func quiet(*exec.Cmd)        {}
func ownWindow() bool        { return false }
func freeMemory() int        { return 100 }
func appleChip() bool        { return false }
func dockerDisk() string     { home, _ := os.UserHomeDir(); return home }
func keepAwake() func()      { return func() {} }
func startDocker() error     { return errors.New("start Docker yourself") }
func linuxContainers()       {}
func dockerPlaces() []string { return []string{"/usr/bin/docker"} }
func totalMemory() uint64 {
	var i syscall.Sysinfo_t
	syscall.Sysinfo(&i)
	return i.Totalram * uint64(i.Unit)
}
func freeDisk(path string) int {
	var fs syscall.Statfs_t
	if syscall.Statfs(path, &fs) != nil {
		return 1 << 20
	}
	return int(fs.Bavail * uint64(fs.Bsize) / 1e9)
}
func sameDisk(a, b string) bool { return true }
func installDocker(context.Context, *ui) error {
	return errors.New("install Docker with your system's own package manager")
}
func useRosetta(*docker) error { return nil }
