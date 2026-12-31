package main

import (
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
)

const (
	titleID   = "PPSA93339"
	outName   = "PS5 title"
	gameName  = "oot.nup" // what the title looks for on the PS5
	qssrName  = "libScePsmlMfsr2b.prx"
	qssrBytes = 969078
	qssrHash  = "757ae2046fde3104548289a7908ec3b94a20eecff12a20fe2ea016bae84be75b"
	// (the game file is about 24 GB; a file far below that is another game, or a copy that stopped)
	leastGame = 4 << 30
)

func exists(path string) bool { _, err := os.Stat(path); return err == nil }

func programFolder() string {
	exe, err := os.Executable()
	if err == nil {
		if real, err := filepath.EvalSymlinks(exe); err == nil {
			exe = real
		}
		return filepath.Dir(exe)
	}
	folder, _ := os.Getwd()
	return folder
}

// sourceFolder finds the source code: beside the program in a release, above it in a checkout.
func sourceFolder(home string) (string, error) {
	for _, folder := range []string{filepath.Join(home, "source"), home, filepath.Dir(home)} {
		if exists(filepath.Join(folder, "ps5", "container", "title.sh")) && exists(filepath.Join(folder, "ps5", "container", "Dockerfile")) {
			return folder, nil
		}
	}
	return "", errors.New(`the folder "source" is not beside this program. Unpack the whole download, and keep its files together`)
}

// typed makes a path of what was typed, pasted or dropped into the window.
func typed(text string) string {
	text = strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(text), "& ")) // (PowerShell puts "& " before a dropped file)
	if len(text) > 1 && (text[0] == '"' || text[0] == '\'') && text[len(text)-1] == text[0] {
		return text[1 : len(text)-1]
	}
	if runtime.GOOS != "windows" { // (the Mac's Terminal puts a \ before each special character)
		var out strings.Builder
		for i := 0; i < len(text); i++ {
			if text[i] == '\\' && i+1 < len(text) {
				i++
			}
			out.WriteByte(text[i])
		}
		text = out.String()
		if rest, home := strings.CutPrefix(text, "~/"); home {
			if folder, err := os.UserHomeDir(); err == nil {
				text = filepath.Join(folder, rest)
			}
		}
	}
	return text
}

func goodGame(path string) (string, error) {
	path, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	info, err := os.Stat(path)
	switch {
	case err != nil:
		return "", fmt.Errorf("there is no file %s", path)
	case info.IsDir():
		return "", fmt.Errorf("%s is a folder; give the game file in it", path)
	case !strings.EqualFold(filepath.Ext(path), ".nup"):
		return "", fmt.Errorf("%s is not a .nup file. The build needs the game in that form (Switch 2, version 1.1.1)", filepath.Base(path))
	case info.Size() < leastGame:
		return "", fmt.Errorf("%s is only %s: it is not the whole game", filepath.Base(path), size(info.Size()))
	}
	f, err := os.Open(path)
	if err != nil {
		return "", fmt.Errorf("%s cannot be read: %v", path, err)
	}
	f.Close()
	return path, nil
}

// findGame: the file that was named, else the one .nup beside the program, else the one the person gives.
func findGame(named string, folders []string, ask func(string) string) (string, error) {
	if named != "" {
		return goodGame(typed(named))
	}
	seen, found := map[string]bool{}, []string{}
	for _, folder := range folders {
		entries, _ := os.ReadDir(folder)
		for _, e := range entries {
			path := filepath.Join(folder, e.Name())
			if strings.EqualFold(filepath.Ext(path), ".nup") && !strings.HasPrefix(e.Name(), ".") && !seen[path] {
				seen[path], found = true, append(found, path)
			}
		}
	}
	sort.Strings(found)
	if len(found) == 1 {
		return goodGame(found[0])
	}
	question := "Your game file (.nup) is needed. Drag it into this window and press Enter:"
	if len(found) > 1 {
		question = "There is more than one .nup beside this program:\n  " + strings.Join(found, "\n  ") + "\nDrag the right one into this window and press Enter:"
	}
	for tries := 0; tries < 5; tries++ {
		answer := ask(question)
		if answer == "" {
			break
		}
		path, err := goodGame(typed(answer))
		if err == nil {
			return path, nil
		}
		question = err.Error() + ".\nDrag your game file (.nup) into this window and press Enter:"
	}
	if len(found) > 1 {
		return "", errors.New("there is more than one .nup beside this program. Name the right one: hyrule-builder GAME.nup")
	}
	return "", errors.New("no game file. Put your own .nup of Ocarina of Time (Switch 2, version 1.1.1) beside this program, or name it: hyrule-builder GAME.nup")
}

