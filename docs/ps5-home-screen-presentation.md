# PS5 home-screen presentation

[`ps5/sce_sys/param.json`](../ps5/sce_sys/param.json) sets the display title to **Project Hyrule: Time Edition** with title ID `PPSA93339`. The Shell can retain registered metadata when files in the package source folder change. Follow the [installation guide](installing.md) to register or refresh the title with the loader and confirm the registered entry on the console.

## Pictures

The linkers copy `param.json` and stage the presentation files listed below. A file at the project root takes precedence over the same file under `ps5/sce_sys`. The pictures in the source are this project's own, and there is no music. Use only artwork and music that you have permission to use. [Shell staging scripts](../ps5/tools/link.sh), [Python linker](../ps5/tools/link.py).

| File | Format and role |
| --- | --- |
| `icon0.png` | 512×512 RGBA PNG for the launcher tile in the validated registration path. |
| `icon0.dds` | Additional 512×512 BC7 UNORM DX10 DDS, single mip. |
| `pic0.dds` | Selected-title background. Validated format is 3840×2160 BC7 UNORM DX10 DDS, single mip. |
| `pic1.dds` | Launch-transition background with the same format as `pic0.dds`. The same image can serve both roles. |
| `pic2.dds` | Optional staged file. The local sample passed the same DDS header checks. Its Shell role remains unverified. |
| `snd0.at9` | Optional looping Shell selection music. |

The Shell handles its title, controls and catalog logo. To show a custom logo with the package artwork, composite it into `pic0.dds` or `pic1.dds` and leave room for the Shell's title and Play button. The linkers omit `logo0.png`, and catalog logo registration is outside the package-local image path. Verify crop, gradients and control placement on the console. [Homebrew presentation format reference](https://github.com/drakmor/ps5-native-app-boilerplate/blob/470695e0c557f99ff2df0e36e4df713c5e636526/docs/PRESENTATION_ASSETS.md).

## Optional: music on the home screen

The Shell handles selection music from `sce_sys/snd0.at9`. Use a genuine ATRAC9 RIFF/WAVE file at 48 kHz with whole-track `smpl` loop metadata. The homebrew validator reports a 2,097,152-byte file limit, up to 96 kb/s mono or 192 kb/s stereo. Usable duration depends on bitrate and framing, with the reference converter limiting 192 kb/s stereo excerpts to 87.3 seconds. [Shell asset constraints](https://github.com/drakmor/ps5-native-app-boilerplate/blob/470695e0c557f99ff2df0e36e4df713c5e636526/docs/PRESENTATION_ASSETS.md).

You can supply an already validated AT9 or build the optional open-source `ps5-at9-converter` with its `bash build.sh`. The encoder used in local validation came from the pinned Visual-PS5 toolchain, licensed GPL-3.0-or-later with separate LibAtrac9, minimp3 and dr_libs notices. The optional encoder is a separate tool. [Encoder source and notices](https://github.com/RastaFairy/Visual-PS5/tree/b6e0bae339ef79e6c40ba3dd9b092ab4e6f2519d/toolchains/ps5-at9-converter).

With the encoder on `PATH`, provide a source file and the intended duration in seconds. A lower bitrate can fit a longer track. Validate the final file size and loop metadata.

```sh
ps5-at9-converter --input /path/to/your-music.flac \
  --output ps5/sce_sys/snd0.at9 --duration 60 --bitrate 96
ffmpeg -v error -i ps5/sce_sys/snd0.at9 -f null -
```

Run the reference [`validate-assets.sh`](https://github.com/drakmor/ps5-native-app-boilerplate/blob/470695e0c557f99ff2df0e36e4df713c5e636526/tools/validate-assets.sh) against the staged package's `sce_sys` directory with a valid `icon0.png` present. The format validator checks the loop and the FFmpeg command checks decoding. On hardware, select the registered title and let the music play across its loop point.
