# In-game settings menu

**To play, read [Settings](settings.md): what each row does, in plain words.** This page is for developers, and has every row with its values and its key.

Project Hyrule's settings menu (in the source it is called the Insert menu, after its PC key) is an overlay drawn over the game. It changes renderer, audio, gameplay and control options while the game runs. This page lists every row it has, in menu order, with its values, its default, the value each PS5 play profile starts with, its key in the options file, and what it does on PS5. Everything here comes from [vk_menu.cpp](../gpu/vk/vk_menu.cpp) (the row table, value names and key handling), [vk_menu.h](../gpu/vk/vk_menu.h) (defaults), the two [premade profiles](../PREMADE-PROFILES/) and the PS5 host files linked in each note.

## What the PS5 menu shows

The title's own profile shows a short menu: only what does something on the PS5. Its first row, **Picture mode**, sets the output size, the frame rate, the upscaling and frame generation together ([picture modes](configuration.md#picture-modes)). 4K at 60 is offered only in a [build with QSSR](building.md#qssr-and-pssr-the-consoles-own-upscaler), or on a PS5 Pro, which has PSSR for it (experimental, not tested on a console). There is no row for the upscaler: the console's own where the title has it, else AMD FSR 4.

| Tab | Rows |
| --- | --- |
| Graphics | Picture mode, Adaptive 4K and QSSR sharpening on supported consoles, Render resolution (PSSR scale in the 4K modes of a PS5 Pro), Lighter shadows, Shorter draw distance |
| Audio | Volume, Speaker layout, Controller speaker and its volume, Microphone |
| Gameplay | FPS counter with its position and size, Menu size, Field of view, VR view, VR turning, VR gestures, VR picture, Text speed, Text size, Skip title screen, Game language, Menu language, Skip opening, Quit |
| Controls | Button guide (a page), Disable camera centering, Invert camera X and Y, Camera speed, Stick dead zone, Rumble strength, HD rumble, Light bar, Trigger feel, Motion (a page) |
| Debug | Debug tools, Autosave, and the tools once they are on |

Graphics settings below Picture mode

| Row | What it does | Applies | Saved as |
| --- | --- | --- | --- |
| Adaptive 4K | Base/Slim with QSSR, 4K TV only. Off by default. When on, starts at 1080p and adjusts between 720p and 1440p. A size change can hitch. Switch off to restore the saved Render resolution. | At once | `adaptive_4k` |
| QSSR sharpening | Base/Slim with QSSR. 0–60% in 10% steps, default 20%. Zero disables sharpening and keeps automatic exposure metering. | At once | `qssr_sharpening` |
| Render resolution | How large the game draws its world before it is scaled up: 33, 42, 50, 58, 67, 75, 83, 92 or 100% of the picture's width and height. Each Picture mode starts on its own size and keeps the one you choose for it. | At once | `render_share_<mode>` |
| PSSR scale | Only on a PS5 Pro, in the 4K modes, in place of Render resolution: how large the game draws its world before PSSR makes it 4K: 33, 42, 50, 58 or 67% of the picture's width and height (50%, the modes' own size). One choice for the three modes. | At once | `pssr_scale` |
| Lighter shadows | The sun's shadows reach 200 instead of 3000, in two passes over the world instead of three, and characters' shadows fade out sooner. Far shadows go missing. The game reads two of its files with four numbers changed ([light_shadows.c](../host/ps5/light_shadows.c)); a mod with either file wins. | After a restart | `lighter_shadows` |
| Shorter draw distance | The handheld mode's distances for simpler shapes, and for grass and trees, at the full picture size. | After a restart | `shorter_draw_distance` |

Both switches are off by default. What each one saves on a console is not measured yet. From one place at 4K, a higher Render resolution cost frame rate step by step (51 fps at 50%, 42 at 75%, 37 at 92%), but 33% gave only 36: the game drew three times as many objects there. Why is not known.

Sharpness, Anisotropic filtering and Shadow resolution are not shown but keep their saved values.

