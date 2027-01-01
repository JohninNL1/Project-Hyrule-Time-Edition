<p align="center"><img src="assets/banner.jpg" alt="Project Hyrule: Time Edition" width="100%"></p>

# Project Hyrule: Time Edition
[![ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/Z1Z12DEHSE)

Play your own copy of Ocarina of Time (Nintendo Switch 2) as a native title on a base PlayStation 5. No emulator: the game's program is translated on your computer and compiled for the PS5.

- **4K at 60** on a base PS5 or a Slim. The game draws 40 frames a second, and they are made up to an even 60. The PS5's own upscaler (QSSR) scales them to 4K.
- **4K at 30** with AMD FSR 4, without anything from your PS5.
- **PS VR2, in the same title** (new, and still being tested). Put the headset on while you play and the world is round you, in third or first person. Take it off and you play on the TV again. Play with the DualSense or with the headset's own controllers, with the sword over your shoulder and Link's hands where yours are. It needs QSSR too. [The headset](docs/headset.md)
- **PS5 Pro: experimental and not tested on a console.** There the title uses the Pro's own upscaler (PSSR) in place of QSSR. If you try it, please [say how it went](https://github.com/JohninNL1/Project-Hyrule-Time-Edition/issues).
- **It starts in seconds.** All shaders are prepared on your computer, so the PS5 never has to.
- **DualSense:** motion controls, HD rumble, your hearts on the light bar, trigger tension for the bow, the hookshot and the fishing rod, and sounds from the controller's speaker: all on from the start. Its microphone for the ocarina is off until you turn it on in the settings.
- **5.1 surround sound**, on from the start, PlayStation buttons in the game's own texts, and a settings menu.

**There are no game files here, and nobody can give you one.** You need your own copy. The builder makes the title from it, on your own computer.

## What you need

| | |
| --- | --- |
| Your game | Ocarina of Time for Switch 2, version **1.1.1**, as one `.nup` file (about 24 GB) |
| A computer | Windows 10 or 11 with an Intel or AMD processor, or a Mac. 16 GB of memory at the least; 32 GB or more is much faster |
| Free disk space | 80 GB for the first build, besides your game file |
| A PS5 | A base PS5 or a Slim that can run homebrew, on system software **13.60**. It asks for that version or newer; no other version has been tried. PS5 Pro support is experimental and not tested |
| Optional | Your own `libScePsmlMfsr2b.prx`, a copy from your PS5 or a backport of any size, for 4K at 60 and the PS VR2. A PS5 Pro does not use it |
| Optional | A PS VR2 |

## Build it

1. Download the builder for your system from [Releases](https://github.com/JohninNL1/Project-Hyrule-Time-Edition/releases) and unpack it.
2. Put your `.nup` file beside the builder. For 4K at 60 and the PS VR2, put your `libScePsmlMfsr2b.prx` there too.
3. Start it.

   **Windows:** double-click `hyrule-builder.exe`. If Windows says it does not know the program, choose *More info*, then *Run anyway*.

   **macOS:** open Terminal in the unpacked folder and type:

   ```sh
   xattr -dr com.apple.quarantine .
   ./hyrule-builder
   ```

The builder asks its questions at the start. After that you can leave the computer alone: it installs Docker if you allow it, checks your game file, makes the tools, prepares every shader and builds the title. The first build takes about 3 hours on a fast computer (a Mac with 14 cores and 48 GB of memory) and longer on a slower one, plus the downloads. If you stop it, the next start goes on where it was. [More about the builder](docs/building.md)

## Put it on your PS5

The builder says this at the end too, with the right folders of your computer in it, and writes it to `HOW TO INSTALL.txt`.

1. **Add your game file.** Copy your `.nup` into the finished folder `PPSA93339`, and name it exactly **`oot.nup`**. The title reads the game from this file on the PS5, so it does not start without it.
2. **Copy the whole folder** `PPSA93339` to **`/data/homebrew/PPSA93339/`** on your PS5. About 43 GB must be free there. Every file has to come along, also the small `.sha256` and `.txt` files. If one was left out, the game names it when it starts, and you only have to copy that file.
3. **Start "Project Hyrule: Time Edition"** from the home screen or your homebrew launcher.

```
/data/homebrew/PPSA93339/
    eboot.bin
    oot.nup             <- your game file
    sce_sys/
    prepared/           <- the shaders, made by the builder
    ...
```

In the game, press **L1 + R1 and the touchpad** together for the settings. *Picture mode* chooses the resolution and the frame rate, and *Controls*, *Button guide* shows what every button does, on a picture of your controller. Saves and settings are kept apart from this folder, so you can replace it with a newer build. [Installing, saves and backups](docs/installing.md)

## Good to know

- The finished title holds parts of your own game. Keep it for yourself and do not share it.
- `libScePsmlMfsr2b.prx` belongs to Sony. It is not here, and please do not ask for it.
- In busy places the frame rate can still drop for a moment.
- Problems and questions: [Issues](https://github.com/JohninNL1/Project-Hyrule-Time-Edition/issues). Never attach game files.

## Where it comes from

This is a further development of [Longshot Oberon](https://github.com/rimidalv333/longshot-oberon) by Vladimir (rimidalv333), the first port of [Longshot](https://git.magicbean.dev/MagicBeanDev/Longshot) by MagicBeanDev to the base PS5, with parts of [PS5 Longshot Plus](https://github.com/groovy2312/PS5_Longshot_Plus). The graphics driver, the Vulkan runtime and the SDK are by [Mihawk-99](https://github.com/mihawk-99), and many others did work that this stands on. [Credits and licenses](docs/credits.md), [what was changed](docs/upstream-differences.md)

The source code is under the [GNU GPL 3.0](LICENSE); parts keep their own licenses. [All documentation](docs/README.md)

This project is not connected to Nintendo or Sony. Names of games and consoles belong to their owners.
