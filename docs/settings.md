# Settings

Hold **L1 + R1** and click the **touchpad**, also while you play. (On the PS VR2 Sense controllers: hold **Options** for a second.)

Up and down choose a row, left and right change it. L1 and R1 go to the next tab. Circle goes back. What you choose is saved at once, and stays when you install a newer version.

Some rows count from the next start. The menu says so when you close it, and offers to close the game. **Save your progress first:** closing the game does not do that for you.

- [Which picture mode?](#which-picture-mode)
- [Graphics](#graphics)
- [Audio](#audio)
- [Gameplay](#gameplay)
- [Controls](#controls)
- [Debug](#debug)

## Which picture mode?

It is the first row of the menu, and the one that matters most. It sets the size of the picture, the frame rate and the upscaler together, and counts from the next start.

| Picture mode | Choose it | Tried on a PS5 |
| --- | --- | --- |
| **4K 60 fps framegen** | The default, if your title has QSSR. Sharp and smooth: the game draws 40 pictures a second, and others are made between them up to 60 | Yes, with few dips |
| **4K 60 fps upscaled** | When you want every picture to be the game's own. It does not always reach 60 | Yes: 49 to 58 |
| **4K 30 fps upscaled** | The default without QSSR, and the steadiest in 4K | Yes: a steady 30 |
| **1440p 60 fps framegen** | For a 1440p screen, or without QSSR when you want it smoother. Fast motion can show small faults | Not yet |
| **1440p 30 fps native** | Every pixel drawn by the game itself | Not yet |
| **1080p 60 fps upscaled** | The smoothest without made pictures, and right for a 1080p TV | Yes: 60 |

**QSSR** is the PS5's own upscaler. Your title has it when you gave the builder your own `libScePsmlMfsr2b.prx`. Without it you do not see the two *4K 60 fps* modes, and AMD FSR 4 makes the picture larger.

**It stutters in busy places?** Try these one at a time: *Render resolution* one step lower, then *Lighter shadows*, then *Shorter draw distance*. The last two were not measured on a PS5 yet.

## Graphics

| Row | What it does | Default |
| --- | --- | --- |
| **Picture mode** | See above | 4K 60 fps framegen with QSSR, 4K 30 fps upscaled without |
| **Adaptive 4K** | In 4K with QSSR: the game draws larger when the PS5 has time left, and smaller when it is busy, between 720p and 1440p. A change can give a short hitch | Off |
| **QSSR sharpening** | How much QSSR sharpens the picture, 0 to 60% | 20% |
| **Render resolution** | How large the game draws its world before it is scaled up. Higher is sharper and slower. Each Picture mode remembers its own | The mode's own size |
| **PSSR scale** | The same, on a PS5 Pro in 4K. PS5 Pro support is experimental and was not tested on a console | 50% |
| **Lighter shadows** | Shadows only near you. From the next start | Off |
| **Shorter draw distance** | Simpler shapes, grass and trees from closer by. From the next start | Off |

## Audio

| Row | What it does | Default |
| --- | --- | --- |
| **Volume** | How loud the game is | 100% |
| **Speaker layout** | 5.1 for a surround system or a soundbar that takes it, Stereo, or Mono. To and from 5.1 counts from the next start | 5.1. Where the PS5 cannot send that, the game plays in stereo |
| **Controller speaker** | Navi, the ocarina, rupees, hearts and the fishing rod from the DualSense's speaker. *On, and the TV*: from both | On |
| **Controller speaker volume** | How loud that is, up to 200% | 100% |
| **Microphone** | Play the ocarina by humming near the DualSense. The game's own microphone option has to be on too. Nothing is recorded or sent | Off |

## Gameplay

| Row | What it does | Default |
| --- | --- | --- |
| **FPS counter** | Shows the frame rate, and more at each next step | Off |
| **FPS counter position** | In which corner | Top right |
| **FPS counter size** | How large | Auto |
| **Menu size** | How large this menu and the counter are. Large is for a TV across the room | Medium |
| **VR view** | In the headset: third person or first person. [More](vr.md#third-person-or-first-person) | Third person |
| **VR turning** | How the right stick turns you in first person: in steps of 30 degrees, or smoothly | In steps |
| **VR gestures** | What your hands do with the Sense controllers. Off: buttons only | On |
| **VR picture** | How sharp and how smooth the headset's picture is. [More](vr.md#settings-for-vr) | 1080p > 4K framegen |
| **Field of view** | How much of the world you see. Higher is wider | 100% |
| **Text speed** | How fast letters appear: Normal, 2x, 4x or Instant | Normal |
| **Text size** | How large the text of dialogue, Navi and signs is, up to 175% | Original |
| **Skip title screen** | Starts with your most recent save | Off |
| **Skip opening** | Skips the story at the start of a new game. Later cutscenes stay | Off |
| **Game language** | The language of the game's text, 16 to choose from. From the next start | |
| **Menu language** | The language of this menu | The game's |
| **Quit** | Closes the game. Save your progress first | |

## Controls

| Row | What it does | Default |
| --- | --- | --- |
| **Button guide** | Every button on a picture of your controller. Also [on this site](controls.md) | |
| **Disable camera centering** | On: the camera no longer turns along with Link by itself | Off |
| **Invert camera X** | Turns left and right round | Off |
| **Invert camera Y** | Turns up and down round | Off |
| **Camera speed** | How fast the right stick turns the camera, and you in first person with *VR turning* on *Smooth* | 120% |
| **Stick dead zone** | How far you push a stick before the game notices. Higher when Link walks by himself, which a worn stick does | Default (24%) |
| **Rumble strength** | How strong the rumble is, or off | 100% |
| **HD rumble** | The fine rumble, left and right apart. Off: simple rumble | On |
| **Light bar** | The light shows your hearts: green when full, over yellow to red, and a slow beat on the last one | Hearts |
| **Trigger feel** | R2 pulls back like a string with the bow and the slingshot, clicks with the hookshot, and resists while you fish | On |
| **Motion** | Opens the page with the rows below | |
| **Motion controls** | Aim by turning the controller | On |
| **Motion sensitivity X** | How far the aim goes left and right | 100% |
| **Motion sensitivity Y** | How far the aim goes up and down | 100% |
| **Invert motion X** | Turns left and right round | Off |
| **Invert motion Y** | Turns up and down round | Off |
| **Motion deadzone** | *High* when the aim shakes while you hold still, *Low* for the smallest movements | Standard |

## Debug

Autosave works always. The others are for testing and for playing around: switch *Debug tools* on to see them. They change your game, so **keep a save from before**.

| Row | What it does |
| --- | --- |
| **Debug tools** | Shows the rows below. Off puts Link back to his own speed and damage |
| **Autosave** | The game's automatic saves. On by default; off, only your own saves are made |
| **Heart protection** | Link loses no hearts |
| **Damage taken** | How much a hit costs: half, normal, double or four times |
| **No-clip flight** | Press Triangle twice quickly to fly, and again to land. Hold it to climb, L1 to go down |
| **Free camera** | The camera goes where you want. R1 and L1 change its height |
| **Mark position** | Remembers where Link stands |
| **Return to mark** | Puts him back there |
| **Teleport** | To another place, from a list |
| **Switch age** | Child or adult |
| **Set time** | The hour of the day |
| **Movement speed** | How fast Link walks, runs and swims, up to 3 times |
| **Inventory** | Gives or takes equipment, items and quest items |
| **Inventory item** | Which one *Change quantity* is about |
| **Change quantity** | Adds or takes away arrows, bombs, nuts, sticks or seeds |

For developers: [every row with its key in the options file](menu-settings.md), and [the switches for tests](configuration.md).
