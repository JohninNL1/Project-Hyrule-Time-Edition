// (hyrule) What the settings menu shows on the PS5 with the Picture mode row: only what does something there. A row by its name,
// and its help where the row's own speaks of a PC (plain: without the row's line about its value, for the same reason). Every other row keeps its saved value, unseen; HOS_FULL_MENU=1 shows them all.
// Left out: what the Picture mode decides, what needs a keyboard, a mouse, a window or another graphics card, HDR (the
// console's driver lists no HDR surface), and the button layout, which is the PlayStation's. tests/test_picture_modes.py
#pragma once

namespace mkwvk::ps5_menu {

struct Shown { const char *name, *help; bool plain = false; };
inline constexpr Shown kShown[] = {
    {"Picture mode", nullptr},
    {"Render resolution", "How large the game draws its world before it is scaled up to the picture. Each Picture mode keeps its own. Applies at once."},
    {"Lighter shadows", nullptr},
    {"Shorter draw distance", nullptr},
    {"Volume", "How loud the game plays. The game's own sound settings still apply."},
    {"Speaker layout", "The speakers the game mixes for. 5.1 puts sounds behind you on a surround system or a soundbar that takes it. Auto is stereo. "
                       "Between Mono and Stereo it changes at once, to and from 5.1 at the next start.", true},
    {"Controller speaker", nullptr}, {"Controller speaker volume", nullptr},
    {"Microphone", "Play the ocarina by humming or with an instrument near the controller, when the game's own microphone option is on. If it stays "
                   "silent after you turn it on, start the game again."},
    {"FPS counter", nullptr}, {"FPS counter position", nullptr},
    {"FPS counter size", "How large the FPS counter is drawn."},
    {"Menu size", nullptr}, {"Field of view", nullptr}, {"Text speed", nullptr}, {"Text size", nullptr},
    {"Skip title screen", nullptr}, {"Skip opening", nullptr}, {"Game language", nullptr}, {"Menu language", nullptr, true},
    {"Quit", "Save your progress first. Press Cross twice to quit. Circle cancels."},
    {"Disable camera centering", "Stops the camera gradually turning toward the direction you move. Moving the camera and recentering "
                                 "it yourself still work."},
    {"Invert camera X", nullptr}, {"Invert camera Y", nullptr},
    {"Camera speed", "How fast the right stick turns the camera, in percent of the game's own speed. The game's own camera speed "
                     "setting still applies."},
    {"Stick dead zone", nullptr}, {"Rumble strength", nullptr}, {"HD rumble", nullptr}, {"Light bar", nullptr}, {"Trigger feel", nullptr},
    {"Motion", nullptr},
    {"Motion controls", "Aims and looks by turning the controller where the game uses motion.", true},
    {"Motion sensitivity X", nullptr}, {"Motion sensitivity Y", nullptr}, {"Invert motion X", nullptr}, {"Invert motion Y", nullptr},
    {"Motion deadzone", nullptr},
    {"Debug tools", nullptr}, {"Heart protection", nullptr}, {"Autosave:", nullptr}, {"Damage taken", nullptr},
    {"No-clip flight", "Press Jump twice quickly to take off and to land. Hold Jump to climb, L1 to descend."},
    {"Mark position", nullptr}, {"Return to mark", nullptr},
    {"Set time", "Choose an hour with Left or Right. Cross sets the world clock."},
    {"Inventory item", nullptr},
    {"Change quantity", "Choose how many to add or remove. Cross applies the change."},
    {"Free camera", "Move and look with your usual controls. R1 and L1 change the height."},
    {"Teleport", nullptr}, {"Switch age", nullptr},
    {"Inventory", "Opens the inventory editor: unlock or relock equipment, items, upgrades and quest items, and change amounts."},
    {"Movement speed", nullptr},
};

/// The Render resolution row's steps with a Picture mode, smallest first: upscaler_rows.h kPercent's values for 33, 42, 50, 58, 67, 75, 83, 92 and 100 %
/// of the picture (twelfths of it, the sizes that come out exact). Whatever scales them up is not named: that is the console's or the mode's affair
inline constexpr int kRender[] = {6, 7, 4, 5, 3, 2, 8, 9, 1};
inline constexpr int kRenderN = sizeof kRender / sizeof kRender[0];
inline int render_at(int v) {
    for (int i = 0; i < kRenderN; i++) if (kRender[i] == v) return i;
    return -1;
}
inline bool render_known(int v) { return render_at(v) >= 0; }
/// The next one, dir +1 Right (larger) / -1 Left; it stops at the ends. A value that is none of them counts as half
inline int render_step(int v, int dir) {
    const int i = render_known(v) ? render_at(v) : render_at(4), to = i + (dir > 0 ? 1 : -1);
    return kRender[to < 0 ? 0 : to >= kRenderN ? kRenderN - 1 : to];
}
/// The row's line about v, own being the Picture mode's
inline const char* render_hint(int v, int own) {
    return v == own ? "This Picture mode's own size." : render_at(v) > render_at(own) ? "Sharper, and more work for the GPU." : "Softer, and less work for the GPU.";
}

} // namespace mkwvk::ps5_menu
