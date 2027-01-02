# The PS VR2

New, and still being tested: most of it was measured with a head of the program's own (`HOS_HEADSET_TEST`), without a headset. While you play, the
world is round you: you see it from the game's own camera behind Link, with depth, and look round by turning your head. The title, cutscenes and
this program's menu are on a large screen that stands still in front of you. The TV is black while the world is round you: what its picture costs goes to
the headset. It is the same title as on the TV.

Put the headset on while the game runs: after a moment the picture is there, straight ahead of where you look. Take it off and you play on the TV
again; the game does not stop for either. You play with the DualSense, or with the headset's own [Sense controllers](#the-sense-controllers). Forward on the left stick is away from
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

While you hold ZL (L2) you turn towards what Link faces. When you aim you stay at his eyes. In cutscenes and in menus it is as in third person.

## The Sense controllers

New, and being tried on a console. Switch them on and they play, beside the DualSense or without it. The buttons are those of a DualSense with the same name, so what
the game shows on the screen is right. In the settings menu, **Controls > Button guide** shows each of them on a picture. Only these are different while you play:

| On the Sense controllers | What it does |
| --- | --- |
| **L1 behind your back** | Your left hand takes the sword. Again: puts it back. With another thing in that hand it puts that away. The cameras cannot see a hand behind your head, so where it went out of sight counts. |
| **R1 behind your back** | Your right hand takes the shield. Again: puts it back. |
| **A swing of the left hand** | Strikes, once the sword is out. In first person the sword is where your hand is, and what its blade goes through is hit, at the speed of a real stroke. |
| **R1 in front of you**, held, with the shield taken | Raises the shield. L2 does it too, as on the DualSense. |
| **Circle** | Puts away all he has in his hands. |
| **L1 or R1 low or in front of you**, nothing drawn | Takes what is there: picks up, opens, talks (Cross). Let go to put it down, or let go while the hand moves to throw it that way. |
| **Aim with R2** | In first person: point with your left hand, which holds the slingshot, bow, hookshot or boomerang, its thumb up. A row of dots shows where it goes. Hold your right hand at it as you press R2 and draw that hand back, and you aim as with a real bow: from the right hand over the left one. In third person: turn the right controller, as a DualSense, if Motion controls is on. |
| **L3**, clicked while you walk | Sprint, on and off, as on the DualSense. |
| **L3**, held, or clicked once standing still | The row of items (the DualSense's R1): choose with the left stick. Let go, or press L3, Cross or Circle, or wait a second. |
| **R3**, held, or clicked once | The quick item menu (the DualSense's L1): point with the right stick. |
| **L3 held, right stick up or down** | Up: the mask or the Lens of Truth. Down: the boots (the DualSense's two arrows). |
| **Options** | Pause. Held for a second: this program's settings. With L3 held down: the map. The button on the left controller that looks like it is the PS5's own, for pictures and films. |
| **L3 + R3** | As on the DualSense: straight ahead, and held for most of a second the other view. |

In first person you see of Link only his hands, his forearms and what he holds: never his body, head, belt or back. They go where your hands are, his fingers close with L1, R1, L2 and
R2, the sword or the slingshot is in the left one and the shield in the right one. A hand the cameras lose stays where it was for half a second and is gone after that. With the DualSense, or
with both controllers lying still for ten seconds, his hands and forearms move as the game moves them. In third person he is all there.

The log tells what your hands did, for when something feels wrong: where a hand was as L1 or R1 closed and what came of it, how fast a strike was, and for how long the
cameras did not see a hand.

Cross is all it is on the DualSense: it talks, opens, picks up, throws and rolls, by what is beside you. In the game's menus, its texts and
cutscenes, and while the ocarina waits for its notes, L1, R1, L3 and R3 are the DualSense's again, and in this
program's settings the left stick moves through the rows. **VR gestures** (Gameplay tab) off: L1 and R1 are buttons only, as on a DualSense, and your hands do nothing by themselves.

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
| `HOS_HEADSET_ARMS=0` | With the Sense controllers too, Link keeps his own arms and body in first person. |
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
- The Sense controllers: `gpu/headset/hands.h` turns where the hands are and how they move into the buttons of a pad, `session.cpp` reads them once for each of the
  headset's frames, and `host/ps5/platform.c` adds them to the DualSense's. What Link has drawn is read from the game (`host/oot_gear.h`), and putting it away is the game's
  own call, because its button rolls while he runs and talks beside somebody. After OcarinaVR, LongshotVR and Longshot.
- The hands: `gpu/headset/arms.h` lays Link's arms from the player's shoulders to their hands, and `arms.cpp` says for each thing the game draws near him whether it is one of
  his arms, something he holds, or neither. `own_arms` in `gpu/vk/vk_draw.cpp` gives the graphics chip those bone matrices for the scene's picture alone: the game's own, with which he walks,
  strikes and has a shadow, stay as they are. Which triangles are his arms is in `hyrule_arms.bin`, made from your own game when the title is built (`nx2/link_arms.py`). Without that
  file all is as the game draws it. After OcarinaVR and LongshotVR; how a Sense controller sits in a fist is GhostVR's measure.
- `gpu/headset/present.cpp` draws the large screen: the finished picture for the TV, with the menu and the loading screens, on a screen in front of the
  player (`screen.comp`), 1920x2160 for each eye. Nothing waits for it. The memory for it, 190 MB, is taken when a headset is put on for the first time.
- `third_party/psvr2` is the link to the headset, from GhostVR.
- `ps5/sce_sys/param.json` says that the title can use a PS VR2 (`attribute3`, 0x400) and does not need one (not 0x800). The console reads this when
  the title is registered: a title that was there before must be registered again.

- Inside the game: `nx2/oot_headset.py` adds calls at fourteen places of its code, each passed by without the headset. `host/oot_blade.h` puts the sword at the hand, follows what the blade goes
  through, and starts one of the game's own attacks on it at the touch. `host/oot_aim.h` lets a shot, the hookshot's line and the boomerang go along the player's aim. `host/oot_near.h` keeps what
  is close to his eyes in the picture, and `host/oot_link_fade.h` switches off that the game fades Link out when its camera comes near him. All after LongshotVR.

`tests/test_headset.py` runs all of it but the drawing, with a headset of its own; `tests/test_headset_game.py` runs what is inside the game on a small memory of its own; `tests/test_headset_world_shader.py` runs `world.comp` on a small
scene of which each eye's picture is known.

## What is still missing

- With the DualSense, first person has no hands of its own: you see Link's forearms and what he holds as the game moves them.
- With the Sense controllers the swords, the shields, the Deku Stick, the Megaton Hammer, the slingshot, the bow, the hookshot and the boomerang are in your hands. Bombs, pots, bottles and the
  ocarina are where the game has them. Only the swords strike where they are; a stick or a hammer strikes as the game does it. His shadow moves as the game has him.
- The game's own mark for aiming is on the panel, in the middle of it, and not where your hand points: the dots are.
- Marks the game draws at a place in the world are on the panel too, and can be beside that place.
- Both eyes are taken to look the same way. The log says so when a headset's do not.
