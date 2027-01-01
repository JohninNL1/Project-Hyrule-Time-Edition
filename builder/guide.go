package main

import (
	"path/filepath"
	"runtime"
)

var newline = map[bool]string{true: "\r\n", false: "\n"}[runtime.GOOS == "windows"]

// guideText is what to do with the finished title; it is printed at the end and written beside the title.
func guideText(place string, qssr bool) string {
	picture := `   Without the PS5's own upscaler (QSSR) in the title, 4K at 30 is the top mode, scaled up by FSR 4, and VR stays off.`
	if qssr {
		picture = `   Base/Slim with QSSR: it starts at 4K 60: 40 drawn frames a second, made up to 60, scaled up by the PS5's own upscaler.`
	}
	return `==============================================================================
 YOUR TITLE IS READY. THREE STEPS TO PLAY IT ON YOUR PS5
==============================================================================

 The title:  ` + place + `

 You need a base PS5 that can run homebrew. It is tested on system software 13.60 and asks for that or newer.

 STEP 1   Add your game file

   The title reads the game from your own .nup file, on the PS5 too. It is the same file that you gave to this builder
   (Ocarina of Time for Switch 2, version 1.1.1, about 24 GB).

     Copy it to:   ` + filepath.Join(place, gameName) + `

   The name must be exactly   ` + gameName + `   . Without this file the title does not start.

 STEP 2   Copy the whole folder ` + titleID + ` to your PS5

     To:           /data/homebrew/` + titleID + `/

   With an FTP program or a USB drive, as your homebrew setup does it. About 43 GB must be free on the PS5.
   Every file has to come along, also the small ones that end in .sha256 and .txt. If one was left out, the game
   says which one when it starts: copy that file again. The shaders do not have to be made again.
   When it is right, these files are on the PS5:

     /data/homebrew/` + titleID + `/eboot.bin
     /data/homebrew/` + titleID + `/` + gameName + `             <- your game file
     /data/homebrew/` + titleID + `/sce_sys/param.json
     /data/homebrew/` + titleID + `/prepared/ ...           <- the shaders, made for the PS5 by this builder

 STEP 3   Start "Project Hyrule: Time Edition"

   From the home screen, or from your homebrew launcher. The shaders are ready, so it starts at once.
   Settings: press L1 + R1 and the touchpad together, in the game. "Picture mode" chooses the resolution and the frame rate.
` + picture + `
   On a PS5 Pro the title uses the Pro's own upscaler (PSSR). That is experimental and not tested on a console.
   With a PS VR2: put the headset on while you play, and take it off to go on with the TV. It is the same title. This part is new.

 Good to know
   - Your saves and settings are not in this folder. A newer build can replace all of it, except ` + gameName + `.
   - The title holds parts of your own game. Keep it for yourself; do not share it.
   - To see this again: hyrule-builder guide. It is also in "HOW TO INSTALL.txt" beside the title.
==============================================================================
`
}
