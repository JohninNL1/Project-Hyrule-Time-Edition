# The PS VR2

New, and still being tested: most of it was measured with a head of the program's own (`HOS_HEADSET_TEST`), without a headset. While you play, the
world is round you: you see it from the game's own camera behind Link, with depth, and look round by turning your head. The title, cutscenes and
this program's menu are on a large screen that stands still in front of you. The TV is black while the world is round you: what its picture costs goes to
the headset. It is the same title as on the TV.

Put the headset on while the game runs: after a moment the picture is there, straight ahead of where you look. Take it off and you play on the TV
again; the game does not stop for either. The controller stays the DualSense. Forward on the left stick is away from
the game's camera, wherever you look; the right stick turns that camera, and you with it. The hearts, the items and the map hang on a panel in front of you, which follows your head slowly. Press both
sticks (L3 + R3) to make where you look now straight ahead; hold them for most of a second to change between third and first person.

It needs the console's own upscaler: QSSR, with its module in the title. Without it VR stays off and the TV goes on with FSR 4. The headset's part starts after the first frame that the upscaler has made. On a PS5 Pro that is the Pro's own PSSR, which is experimental and not tested on a console.

**VR picture** (Gameplay tab) is how the picture for the headset is made, in force while you wear it:

| Choice | Drawn at | Scaled up to | The game | Made pictures |
| --- | --- | --- | --- | --- |
| 720p > 1440p framegen | 1280x720 | 2560x1440 | 40 a second | up to 60 |
| 720p > 1440p 60 fps | 1280x720 | 2560x1440 | up to 60 | none |
| 720p > 4K framegen | 1280x720 | 3840x2160 | 40 a second | up to 60 |
| 1080p > 4K framegen (default) | 1920x1080 | 3840x2160 | 40 a second | up to 60 |

A change between the two of the same size applies at once. From 1440p to 4K or back it applies at the next start of the title, because the game reads
its size once. With a headset connected at the start that size is the TV's too; without one the TV has its Picture mode's.

**First person:** the settings menu's Gameplay tab has the row VR view (L1 + R1 + touchpad click, also while you play). First person puts you at Link's own eyes, 1.25 m above the
ground as a child and 1.60 m as an adult. The left stick then walks where you look, and the right stick turns you, and the game's camera behind Link no longer moves you.
**VR turning** (Gameplay tab) is how the right stick turns you there. **In steps**, 30 degrees a push, is for playing on your feet, where you turn round yourself. **Smooth** turns you for
as long as you hold the stick, and slower when you push it less: for playing seated. The row Camera speed (Controls tab) sets how fast: 120%, as the title comes, is 120 degrees a second.

While you hold ZL (L2) you turn towards what Link faces. When you aim, in cutscenes and in menus it is as in third person.

The world is sharpest where your eyes look: the headset's eye tracking says where that is. It has to be on and set up in the PS5's Settings >
Accessories > PlayStation VR2. Without it the middle of the view is the sharp part, and a little larger.

| Setting | What it does |
| --- | --- |
| `HOS_HEADSET=0` | No headset: its library is never called. |
| `HOS_HEADSET_TEST=3` | The same, half a minute each: taken off, put on, the other view. |
| `HOS_HEADSET_WORLD=0` | Always the large screen: the game keeps its own camera. |
| `HOS_HEADSET_TEST=1` | For a test without a headset: a head of its own that looks to both sides. The headset library is not called. |
| `HOS_HEADSET_TEST=2` | The same, and every 10 seconds in turn: sharp where it looks, sharp everywhere. The log has the graphics chip's time for both. |
| `HOS_HEADSET_FOVEA=<degrees>` | How far round where you look the world is sharp (10). 0: everywhere. |
| `HOS_HEADSET_BETWEEN=0` | No pictures between two of the game's: the world moves only as often as the game draws, 40 times a second or less. |
| `HOS_HEADSET_PRIORITY=0` | The headset's thread waits its turn with the game's threads. Normally it goes before them. |
| `HOS_HEADSET_SHARP=<0 to 100>` | How much it is sharpened there (50). 0: not. |
| `HOS_HEADSET_PICTURE=0` | The VR picture for this run, whatever the row says: `0` to `3`, in the order above. |
| `HOS_HEADSET_FIRST=1` | First person for this run, whatever the row says; `0`: third person. |
| `HOS_HEADSET_TURN=<degrees>` | How far a push of the right stick turns you in first person, whatever the VR turning row says. 0: smoothly. |
| `HOS_HEADSET_SHOTS=<folder>` | With that test: some of the pictures for both eyes, as `eyes_<n>.ppm`. |

## How it works

- `gpu/headset/session.cpp` is the headset's thread. It looks for the headset on USB first: the library may only be called with one connected, or the
  console shows a message over the game. With the headset on a head it starts its display (120 Hz, 60 pictures of the game), reads where the head is
  and hands over the newest finished picture.
- The world: `gpu/headset/world.h` makes the game's camera follow the head (`host/hos_main.c` its view, `host/oot_fov.c` its lens). The game draws
  one picture, wide enough for both eyes, from between them. `gpu/headset/world.cpp` keeps its depth and the picture before the game's HUD.
- Both eyes are made of those (`world.comp`) by the headset's own thread, 60 times a second, for where the head is at that moment: each
  thing is moved to the side by its distance and by how the head moved and turned since the game drew it. So looking round stays smooth when the game
  is slower than that, or stands still for a moment. What only one eye can see beside a near thing is not in the picture, and is filled with what is
  next to it. Where the eyes look each pixel is looked up by itself, through a finer filter, and sharpened; elsewhere four at a time. One picture and not two, as the
  game's busiest places already need all of the processor for one.
- The game draws 40 pictures a second and the headset gets 60. So the eyes are made of the world as it was a little earlier, between two of the game's
  pictures (`gpu/headset/between.h`): everything in them is moved along its own way to where it was at that moment, and taken from both, or from the one
  that can see it. This moves Link, the others and the camera 60 times a second; what you do with the controller shows about one of the game's pictures
  later for it. Looking round has no such delay. The HUD is left out of it. After VIVR's BLEND 60.
- First person is the same with another place for the camera: `host/hos_main.c` gives Link's feet at each of his updates, and `world.h` keeps the
  direction the player's room has in the world (`Heading`), as the game's camera swings behind Link.
- `gpu/headset/present.cpp` draws the large screen: the finished picture for the TV, with the menu and the loading screens, on a screen in front of the
  player (`screen.comp`), 1920x2160 for each eye. Nothing waits for it. The memory for it, 190 MB, is taken when a headset is put on for the first time.
- `third_party/psvr2` is the link to the headset, from GhostVR.
- `ps5/sce_sys/param.json` says that the title can use a PS VR2 (`attribute3`, 0x400) and does not need one (not 0x800). The console reads this when
  the title is registered: a title that was there before must be registered again.

`tests/test_headset.py` runs all of it but the drawing, with a headset of its own; `tests/test_headset_world_shader.py` runs `world.comp` on a small
scene of which each eye's picture is known.

## What is still missing

- First person has no hands or items of its own: you see Link's arms and what he holds as the game draws them, without his face and hair (his shadow has them)
  when he turns towards you.
- Aiming (slingshot, bow) follows the stick and not your head, and its mark is on the panel, not in the world.
- Marks the game draws at a place in the world are on the panel too, and can be beside that place.
- Both eyes are taken to look the same way. The log says so when a headset's do not.