Left out: what the Picture mode decides, what needs a keyboard, a mouse, a window or another graphics card, and HDR (the console's graphics driver offers no HDR picture). The button layout is fixed: Cross confirms, Circle goes back, and the game's own pictures show the PS5's buttons. The touchpad's click is the Switch's Minus. The list is [ps5_menu_rows.h](../gpu/vk/ps5_menu_rows.h).

The rest of this page describes **every** row, as `HOS_FULL_MENU=1` in `hyrule_env.txt` or a [fixed profile](configuration.md#fixed-profiles) shows them.

## Opening and using the menu on PS5

- **Open:** hold **L1 + R1** and click the **touchpad**. The touchpad click alone is the game's Minus (Back) button on PS5, which opens the game's map; together with L1 and R1 it does not reach the game. The PS button stays with the system. [Chord](../gpu/vk/vk_menu.cpp), [DualSense mapping](../host/ps5/hos_sdl_ps5.c)
- **Close:** press the same chord again. You can also press the back button on a tab's main list.
- **Move between rows:** D-pad up and down. Holding a D-pad direction repeats it: after 0.35 s, 12 times a second, then 30 times a second after 1.5 s.
- **Change a value:** D-pad left and right. The confirm button acts as right on a value row.
- **Confirm and back:** the confirm button is the one bound to the Switch's A and the back button is the one bound to B. With the profiles' bindings (the Swap Face layout), **Cross confirms and Circle goes back**, and the menu shows the PlayStation symbols. Settings saved by a build from before keep the Nintendo layout, where it is the other way round, until you change **Layout preset**. A different Layout preset or binding on the Controls page also changes the menu's buttons.
- **Switch tabs:** L1 or L2 for the previous tab and R1 or R2 for the next. The tabs are Graphics, Audio, Gameplay, Controls and Debug, and the list wraps around.
- **Pages:** confirm on **Button guide** (Controls tab, every button on a picture of the controller), **Motion** (Controls tab), **FPS counter details** (Gameplay tab) or **Controls** (Controls tab) to open that page. Back returns to the tab.
- **Game input:** while the menu is open, the game receives no controller input. Buttons still held when the menu closes are ignored until you release them. [Input while the menu is open](../host/nn_hid.c)

On a PC the controller chord is Select + Start, and the keyboard and mouse also work. The PS5 port has no keyboard or mouse ([PS5 input layer](../host/ps5/hos_sdl_ps5.c)), so rows for keys and the mouse do nothing there.

### Where changes are saved

Every change is saved to the options file as soon as you make it. With a profile installed, that file is the profile's own writable copy: `user/hyrule_options-4k-fsr1-30.ini` or `user/hyrule_options-1080p-fsr1-60.ini` under the data root. On first use of a profile, its copy is imported from the title's `hyrule_options.ini`. After that, the writable copy is used and your menu changes stay with that profile. See [configuration](configuration.md#where-configuration-is-read). Lines the menu does not own, such as the controller and key bindings (`pad_`, `key_`, `toggle_`), are kept when it saves.

### Rows that apply after a restart

Rows marked "applies after restart" are read once when the game starts. If you change one and then close the menu, the menu asks **Later** (the default) or **Restart Now**, which the short menu calls **Close Game**. On PS5 both save the settings and close the title, not your progress; start it again from the home screen. The console cannot relaunch the title by itself. [PS5 restart](../host/ps5/rc4_stubs.c)

### Rows a profile pins

A run's environment (the profile's `hyrule_env.txt`) can override a saved row for that run. If you change such a row in the menu, your choice is saved. However, while the environment variable is set, the game keeps using the variable's value at every start, so the change has no effect. The two FSR1 profiles pin these rows:

| Row | Variable in the profile | 4K profile (`4K-FSR1-30.txt`) | 1080p profile (`1080P-FSR1-60.txt`) | Effect on the row |
| --- | --- | --- | --- | --- |
| Output resolution, Custom output size | `HOS_OUTPUT_RES` | `1920x1080` | `1280x720` | The host reads `HOS_OUTPUT_RES` before `output_res=`. [nn_applet.c](../host/nn_applet.c) |
| Profile | `HOS_HANDHELD=0` | docked | docked | The host reads `HOS_HANDHELD` before `handheld_profile=`. |
| Render resolution (fixed percentages) | `HOS_RES_SCALE=1.0` | 100% | 100% | The fixed scale stays at `HOS_RES_SCALE`, and the row's percentage is not applied. [nn_vi.c](../host/nn_vi.c) |
| Game frame rate cap | `HOS_FPS_MAX=30` (also set by `HOS_PERF_30=1`) | held at 30 | not pinned (`HOS_PERF_30=0`, no `HOS_FPS_MAX`) | `HOS_FPS_MAX` replaces the row for the run. [nn_vi.c](../host/nn_vi.c), [hos_main.c](../host/hos_main.c) |
| Frame generation, Frame generation by | `RX_VK_FRAMEGEN=0` | off | off | No frames are generated, whatever the row says. [vk_framegen.cpp](../gpu/vk/vk_framegen.cpp) |
| Upscaler, DLSS model | `RX_VK_DLSS=0`, `RX_VK_FSR=0`, `RX_VK_FSR4=0`, `RX_VK_XESS=0` | off | off | NVIDIA DLSS and DLAA, AMD FSR 3.1, AMD FSR 4 and Intel XeSS do not run. The DLSS model row is shown only where DLSS runs. |

Both profiles also set `RX_VK_FSR_FG=0` and `RX_VK_UP_SHARPEN=0`, which are not menu rows. Other variables that the menu itself treats as holding a row for the run are `RX_VK_FRAMEGEN_MULT` (Frame generation), `RX_VK_PACE` (Frame pacing), `RX_VK_UPSCALE` (Window scaling filter), `HOS_REALTIME_STEP` (Game speed), `HOS_DYNRES` (Render resolution), `HOS_SKIP_OPENING` (Skip opening), `RX_VK_ASTC_RGBA8` (ASTC as RGBA8), `RX_VK_NO_INTEL_SERIAL` (Intel shader compiles) and `RX_VK_COMPUTE_QUICK_FIRST` (Intel quick compute builds). Rows read with their own variable taking precedence are V-Sync (`RX_VK_FIFO`, `RX_VK_IMMEDIATE`), Threaded rendering (`RX_VK_ASYNC`, `RX_VK_RECORDER`), DLSS model (`RX_VK_DLSS_PRESET`), Output device (`HOS_AUDIO_DEVICE`), Text speed (`HOS_TEXT_SPEED`) and Debug tools (`HOS_OOT_CHEATS=1` turns the tools on). Neither profile sets any of these.

The FSR 4 profiles (`1080P-FSR4-60.txt` and `1080P-FSR4-FG60.txt`) pin the Output resolution and Profile rows in the same way, and turn off only the PC's upscalers (`RX_VK_DLSS=0`, `RX_VK_XESS=0`). They leave the Upscaler row to you (it starts at AMD FSR 4), and with `HOS_DYNRES=menu` and `HOS_RES_SCALE=menu` the Render resolution row too (it starts at 83 %). Both change live. `1080P-FSR4-FG60.txt` also leaves the Frame generation rows to you (they start at 2x and FSR 3.1 FG) and pins the frame rate cap at 30 (`HOS_FPS_MAX=30`).

### Reading the tables

- **Default** is the game's built-in value from `vk_menu.h`, used when the options file has no line for the row.
- **Profile start** is the value in the profile's `.ini` template, which applies the first time that profile is used. The two FSR1 templates differ only in `output_res`; the table shows those two. The FSR 4 template has `output_res=1920x1080`, `dlss=4`, `resolution=8` (83 %) and `sharpness=30`. "Not in .ini" means the template has no line, so the default applies.
- **ini key** is the line in the options file. Most keys are the row name in lower case with spaces replaced by `_`. The exceptions are set in `ini_key` in `vk_menu.cpp`. "None" means the row is an action or a page, or is not saved in the options file.
- Changing most rows yourself sets **Quality preset** back to Custom.

## Graphics

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Quality preset | Custom, Minimum (4GB), Low (6GB), Balanced (8GB), High (12GB), Ultra (16GB+), Auto (this PC) | Custom | Custom | `quality_preset` | Sets the scaling rows and Shadow resolution for a GPU with that much video memory. Minimum: Render resolution 50%, Lanczos, Sharpness 30%, Handheld profile. Low: 75%, Lanczos, 30%, Handheld. Balanced: 100%, Catmull-Rom, 30%. High: 100%, Lanczos, 40%. Ultra: 100%, Lanczos, 50%. Every preset also sets Frame pacing On, Game speed Real time and Shadow resolution Auto. Auto (this PC) chooses from the graphics card, video memory and screen. The Upscaler and Frame generation are never changed by a preset. | Every preset except Custom replaces the Window scaling filter with Lanczos or Catmull-Rom, which turns FSR1 off. Keep Custom. |

### Resolution and upscaling

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Aspect ratio | The shapes of the offered sizes, with the monitor's own marked "(monitor's)" | Monitor's shape (`ultrawide=1`) | 16:9 (`ultrawide=0`) | `ultrawide` | The picture's shape: the monitor's own, the game's 16:9 or another shape the screen has. Output resolution lists that shape's sizes. | Applies after restart. |
| Output resolution | 2048x1152 (reduced: the game's own size), then the screen's sizes, then your own size | With no `output_res` line: 2560x1440, or the screen's size if that is smaller | 1920x1080 / 1280x720 | `output_res` (saved as `WIDTHxHEIGHT`) | The game's whole frame, HUD included, before it is scaled to the display. Docked only. | Applies after restart. Pinned by `HOS_OUTPUT_RES` in both profiles. |
| Custom output size | A typed size, `WIDTHxHEIGHT`. Each side is rounded down to a multiple of 8. Empty means none. | Empty | Not in .ini | None (sets `output_res`) | An Output resolution of your own. Docked only. | Applies after restart (help text). Pinned by `HOS_OUTPUT_RES`. To edit with the controller: D-pad left and right move the cursor, up and down change the character, R1 adds a character, L1 removes one, confirm sets the size and back cancels. There is no keyboard or clipboard on the console. |
| Profile | Docked, Handheld | Docked | Docked | `handheld_profile` | Runs the game as the console docked (at the Output resolution) or handheld (1536x864, lighter on the GPU). | Applies after restart. Pinned by `HOS_HANDHELD=0`. |
| Upscaler | Game's own, NVIDIA DLSS, NVIDIA DLAA, AMD FSR 3.1, AMD FSR 4, AMD FSR 4 Native AA, Off (no upscaling), Intel XeSS, Intel XeSS Native AA. Only the ones that can run are offered. | Game's own | Off (no upscaling) (`dlss=6`) | `dlss` | What scales the 3D up to the Output resolution. Off uses no upscaler, not even the game's network: the 3D is stretched to the output with a plain linear filter. | The FSR1 upscaling on PS5 is a Window scaling filter value, not an Upscaler value. The profiles turn off DLSS, DLAA, FSR 3.1, FSR 4 and XeSS for the run, so only Game's own and Off can run. AMD FSR 3.1 can still be listed where the GPU supports it, but `RX_VK_FSR=0` keeps it from running ([vk_fsr3.cpp](../gpu/vk/vk_fsr3.cpp)). In the FSR 4 profile, FSR 4 and FSR 3.1 both run. FSR 4 needs `prepared/hyrule_kernels.pack` ([its preparation](startup-and-cache.md#the-renderers-own-kernels)); FSR 3.1 draws until FSR 4 is ready. |
| DLSS model | Transformer (K), Transformer 2 (M), Transformer 2 (L), NVIDIA default | Transformer (K) | Transformer (K) | `dlss_model` | Which of NVIDIA's DLSS networks draws the picture. | Shown only where DLSS runs, so it is hidden with `RX_VK_DLSS=0`. |
| Render resolution | Auto (dynamic), or a share of the output, shown as "N% (WxH)". The steps depend on the Upscaler: Game's own offers Auto, 100, 75, 67 and 50%. Off also offers 33%. | Auto (dynamic) | 100% | `resolution` | The share of the output that the 3D is drawn at. Auto lets the game lower it when the GPU is busy. A fixed share keeps a steady size, where lower is faster and softer. | Fixed percentages are pinned at 100% by `HOS_RES_SCALE=1.0`; the FSR 4 profile leaves them to this row. |
| PSSR scale | 33, 42, 50, 58, 67% | 50% | 50% | `pssr_scale` | Only on a PS5 Pro, in the 4K Picture modes: the share of the picture that the 3D is drawn at before PSSR fills in the rest. Another number in the file (35, 40, 45, 52 and 60 of a test build) becomes the nearest of these. | In place of Render resolution; applies at once. |
| Sharpness | 0–100%, step 10 | 0% | 15% | `sharpness` | Sharpens the picture as it goes to the display, with any filter. Too much shows halos around edges. | With Window scaling filter FSR1, this value is passed to the FSR1 pass as its sharpening strength. [vk_framegen.cpp](../gpu/vk/vk_framegen.cpp) The profiles' 15 falls between the row's 10% steps. |

### Frame generation and latency

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Frame generation | Off, Auto, 2x–8x | Off | Off | `frame_generation` | Makes frames between the game's own frames for smoother motion, at a little extra input delay. Fast motion or camera cuts can show artifacts. Auto makes a frame for each display refresh, and none when the game keeps up. | Pinned off by `RX_VK_FRAMEGEN=0`. It is built in only with `--framegen` (see [configuration](configuration.md#fixed-profiles)). |
| Frame generation by | Auto, Built-in FG, FSR 3.1 FG | Auto | Auto | `frame_generation_by` | Who makes the frames at 2x and up. Auto uses NVIDIA DLSS Frame Generation where it runs, and the built-in one otherwise. Built-in FG makes them from the finished picture alone. FSR 3.1 FG makes them at 2x from the scene's depth and motion, with the HUD kept out; it is offered where the prepared package holds its kernels. Changes at once. | No effect while frame generation is off. |
| Frame pacing | Off, On | Off | On | `frame_pacing` | When each frame is shown. Off shows each frame as soon as it is ready. On shows frames at an even interval, with less stutter but up to one frame of delay. | — |
| Game frame rate cap | 60 (the console's), 90, 120, 144, 165, 240, Uncapped | 60 | 60 | `frame_rate_cap` | Limits the frames the game renders. Generated frames come on top. Changes at once. Above 60 is experimental: the game keeps real time, but some cutscenes and bosses can misbehave (Gohma, the intro's narration). 60 is the safe choice. With V-Sync On, the display's refresh rate is the limit. | 4K profile: pinned to 30 by `HOS_FPS_MAX=30`. 1080p profile: the row applies. |
| NVIDIA Reflex | Off, On, On + Boost | Off | Off | `nvidia_reflex` | NVIDIA GPUs: each frame starts as late as possible to reduce input delay. | Shown only where the driver offers NVIDIA's low-latency extension (`row_shown`). |
| AMD Anti-Lag 2 | Off, On | Off | Off | `amd_anti-lag_2` | AMD GPUs: the driver delays each frame's start to reduce input delay. | Shown only where the driver offers `VK_AMD_anti_lag` (`row_shown`). Whether the PS5 driver offers it is not shown in this source. |

### Screen

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Fullscreen | Off, On | Off | Off | `fullscreen` | Fills the whole screen without the window border (F11 on PC). | No effect: the PS5 display layer ignores it, and the picture always uses the console's display mode. [hos_sdl_ps5.c](../host/ps5/hos_sdl_ps5.c) |
| V-Sync | Auto, On, Off | Auto | On | `vsync` | Whether a frame waits for the display's refresh. Auto avoids tearing without waiting where the driver allows it (mailbox). On always waits, so there is no tearing and the frame rate is at most the display's rate. Off shows each frame at once, with the least delay but possible tearing. Changes at once. | — |
| Window scaling filter | Off, Catmull-Rom, Lanczos, FSR1 (PS5 builds only). Shows "Not needed (window = output)" when the sizes match. | Off | FSR1 (`upscaling=3`) | `upscaling` | How the finished picture is scaled to the display when its size differs from the Output resolution. FSR1 upscales the finished picture spatially, with optional sharpening. | FSR1 is offered only on PS5 builds. FSR1 runs only when HDR is Off, Ultrawide menus draws no side areas, and the display is larger than the picture. [fsr1_output.h](../gpu/vk/fsr1_output.h) |
| CRT filter | Off, Lottes aperture grille, Lottes consumer TV, Hyllian Fast, zfast CRT | Off | Not in .ini | `crt_filter` | Filters the finished picture, including the game's HUD, after the display scaling. The menu and overlays stay clean. Changes at once, and quality presets leave it alone. It is bypassed while Native HDR is shown. | — |
| CRT lines | 240, 480, 720 | 240 | Not in .ini | `crt_lines` | The number of virtual CRT lines (not the Render resolution). Capped at half the destination height. Non-integer scaling can cause moiré. | — |
| Ultrawide menus | Full width, Centred with blurred sides, Centred with black bars | Centred with blurred sides | Full width | `ultrawide_menus` | With the Aspect ratio at the monitor's shape: how the pause, item and map menus, loading screens and pre-rendered movies fill the sides. Changes at once. | — |

### HDR

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| HDR | Off, Expanded, Native (the game's) | Off | Off | `hdr` | HDR10 output on an HDR display. Expanded shows the game's SDR picture with its white at the paper white and highlights up to the peak brightness. Native uses the game's own HDR, told the display's peak and paper white. | FSR1 display scaling runs only with HDR Off. [fsr1_output.h](../gpu/vk/fsr1_output.h) |
| HDR paper white | 80–400 nits, step 10 | 200 nits | 200 nits | `hdr_paper_white` | How bright the picture's white is with HDR on: about 200 for a normal room, higher in a bright one. | Shown only with HDR on. |
| HDR peak brightness | 400–4000 nits, step 100 | 1000 nits | 1000 nits | `hdr_peak_brightness` | The brightest highlights with HDR on. Set it to your display's peak brightness. | Shown only with HDR on. |
| HDR contrast | 50–200%, step 5 | 100% | 100% | `hdr_contrast` | Contrast around mid grey, graded as the RenoDX HDR mods do. Above 100% gives deeper shadows and brighter highlights. Below 100% is flatter. | Shown only with HDR on. |
| HDR tone mapper | Vanilla, PsychoV35 | Vanilla | Vanilla | `hdr_tone_mapper` | With Native: how the scene meets the peak brightness. Vanilla uses the game's own curve. PsychoV35 uses RenoDX's tone mapper, with highlights that roll off into the peak and keep their colour. | Shown only with HDR set to Native. |

### Detail

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Anisotropic filtering | Game's, 2x, 4x, 8x, 16x | 16x | 16x | `anisotropic_filtering` | Keeps textures sharp on surfaces seen at a slant, such as the ground ahead. Higher is sharper in the distance for a little GPU time. Game's is the console's own (1x or 2x). | — |
| Shadow resolution | Auto, Game's (1600), High (2200), Highest (3072) | Auto | Not in .ini | `shadow_resolution` | The size of the sun's shadow maps. Higher keeps the shadows of thin things near you smooth, for more video memory (about 31, 58 and 113 MB) and a little GPU time. Auto chooses from the graphics card's memory. Applies at once. | — |

### GPU and memory

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| GPU device | Auto, then each device by number and name (0–8) | Auto | Auto | `gpu_device` | Which graphics card the game runs on. Auto picks the best dedicated GPU. | Applies after restart. |
| Threaded rendering | Auto, On, Off | Auto | Not in .ini | `threaded_rendering` | Draws the picture on separate threads while the game goes on to its next frame. Auto turns it on where the processor has 12 or more threads for the game and nothing rules it out. On is still being tested and can show flashes. | Applies after restart. |

## Audio

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Volume | 0–100%, step 5 | 100% | 100% | `volume` | How loud the game plays. The game's own sound settings still apply. | — |
| Mute in background | Off, On | Off | Off | `mute_in_background` | Silences the game while another window has the focus. | — |
| Output device | Default, then each playback device | Default | Not in .ini | None (saved as `audio_output_device_id` and `audio_output_device_name`) | Where the game plays sound. | Outside Windows, named device selection is not available, and Default uses the system output. |
| Speaker layout | Auto, Stereo, 5.1, Mono | 5.1 on the PS5, else Auto | 5.1 | `audio_output` | The speakers the game mixes for. Mono puts the stereo average in both ears. Switching between Mono and Stereo works live on stereo output; other layout changes need a restart. | Auto is stereo on the PS5. 5.1 sends the game's own six channels to the console's 8-channel output; where the console refuses that, the game plays in stereo. [platform.c](../host/ps5/platform.c) |
| Controller speaker | Off; On; On, and the TV | On | On | `controller_speaker` | Navi, the ocarina, the menus, rupees, hearts, bottles and the fishing rod from the controller's own speaker. On: most of them there alone. On, and the TV: all of them from both. | PS5 only. Which sound goes where is in [pad_sounds.c](../host/ps5/pad_sounds.c). |
| Controller speaker volume | 0–200%, step 10 | 100% | 100% | `controller_speaker_volume` | How loud the controller's speaker plays. Volume counts for it too. | PS5 only. |
| Microphone | Off, Default, then each microphone by name | Default | Off | `controller_microphone` on the PS5, else `microphone` (and `microphone_device` for a named one) | What the ocarina hears when the game's microphone option is on: hum or play a note. | Off or Controller: the DualSense's own microphone. Turned on during play it works after a few seconds, or after a restart if the console refuses it then. The controller's mute button silences it. Nothing is recorded or sent. [ps5_mic.h](../host/ps5/ps5_mic.h) |

## Gameplay

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| FPS counter | Off, FPS, Frame time, Graph, Breakdown, Dev | Off | Off | `fps_counter` | Frames per second in a corner, plus more at each level. Frame time adds the game's frame time and its 1% low. Graph adds the last 4 seconds of frame times. Breakdown adds where each frame's time goes, with red marking where shaders were built or draws were skipped. Dev adds the version, hardware and the renderer's own counters. | — |
| FPS counter position | Top right, Top left, Bottom right, Bottom left | Top right | Top right | `fps_counter_position` | The corner the counter shows in. While the menu is open it is shown at the top right. | — |
| FPS counter size | Auto, Small, Medium, Large | Auto | Not in .ini | `fps_counter_size` | How large the counter is drawn. Auto grows with the window. | — |
| FPS counter details | Opens a page | — | — | None | Opens the page listed below. | — |

The **FPS counter details** page has these rows. All of them are Off/On, and none is in the profile templates.

| Setting | Default | ini key | What it does |
| --- | --- | --- | --- |
| Version and hardware at every level | Off | `version_and_hardware_at_every_level` | Shows the version, CPU, GPU and driver at the foot of the counter at every level, not only Dev, for screenshots and recordings. The CPU and GPU lines row still turns those lines off. |
| VRAM line | On | `vram_line` | Whether the counter's Dev level shows this line. |
| Textures line | On | `textures_line` | As above. |
| Draws line | On | `draws_line` | As above. |
| Dispatches line | On | `dispatches_line` | As above. |
| Render passes line | On | `render_passes_line` | As above. |
| Draws skipped line | On | `draws_skipped_line` | As above. |
| Texture uploads line | On | `texture_uploads_line` | As above. |
| Pipelines built line | On | `pipelines_built_line` | As above. |
| GPU slot waits line | On | `gpu_slot_waits_line` | As above. |
| Queue submits line | On | `queue_submits_line` | As above. |
| Write-backs line | On | `write-backs_line` | As above. |
| CPU and GPU lines | On | `cpu_and_gpu_lines` | As above. |

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Menu size | Small, Medium, Large | Medium | Medium | `menu_size` | How large the menu, the FPS counter and the start-up screen are drawn. Large is meant for a TV across the room. | — |
| Game speed | Per frame, Real time | Real time | Real time | `game_speed` | How the game keeps time below 60 fps. Per frame advances one step each frame, so the game slows down. Real time keeps normal speed down to 15 fps by taking longer steps. | — |
| Field of view | 50–150%, step 5 | 100% (original) | 100% | `field_of_view` | How much of the world you see. Higher is wider and lower is closer. Changes at once during gameplay. Cutscenes keep their own view. | — |
| Text speed | Normal, 2x, 4x, Instant | Normal | Normal | `text_speed` | How fast dialogue letters appear. Instant shows each page at once, as pressing A does. | — |
| Text size | Original, 110%, 125%, 150%, 175% | Original | Original | `text_size` | How large the text of dialogue, Navi and signs is drawn. | — |
| Skip title screen | Off, On | Off | Not in .ini | `skip_title_screen` | Starts with the most recent saved game by pressing through the title screen and file list. Does nothing until there is a save. | Applies after restart. |
| Game language | English (US), English (UK), Français (France), Français (Canada), Deutsch, Italiano, Español (España), Español (Latinoamérica), Português (Brasil), Nederlands, Polski, Русский, 日本語, 한국어, 简体中文, 繁體中文 | The language in `language.txt`, or English (US) when there is none | — | None (written to `language.txt` when you leave the row) | The game's own language. | Applies after restart. On the console, `language.txt` is in the writable data root. [vk_menu_i18n.cpp](../gpu/vk/vk_menu_i18n.cpp) |
| Menu language | Auto (game's language), then each menu language | Auto | Auto | `menu_language` | The language of this menu. | — |
| Discord status | Off, On | On | Off | `discord_status` | Shows "Playing Project Hyrule" and your play time in your Discord status while Discord runs on the same machine. | — |
| Skip opening | Off, On | Off | Off | `skip_opening` | Skips the new-game opening (the story movie and Navi waking Link). Later cutscenes, the Deku Tree meeting and the title screen are unchanged. | — |
| Bug report | Action | — | — | None | Saves what an issue report needs in a new `bug-reports` folder: `report.txt`, the logs of this run and the last one, and a picture of the game. The user name and home folder are removed. No saves or game files are included, and nothing is sent. | Where the folder goes on PS5: see source ([vk_bug_report.cpp](../gpu/vk/vk_bug_report.cpp)). |
| Restart | Action | — | — | None | Starts the game again. Save your progress first. Confirm twice; back cancels. | On PS5 the title closes; start it again from the home screen. |
| Quit | Action | — | — | None | Quits the game. Save your progress first. Confirm twice; back cancels. | — |

## Controls

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Controller in background | Off, On | Off | Off | `controller_in_background` | Whether the controller plays the game while another window has the focus. | — |
| Mouse camera | As the stick, Native, Off | As the stick | As the stick | `mouse_camera` | How the captured mouse turns the camera. | No mouse on the console. |
| Disable camera centering | Off, On | Off | Off | `disable_camera_centering` | Stops the camera gradually turning toward the direction you move. Manual camera control and recentering still work. | — |
| Mouse sensitivity | 0.10–5.00, step 0.10 | 1.00 | 1.00 | `mouse_sensitivity` (saved ×100) | How far the camera turns for a mouse movement. | No mouse on the console. |
| Invert mouse vertical | Off, On | Off | Off | `invert_mouse_vertical` | Swaps up and down for the mouse. | No mouse on the console. |
| Invert mouse horizontal | Off, On | Off | Not in .ini | `invert_mouse_horizontal` | Swaps left and right for the mouse. | No mouse on the console. |
| Invert camera X | Off, On | Off | Off | `invert_camera_x` | Inverts left/right look on the right stick. | — |
| Invert camera Y | Off, On | Off | Off | `invert_camera_y` | Inverts up/down look on the right stick. | — |
| Camera speed | 50–400%, step 25 | 100% | 120% | `camera_speed` | How fast the right stick turns the camera, as a percentage of the game's own speed. The game's own camera speed setting still applies. | The profiles' 120 falls between the row's 25% steps. |
| Stick dead zone | Default (24%), 5%, 10%, 15%, 20%, 30% | Default (24%) | Default (24%) | `stick_dead_zone` | How far a stick moves from center before the game sees it. Lower for a precise stick, higher for one that drifts. The game's own dead zone still applies. | — |
| Rumble strength | Off, 25–150%, step 25 | 100% | 100% | `rumble_strength` | How strongly the controller rumbles, as a percentage of the game's rumble. | — |
| HD rumble | Off, On | On | On | `hd_rumble` | The game's fine rumble, each side of the controller on its own. Off: the simple rumble of an older controller. Rumble strength counts for both. | PS5 only. If the console refuses it, the simple rumble stays. [haptics.c](../host/ps5/haptics.c) |
| Light bar | Off, Hearts | Hearts | Hearts | `light_bar` | Green with all hearts, over yellow to red, and a slow beat on the last one. Off: the console's own colour. | PS5 only. [pad_feel.c](../host/ps5/pad_feel.c) |
| Trigger feel | Off, On | On | On | `trigger_feel` | R2 pulls like a string while the bow or the slingshot is drawn, has a click point while the hookshot is held, and resists while fishing. | PS5 only. |
| Button guide | Opens a page | — | — | None | What every button does, shown on a picture of the DualSense or of the PS VR2 Sense controllers. Up and Down choose a line, Left and Right a topic, L1 and R1 the controller. | PS5 only, with the title's own button layout. |
| Motion | Opens a page | — | — | None | Opens the Motion page below. | — |

The **Motion** page:

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Motion controls | Off, On, with the connected pad's state shown: gyro found, no gyro on this pad, or no controller | On | On | `motion_controls` | Aims and looks with the controller's gyroscope where the game uses motion, as on the Switch. | The DualSense's sensors feed it. `HOS_PS5_GYRO=0` reports no sensor. See [motion controls](ps5-motion-controls.md). |
| Motion sensitivity X | 10–600%, step 10 | 100% | 100% | `motion_sensitivity_x` | How far the aim moves left and right for a turn of the controller. 100% matches the console. | — |
| Motion sensitivity Y | 10–300%, step 10 | 100% | 100% | `motion_sensitivity_y` | How far the aim moves up and down for a tilt of the controller. 100% matches the console. | — |
| Invert motion X | Off, On | Off | Off | `invert_motion_x` | Reverses the motion aim's left and right. | — |
| Invert motion Y | Off, On | Off | Off | `invert_motion_y` | Reverses the motion aim's up and down. | — |
| Motion deadzone | Low, Standard, High | Standard | Standard | `motion_deadzone` | How slow a turn counts as no turn, using the console's three settings. High steadies a pad that jitters when held still. Low keeps the smallest movements. | — |

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Walk mode | Hold, Toggle | Hold | Not in .ini | `walk_mode` | How the keyboard's Walk key makes Link walk: while held, or one press to walk and the next to run. | Keyboard only; no keyboard on the console. |
| Walk speed | 15–90%, step 5 | 45% | Not in .ini | `walk_speed` | How far the movement keys tilt the stick while Link walks. Controllers are not affected. | Keyboard only. |
| Controls | Opens a page | — | — | None (bindings are saved as `pad_*`, `key_*` and `toggle_*`) | Opens the Controls page: the layout preset, the button prompts, and which gamepad button and which keys press each Switch button. | The key columns do nothing on the console. |
| Menu shortcut | Insert or F1; F1 only; Insert, F1 or Esc | Insert, F1 or Esc | Insert, F1 or Esc | `menu_shortcut` | Which keys open and close this menu. | Keyboard only. On PS5 use L1 + R1 + touchpad. |
| Compact menu key | Right Shift, Right Ctrl | Right Shift | Right Shift | `compact_menu_key` | Which key switches between the full menu and the compact bar. | Keyboard only. |

The **Controls** page has two rows above its list of bindings:

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Layout preset | Nintendo (Def), Xbox / PC, Swap Face, Custom | Nintendo | Swap Face | `layout_preset` | Which face button is which. Nintendo: A right, B bottom, X top, Y left. Xbox / PC: A bottom, B right, X left, Y top. Swap Face: A bottom, B right, X and Y as on the Switch. Binding a button yourself makes it Custom. | When the menu opens, the row shows the layout read from the actual bindings. It also decides the menu's confirm and back buttons. |
| Button prompts | Auto, Switch, Xbox, PlayStation 4, PlayStation 5, Steam Deck, Keyboard | Auto | PlayStation 5 | `button_prompts` | The button icons the game shows in its texts and menus. | Applies after restart. PlayStation icons need the prompt assets the builder can generate (see [configuration](configuration.md#romfs-overrides-and-controls)). |

## Debug (developer tools)

These are testing and developer tools. Turning on **Debug tools** asks for confirmation ("Debug tools can change your progress. Use a backup save."). Confirming also turns **Autosave** off, and you can turn it back on here. The tool rows (Heart protection through Movement speed, plus Damage taken) are shown only while the tools are on, and their state is not saved in the options file.

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Debug tools | Off, On | Off | Off | `debug_tools` | Turns on the testing tools: no-clip flight, free camera, teleport, Link's age, inventory, clock, heart protection and movement speed. Off puts flight, the free camera and heart protection away and restores Link's own speed and damage. | — |
| Heart protection | Off, On | Off | — | None | Protects Link's hearts. Hits can still knock him back. | — |
| Autosave: | Off, On | On | Not in .ini | `autosave:` | Works with Debug tools off. Off skips supported autosaves. You can still save manually. | — |
| Damage taken | Half, Normal, Double, Quadruple | Normal | Normal | `damage_taken` | How much health Link loses from a hit. Half rounds up to the next quarter heart. Heart protection takes priority. With Debug tools off, Normal applies. | — |
| No-clip flight | Off, On | Off | — | None | Double-tap Jump to take off and land. Hold Jump to climb or L to descend. | — |
| Mark position | Action | — | — | None | Remembers Link's position in this loaded scene. | — |
| Return to mark | Action | — | — | None | Teleports Link to the marked position in the current scene. | — |
| Set time | Hour 0–23 | 12 | — | None | Choose an hour with left or right; confirm sets the world clock. | — |
| Inventory item | Deku Seeds, Deku Nuts, Deku Sticks, Bombs, Arrows | Deku Seeds | — | None | Chooses a consumable for Change quantity. | — |
| Change quantity | −10 to +10 (not 0) | +1 | — | None | How many to add or remove; confirm applies it. | — |
| Free camera | Off, On | Off | — | None | Move and look with your usual controls. R and L change the height. | — |
| Teleport | Opens a map list | — | — | None | Link travels through the game's own map change, at his current age. | — |
| Switch age | Kid, Adult | Link's current age | — | None | Swaps Link between child and adult and reloads the map in the other age (the Market when the map has no match). | — |
| Inventory | Opens an editor | — | — | None | Unlock or relock equipment, items, upgrades and quest items, and change amounts. | — |
| Movement speed | 1x, 1.25x, 1.5x, 2x, 3x | 1x | — | None | How fast Link walks, runs and swims, as a multiple of his own speed. | — |

### Developer

| Setting | Values | Default | Profile start (4K / 1080p) | ini key | What it does | PS5 notes |
| --- | --- | --- | --- | --- | --- | --- |
| Save my pipeline list | Action | — | — | None | Saves the pipelines your play built (shader hashes and draw state, no game data) with a filled-in report as a zip, for the "Submit your pipelines" issue. Nothing is uploaded. | The console cannot start other programs or use a clipboard, so the issue page is not opened and the report is not copied. Where the zip goes: see source. |
| Descriptor reuse | Off, On | On | On | `descriptor_reuse` | A draw keeps its descriptors while the texture slots it samples are unchanged, so texture streaming elsewhere no longer rebuilds every set each frame. Changes at once. | — |
| Sampler cache | Off, On | Off | On | `sampler_cache` | Resolves samplers without taking a lock, which helps while the game streams textures. Changes at once. | — |
| Robust buffers | Auto, Off, On | Auto | Auto | `robust_buffers` | Bounds-checked buffer reads: a read past a buffer's end is dropped instead of stopping the GPU. Auto is On on every card. Off can be faster on some NVIDIA cards. | Applies after restart. |
| ASTC as RGBA8 | Off, On | Off | Off | `astc_as_rgba8` | Keeps big ASTC textures as decoded RGBA8 instead of re-encoding them to BC3. This is a workaround for texture artifacts on some AMD cards, and it takes far more video memory. | Applies after restart. |
| Intel shader compiles | Auto, Side by side, One at a time | Auto | Not in .ini | `intel_shader_compiles` | Intel graphics: how many shaders Intel's compiler gets at once. | Shown only for Intel graphics on Windows, so it is hidden on PS5. |
| Intel quick compute builds | Off, On | On | Not in .ini | `intel_quick_compute_builds` | Intel graphics: builds a pass first without the optimizer and uses it until the optimized one is ready. Changes at once. | Shown only for Intel graphics on Windows, so it is hidden on PS5. |
| Set up for a weak laptop | Action | — | — | None | For integrated graphics with 4 CPU threads or fewer: sets Render resolution 33% with the game's upscaler, the plain display scale without sharpening, the Handheld profile, smaller textures and Intel's compile settings. | Shown only when the GPU reports itself as integrated. Whether the PS5 GPU does is not shown in this source. |

Both profile templates also hold two lines that are not rows: `memory_budget=1` (the preset that Custom came from; per `vk_menu.h`, Minimum's trims texture mip levels on a small card) and `vram_budget=1` (a removed row, dropped at the next save).

## Recommended on PS5

- **Keep the scaling as the profiles set it.** Leave the Window scaling filter on FSR1 and the Upscaler at the profiles' Off (no upscaling). In this menu, FSR1 is a Window scaling filter value, not an Upscaler value. The two FSR1 profiles are built around it ([configuration](configuration.md#fixed-profiles)). In the FSR 4 profile, choose between AMD FSR 4 and AMD FSR 3.1 in the Upscaler row, and lower Render resolution a step where a busy place drops below 60.
- **Use Frame generation only with its own profile.** `1080P-FSR4-FG60` holds the game at 30, so a 60 Hz screen has room for the made frames, and uses FSR 3.1 FG. The other profiles have none. Built-in FG and the optional engines work from colour alone, which ghosts visibly at a 30 fps base ([configuration](configuration.md#fixed-profiles)).
- **Keep Quality preset on Custom and HDR off.** Any other preset replaces the FSR1 filter with Lanczos or Catmull-Rom. FSR1 runs only with HDR off.
- **The shipped profiles were chosen for these builds.** All select the same prepared shader package ([configuration](configuration.md#fixed-profiles)). To change a pinned row, edit a copy of the profile's `.txt` as described there.
- **Shader states:** the console does not compile shaders. A draw state that has no full pipeline in the prepared package is drawn with a linked pipeline instead ([startup and caches](startup-and-cache.md)). These docs do not establish whether changing a menu row causes first-use hitches on PS5.
