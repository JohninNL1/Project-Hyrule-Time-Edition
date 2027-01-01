# PS VR2 headset link

The files here are GhostVR's PS5XR headset link (GPL-3.0-or-later, `LICENSE`), revision `4ae0ac0`, taken from `pc/ps5xr/runtime/src` and
`core`. They open the headset, read its place and hand finished pictures to the console's own compositor.

Changed here, all in `psvr2.c` and its header, as the Star Fox port changes them when it builds:

- a half-rate start whose display call fails is an error, not a start (two places);
- no message on the screen when there is no headset: playing on the TV is normal for this title;
- a start that fails half way ends the headset library again;
- `psvr2_wear_sensor()`: whether the headset is on a head, before its display and tracker are started;
- `psvr2_controller.sight`: whether the cameras see a Sense controller, or it is where they lost it;
- Create is no button: the console keeps it for its pictures and films. Options held for a second is one of its own on a Sense controller
  (`PSVR2_BTN_MENU_HELD`); only the DualSense's asks for a new straight ahead.

SHA-256 of the originals:

- `psvr2.c` `a1c27518b7f6fe58999de8167c3873afb3eacbe683b3209090ec0adbc113ae5c`
- `psvr2.h` `13b90176d916977f32a6b59482d0fa22eae4ab65485bbdc1644c812728bfd987`
- `vr_exports.h` `150b11cf867feacb1faaca42f09e477994eaaa0864b6c1671e43d890193ba7be`
- `warp.h` `3917d98a10433e8c381beaeabfedbd43984ace8a60d51bf3335d458203f233ea`
- `xr_glide.h` `1699c9d863722194e95a896289eca0606f121306545578c36a100ce6a9b390aa`
- `xr_log.h` `22295005004c311f2004fbadddf07754147a933183731e68a45302aa15f957d6`
- `dmem_holders.h` `a436014895b1f5ea0a9c0060abaeb0143145a70411a9531ca13621a9e5f06960`
- `gaze.h` `215cfc4593dfbb091e49c7d47b9840b2ad2f35890641e5ee8701e72be2dc0774`
- `gvr_stats.c` `ca9d0b5ed109b0cb668e9783d1257fa020ed0f62c65ae56d819eef4106f03bb4`
- `gvr_stats.h` `d0acb55346fb770cb11dd838395a84908634bfb65bae8155a637e52a43ded7e2`
- `rumble.h` `ee5ea70f8e9b10323fe257626ad9cba9b5ac21d38922b1f1732081b4a4417a2d`
- `sense_seen.h` `6d84e9fa33c9217070f2cf3b4feaa92fa7231a39c02e1903b6fd31c1a981b952`
- `sense_use.h` `4d8f9fa86b010aeaac32b330c96d6784ee1542c8eaf0fd4f2c8476d0e0df53d4`
- `standin.h` `0aefe52e4506f7d6dc6fd5788bc0b872e5ac70966d508d874d9f3c5d7df329bb`
