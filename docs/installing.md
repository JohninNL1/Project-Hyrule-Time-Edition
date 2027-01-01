# Installing on a base PS5

You need your own built `PPSA93339` title folder, the same version 1.1.1 NUP used to build it and a base PS5 with a working homebrew launcher. The title is only tested on firmware 13.60, and `requiredSystemSoftwareVersion` in [param.json](../ps5/sce_sys/param.json) asks for that or newer. It says 13.59, because that is the number a 13.60 console reports to programs (`0x13590001`). The folder install has historically been used with ShadowMountPlus and the PS5 homebrew environment that loads it. [Build the title](building.md)

1. Close the title. Your saves and settings are not in the title folder, so replacing its files does not touch them. [Where they are](#where-settings-saves-and-caches-persist)
2. Nothing has to be chosen in the files: the picture is a setting in the game. [Picture modes](configuration.md#picture-modes)
3. Transfer the complete `PPSA93339` folder, including its `sce_module/` and `sce_sys/` subdirectories, to `/data/homebrew/PPSA93339` or to an external path that your launcher is configured to launch. Use the IP and FTP port shown by your own console if transferring by FTP. A build with `--framegen lossless` also needs `lossless.spvpack` in the title folder.

   Every file has to come along, also the small ones that end in `.sha256` and `.txt`. When the prepared shaders are refused at the start and a file they need is not there, the screen names it: copy that file again, the shaders do not have to be made again. With a folder install you can replace a single file at any time while the game is closed.
4. Copy your game to the title folder as `oot.nup`, use an existing NUP at one of the default paths below, or configure a custom location.
5. Open *Project Hyrule: Time Edition* from the home screen or launch `PPSA93339` in your homebrew launcher. The native loading view validates the prepared cache and continues into the game in the same launch. A cache error requires a corrected PC-built package; the console does not generate a replacement. [First launch and caches](startup-and-cache.md)

## Where the title reads the NUP

An explicit `HOS_PS5_NUP` path takes precedence. Otherwise, the runtime chooses the first readable file in this order.

1. `/app0/oot.nup` in the mounted title folder
2. `oot.nup` under the selected writable data root
3. `/data/homebrew/PPSA93339/oot.nup`
4. `/data/lichii/roms/oot/oot.nup`
5. `/data/prosperoeden/roms/oot/oot.nup`

This also lets an external install use its own `oot.nup` beside `eboot.bin` when the launcher mounts the folder as `/app0`. [Runtime NUP lookup](../host/ps5/win32_ps5.c)

## As a package (fpkg)

The title only reads its own folder, so it can be installed as a package. This repository does not make the package; use a tool of your choice on the finished `PPSA93339` folder.

1. Put your `oot.nup` in the folder. The title reads it from there (`/app0/oot.nup`).
2. To take your saves along, put your `user` folder in it too. The first start copies it to the console's own folder for this title.
3. Remove an older folder install of `PPSA93339` first, after a backup of its `user` folder. The console may otherwise keep the smaller size it registered for the data folder.

Such a package holds your game. Keep it for your own console.

## Where settings, saves and caches persist

Everything the title writes goes to `/download0`, the private folder the PS5 gives each title. That holds for a folder install and for a package. The title never writes, renames or removes anything in its own folder (`/app0`). [Data root selection](../host/ps5/data_dir.c), [Write guard](../host/ps5/file_permissions.c)

| In `/download0` | What it is |
| --- | --- |
| `user/` | Saves and the menu's settings |
| `language.txt` | The game's language |
| `cache/` | Caches, and the swap file (at most 2 GB) |
| `logs/`, `bug-reports/` | Logs and crash records |

- **Size:** 4 GB, from `downloadDataSize` in [param.json](../ps5/sce_sys/param.json). 64 MB of it are kept free for saves. If the folder is full all the same, the swap file stops growing and the saves get that room.
- **Earlier saves:** when `/download0` has no `user/` yet, the first start copies `user/` and `language.txt` from the title folder, `/data/homebrew/PPSA93339`, `/data/hyrule/PPSA93339`, `/data/hyrule`, or the folders `/data/longshot/PPSA93339` and `/data/longshot` of an earlier version, whichever has one first. The old files stay as they are. Settings that an earlier version saved under its old file names go on under the new names, and its old caches are deleted.
- **Backup:** the PS5 may remove `/download0` when you delete the title. While the game runs, FTP programs may show it as `/mnt/sandbox/PPSA93339_000/download0`. On the disk it is one file, `/user/download/PPSA93339/download0.dat`.
- **No `/download0`:** the title tries `/data/hyrule/PPSA93339`, then `/data/hyrule`. Without those the PS5 shows a message that the game cannot save.

The console log names the folder in the line `[ps5] runtime data:`. The first run on a console with this layout, and in a package, is still to be reported.

For an absolute `HOS_PS5_NUP` or `HOS_PS5_DATA` path, put the values in a local `hyrule_test_env.txt` beside the installed `eboot.bin`, or provide them in the launcher environment if supported. The PS5 reads `/app0/hyrule_test_env.txt` in place of `hyrule_env.txt`, so start with a full copy of your chosen `hyrule_env.txt` and append your path overrides. The ordinary `hyrule_env.txt` rejects slash paths. [Environment loader](../host/hos_main.c)

```ini
HOS_PS5_NUP=/mnt/ext1/roms/oot.nup
HOS_PS5_DATA=/data/hyrule/PPSA93339
```

Use your actual paths. `HOS_PS5_DATA` is for tests, and never names a folder in `/app0`. In a package `/data` is usually out of reach. [Configuration files](configuration.md#where-configuration-is-read)