// findQSSR: the console's own upscaler module, when the person has it. None is fine; another file than the known one is not.
func findQSSR(named string, folders []string) (string, error) {
	path := typed(named)
	if named == "" {
		for _, folder := range folders {
			if p := filepath.Join(folder, qssrName); exists(p) {
				path = p
				break
			}
		}
		if path == "" {
			return "", nil
		}
	}
	path, err := filepath.Abs(path)
	if err != nil {
		return "", err
	}
	f, err := os.Open(path)
	if err != nil {
		return "", fmt.Errorf("the QSSR module cannot be read: %v", err)
	}
	defer f.Close()
	hash := sha256.New()
	n, err := io.Copy(hash, io.LimitReader(f, 64<<20))
	if err != nil {
		return "", fmt.Errorf("the QSSR module cannot be read: %v", err)
	}
	if n != qssrBytes || hex.EncodeToString(hash.Sum(nil)) != qssrHash {
		return "", fmt.Errorf("%s is not the module this build knows (%d bytes, SHA-256 %s). Without it the build works too: take the file away and start again", path, qssrBytes, qssrHash)
	}
	return path, nil
}

func size(bytes int64) string {
	if bytes < 1<<30 {
		return fmt.Sprintf("%d MB", bytes>>20)
	}
	return fmt.Sprintf("%d GB", bytes>>30)
}

// what a whole title has, at the least
var wanted = []string{"eboot.bin", "image.bin", "hyrule_shaders.bin", "hyrule_env.txt", "hyrule_options.ini", "sce_sys/param.json", "sce_sys/icon0.png",
	"sce_module/libc.prx", "loading/logo.rgba", "prepared/completion.json", "prepared/hyrule_programs.zst.bin", "prepared/hyrule_driver.pack",
	"prepared/hyrule_start_list.bin"}

func checkTitle(folder string, qssr bool) error {
	names := wanted
	if qssr {
		names = append(append([]string{}, wanted...), "psml/"+qssrName)
	}
	for _, name := range names {
		info, err := os.Stat(filepath.Join(folder, filepath.FromSlash(name)))
		if err != nil || info.Size() == 0 {
			return fmt.Errorf("the finished title is not whole: %s is missing", name)
		}
	}
	return nil
}

// publish puts the new title in the place of an older one. The game file in the old folder goes along; an old folder with anything else
// in it that a build does not make is kept beside it.
func publish(made, out string) (kept string, err error) {
	place := filepath.Join(out, titleID)
	if !exists(place) {
		return "", os.Rename(made, place)
	}
	if game := filepath.Join(place, gameName); exists(game) {
		if err := os.Rename(game, filepath.Join(made, gameName)); err != nil {
			return "", err
		}
	}
	known := map[string]bool{"prompts": true, "psml": true, "mods": true, "profiles": true, ".DS_Store": true, "Thumbs.db": true}
	for _, folder := range []string{made} {
		entries, err := os.ReadDir(folder)
		if err != nil {
			return "", err
		}
		for _, e := range entries {
			known[e.Name()] = true
		}
	}
	entries, err := os.ReadDir(place)
	if err != nil {
		return "", err
	}
	ours := exists(filepath.Join(place, "eboot.bin")) && exists(filepath.Join(place, "sce_sys", "param.json"))
	for _, e := range entries {
		ours = ours && known[e.Name()]
	}
	if ours {
		if err := os.RemoveAll(place); err != nil {
			return "", err
		}
	} else {
		for n := 1; ; n++ {
			if kept = fmt.Sprintf("%s before %d", place, n); !exists(kept) {
				break
			}
		}
		if err := os.Rename(place, kept); err != nil {
			return "", err
		}
	}
	return kept, os.Rename(made, place)
}
