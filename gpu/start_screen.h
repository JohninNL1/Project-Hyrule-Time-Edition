// (hyrule) The PS5's start-up screen: the title's logo (loading/logo.rgba, from assets/logo.png), a wide one wider than
// gpu/vk/startup_loading_draw.h has it, over that file's spinner or error text. Over the game's own loading screens: the spinner alone.
// Not in gpu/vk: every header there is part of what the prepared shaders were checked with (nx2/build_prepared_selection_check.py)
#pragma once
#include "imgui.h"
#include "vk/startup_loading_draw.h"

namespace mkwvk::loading_ui {
constexpr float kStartWider = 1.5f;   // (a wide logo takes 37.5 % of the screen's width, a square one 25 %)

/// Where all of it goes: layout() for a picture that much higher, which is then made that much wider
inline Layout start_layout(float w, float h, float aw, float ah, double seconds) {
    const float wider = aw > ah ? kStartWider : 1.f;
    Layout p = layout(w, h, aw, ah * wider, seconds);
    p.artwork_w *= wider;
    p.artwork_x = (w - p.artwork_w) * 0.5f;
    return p;
}

inline void draw_start(ImDrawList* d, float w, float h, double seconds, ImTextureRef artwork, float aw, float ah, const char* error) {
    const Layout p = start_layout(w, h, aw, ah, seconds);
    const float bottom = p.artwork_y + p.artwork_h;
    d->AddRectFilled(ImVec2(0, 0), ImVec2(w, h), IM_COL32(0, 0, 0, 255));
    if (aw > 0 && ah > 0) d->AddImage(artwork, ImVec2(p.artwork_x, p.artwork_y), ImVec2(p.artwork_x + p.artwork_w, bottom));
    d->PushClipRect(ImVec2(0, bottom + 1), ImVec2(w, h));   // (of its own drawing only what is under the logo)
    draw(d, w, h, seconds, artwork, aw, ah * (aw > ah ? kStartWider : 1.f), error);
    d->PopClipRect();
}

inline void draw_spinner(ImDrawList* d, float w, float h, double seconds) { draw(d, w, h, seconds, ImTextureRef(), 0, 0); }
}
