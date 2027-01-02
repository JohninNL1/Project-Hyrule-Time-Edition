# When something goes wrong

Look for the message you see, or for what goes wrong. Nothing there? [Report it](#report-a-problem), and it can be added here.

- [Known issues](#known-issues)
- [The builder](#the-builder)
- [Starting the game](#starting-the-game)
- [Picture and frame rate](#picture-and-frame-rate)
- [PS VR2](#ps-vr2)
- [Buttons and controllers](#buttons-and-controllers)
- [Sound](#sound)
- [Saves](#saves)
- [Report a problem](#report-a-problem)

## Known issues

You do not have to report these:

- In busy places the frame rate can drop for a moment, and something that is on the screen for the first time can give a small hitch.
- With a *framegen* picture mode, fast motion can show small faults: pictures are made between the game's own.
- In VR: no vibration in the Sense controllers, the game's own aiming mark is not where your hand points, and the picture can smear a little beside your hands. [The whole list](vr.md#what-does-not-work-yet)
- HDR is not there: the PS5's graphics driver of this title has no HDR picture.
- PS5 Pro support is experimental and was not tested on a console. Neither was other system software than 13.60.

## The builder

Whatever it says, nothing you made is lost: start the builder again and it goes on where it was. Everything it did is in `hyrule-builder.log` beside it.

### "no game file"

Put your `.nup` in the same folder as the builder, or drag it into its window when it asks.

### "it is not the whole game"

The file is much smaller than the game, about 24 GB. The copy was probably cut off: copy it again.

### "the .nup is damaged (dump or copy it again)"

A part of the file does not hold what it should. Copy it again. Does it happen with the new copy too? Then dump it again.

### "the build needs … (Ocarina of Time 1.1.1)"

Your file is another game or another version. Only version 1.1.1 works.

### "Docker does not run"

Open Docker Desktop yourself and wait until it says that it is running. The first time, it shows its terms in a window: accept them. Then start the builder again.

### "WSL 2 is installed now, and Windows has to restart"

Restart the computer and start the builder again.

### "a first build needs … GB of free disk space"

Make room and start again. A first build needs about 80 GB with the finished title, besides your game file. Afterwards `hyrule-builder clean` gives most of that back.

### "this computer has … GB of memory, and the build needs one with 16 GB or more"

This computer cannot do it. Use another one: you only need it for building.

### "This step ran out of memory. Once more, with fewer files at once."

You do not have to do anything. It goes on, more slowly. Closing other programs helps.

### "this build needs a PC with an Intel or AMD processor"

Windows on ARM does not work. A Mac does, also one with an Apple processor.

### "The title is made without QSSR"

The builder found a `libScePsmlMfsr2b.prx` that it cannot use. Without it there is no 4K at 60 and no VR. Copy the file from your PS5 again, put it beside the builder and build again: that takes much less time than the first time. A copy of any size is fine, also a backport.

### It takes very long

The first build takes about 3 hours on a fast computer, and much longer with 16 GB of memory. You can leave it alone, or stop it and go on later. The next version takes much less, if you did not use `hyrule-builder clean`.

### macOS or Windows does not want to open the builder

The builder is not signed. **Windows:** choose *More info*, then *Run anyway*. **macOS:** in Terminal, in the unpacked folder, type `xattr -dr com.apple.quarantine .` and then `./hyrule-builder`.

## Starting the game

### "These files were not copied to the PS5"

Copy the files it names from the finished `PPSA93339` folder on your computer to the same place on the PS5. They are often the small ones that end in `.sha256` or `.txt`, which some FTP programs leave out. You do not have to build again.

### "Prepared shaders are incompatible with this program. Rebuild this package on PC."

The files on the PS5 are from two different builds. Copy the **whole** finished folder again. Only `oot.nup` can stay. Does it still happen? Build again with the newest builder.

### "This game cannot save: its data folder (/download0) is missing. Install the game again."

The PS5 did not give the title its own folder for saves. Remove the title from the home screen and install it again. Play no long session before this message is gone.

### It does not start, or goes back to the home screen

1. Is your game file in the folder, with exactly the name `oot.nup`?
2. Is it the same file as the one you built with, version 1.1.1?
3. Did the whole folder arrive? It is about 43 GB with your game file.
4. Is your homebrew environment loaded? You need that again after each restart of the PS5.
5. Is your system software 13.60? The title asks for that or newer, and no other version was tried.

### It stays on the logo with the spinner

The shaders come from the PS5's disk. A start takes seconds, not minutes. After two minutes, close the game and start it again. Does it stay there each time? [Report it](#report-a-problem).

### The name or the picture on the home screen is an old one

The PS5 keeps what it read the first time. Remove the title from the home screen and install it again. Make a [copy of your saves](#saves) first.

## Picture and frame rate

### The 4K 60 fps modes are not in the list

Your title was built without `libScePsmlMfsr2b.prx`. Put the file from your own PS5 beside the builder and build again.

### The picture mode did not change

It counts from the next start. Save, close the game and start it again.

### It stutters

Show the *FPS counter* (tab *Gameplay*) to see where. Then one at a time: *Render resolution* one step lower, *Adaptive 4K* off, *Lighter shadows* on, *Shorter draw distance* on, and then another [picture mode](settings.md#which-picture-mode). *4K 30 fps upscaled* is the steadiest in 4K.

A short hitch the first time you come somewhere is normal.

### It looks too soft, or too sharp

*Render resolution* higher makes it sharper, and costs frame rate. *QSSR sharpening* only changes the edges: lower it when you see bright lines round things.

## PS VR2

### The game stays on the TV when I put the headset on

1. Was the title built with `libScePsmlMfsr2b.prx`? Without it VR stays off. No *4K 60 fps* in the list of picture modes means that it is missing.
2. Do you have version 1.0.0-rc.2? VR does not work in it. Take a [newer version](https://github.com/JohninNL1/Project-Hyrule-Time-Edition/releases).
3. Connect the headset and switch it on first. Then start the game again.
4. Was an older version installed, from before VR was in it? Then the PS5 does not know yet that the title can use the headset. Remove it from the home screen and install it again, after a [copy of your saves](#saves).

### "PS VR2 didn't start"

Check that the headset is connected and on, and start the game again. Does it come back? [Report it](#report-a-problem) with the number in the message.

### I only see a large flat screen

The title screen, menus and cutscenes are like that. The world comes round you when you play.

### The TV is black

That is meant to be so while you wear the headset. Take it off and the TV is back.

### The picture is not straight in front of me

Look straight ahead and click both sticks (L3 + R3). Short: holding them changes to first or third person.

### "Where you look: eye tracking is off. Turn it on in the PS5's Settings > Accessories > PlayStation VR2."

You can play without it. With it, the picture is sharpest where you look.

### The Sense controllers do nothing

They work only while you wear the headset and its picture is on. Press the PS button on both to switch them on. New ones are first connected with the cable, in the PS5's settings under *Accessories*.

### The sword or the shield does not come

- The sword is **L1** with your **left** hand, the shield **R1** with your **right** hand.
- Reach well over your shoulder, and press when your hand is behind your head. The headset's cameras do not see it there. They go by where it went out of sight, so bring it up past your head and not round your side.
- Does Link have them yet? A new game starts without a sword and a shield.
- Is *VR gestures* on (tab *Gameplay*)?
- Square takes the sword too.

### A hand stays still or is gone

The headset's cameras lost it: behind you, under a table, or close to your body. Bring it in front of you. Much light from a window, or hardly any light, makes it worse.

### I do not feel well

Stop, and take a break. Then try third person, or *VR turning* on *In steps*, and play seated. *720p > 1440p framegen* is the lightest picture, if it stutters.

## Buttons and controllers

### A button does something else than I expect

Look it up in [Controls](controls.md). One of the game's own options, *Swap Jump Controls*, trades Triangle and Circle.

### Aiming moves by itself, or the wrong way

Put the controller on a table for a few seconds: it then learns what lying still is. Otherwise set *Motion deadzone* to *High*, turn *Invert motion X* or *Y* round, or switch *Motion controls* off. They are in the settings menu under *Controls*, *Motion*.

### Link walks by himself

The stick is worn. Set *Stick dead zone* to 30%.

### The light, the triggers or the rumble bother me

All three are rows in the tab *Controls*, and can be switched off.

## Sound

### No sound from behind

Set *Speaker layout* to 5.1, and your PS5 to a surround system in its own sound settings. It counts from the next start. Where the PS5 cannot send it, the game plays in stereo.

### Sounds come from the controller

That is *Controller speaker*, in the tab *Audio*. Switch it off, or choose *On, and the TV*.

### The ocarina does not hear me

Switch *Microphone* on in the tab *Audio*, and the microphone option of the game itself too. Is the DualSense's own mute button lit? Then press it. Start the game again if it still stays silent.

## Saves

### Where are they?

Not in the title's folder but in a folder that the PS5 keeps for this title. So you can replace the title with a newer version and go on where you were.

### How do I keep a copy?

While the game runs, an FTP program shows them in `/mnt/sandbox/PPSA93339_000/download0/user`. Copy that folder to your computer. **Do this before you remove the title from the PS5:** its saves can go with it.

### "Your earlier saves could not be copied. They are still in the old folder."

You played an older version that kept its saves elsewhere. They are still there. Is the PS5's disk full? Make room and start again. [All the folders](installing.md#where-settings-saves-and-caches-persist)

### How do I go to a newer version?

1. Close the game.
2. Replace everything in `/data/homebrew/PPSA93339/` with the new folder. Your `oot.nup` can stay.
3. Start the game.

## Report a problem

[Make an issue](https://github.com/JohninNL1/Project-Hyrule-Time-Edition/issues/new). In any case say:

- the version: it is at the top of the settings menu
- your PS5 (base, Slim or Pro) and its system software
- whether your title was built with `libScePsmlMfsr2b.prx`, and your *Picture mode*
- TV or PS VR2, and which controller
- where you were in the game, what you did, and what happened. Does it happen each time?

A photo of the screen helps. For a crash or a start that fails, the PS5's console log helps most: the title writes what it does there, and not to a file. Many homebrew setups send that log over the network (*klog*, often on port 3232). Start to record it before you start the game. For a problem with the builder, add `hyrule-builder.log`. Look through a log before you send it: it can have names of folders on your computer in it.

**Never attach game files,** nor `libScePsmlMfsr2b.prx`. Nobody may share those, and nobody here can give them to you.
