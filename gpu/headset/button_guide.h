// (hyrule) The settings menu's Button guide: a picture of the controller with a ring round the button, for the DualSense and for the PS VR2's Sense controllers.
// The buttons are those of the title's one layout (PREMADE-PROFILES: layout_preset=2) and of gpu/headset/hands.h: change a button there and it is changed here.
// The pictures are assets/controllers.png, four under one another; a ring's place is in thousandths of its own picture. tests/test_button_guide.py
#pragma once
#include <algorithm>
#include <cmath>
#include <string>

#include "vk_ui.h"

struct ImTextureData;
namespace mkwvk::ui {
/// (vk_imgui.cpp) The pictures, nullptr until they are there: asked for the first time, they are read on a thread of their own
ImTextureData* controller_pictures();
}

namespace mkwvk::guide {
inline constexpr int kWidth = 1600, kHeight = 960, kPictures = 4, kMostTopics = 4, kMostActions = 10;
enum Picture { kFace, kShoulders, kSense, kGrips };
struct Mark { Picture picture = kFace; short x = 0, y = 0, r = 0; const char* name = ""; };   // (r 0: none)
struct Action { const char *what, *button, *how; Mark marks[5] = {}; };
struct Topic { const char* name; const Action* actions; int n; };
struct Controller { const char* name; Topic topics[kMostTopics]; int n; };

namespace pad {
inline constexpr Mark cross{kFace, 771, 476, 30, "Cross"}, circle{kFace, 836, 371, 30, "Circle"}, square{kFace, 707, 372, 30, "Square"}, triangle{kFace, 771, 267, 30, "Triangle"},
    up{kFace, 229, 281, 28, "Up"}, down{kFace, 229, 452, 28, "Down"}, left{kFace, 362, 580, 58, "Left stick"}, right{kFace, 638, 580, 58, "Right stick"}, l3{kFace, 362, 580, 58, "L3"},
    r3{kFace, 638, 580, 58, "R3"}, options{kFace, 702, 214, 26, "Options"}, touch{kFace, 500, 268, 66, "Touchpad"}, l1_edge{kFace, 231, 88, 34, "L1"}, r1_edge{kFace, 769, 88, 34, "R1"},
    l1{kShoulders, 219, 462, 58, "L1"}, r1{kShoulders, 781, 462, 58, "R1"}, l2{kShoulders, 219, 285, 55, "L2"}, r2{kShoulders, 781, 285, 55, "R2"};
inline constexpr Action playing[] = {
    {"Walk and run", "Left stick", "The further you push it, the faster Link goes.", {left}},
    {"Look around", "Right stick", "Turns the camera. In first person in the headset it turns you.", {right}},
    {"Talk, open, pick up", "Cross", "Does what fits what is beside Link: talks, opens, checks, picks up, throws or puts down. With nothing there he rolls while he runs.", {cross}},
    {"Sword", "Square", "Takes the sword and strikes.", {square}},
    {"Lock on and shield", "L2", "Hold it to keep facing what is in front of you, with the shield up.", {l2}},
    {"Jump", "Triangle", "Link jumps. The game's own option Swap Jump Controls trades this button with Circle.", {triangle}},
    {"Put away", "Circle", "Puts away what Link holds, and cancels.", {circle}},
    {"Sprint", "L3", "Click the left stick while you walk, and again to stop. Standing still, striking and locking on end it too.", {l3}},
    {"Camera behind Link", "R3", "Click the right stick, and the camera goes back behind Link.", {r3}},
};
inline constexpr Action items[] = {
    {"Use an item", "R2", "Uses the item you chose. Hold it to aim, with an item that is aimed.", {r2}},
    {"Choose an item", "R1", "Hold it and choose with the left stick.", {r1}},
    {"Quick item menu", "L1", "Hold it and point with the right stick.", {l1}},
    {"Mask or Lens of Truth", "D-pad up", "Puts on the mask or uses the Lens of Truth.", {up}},
    {"Boots", "D-pad down", "Changes Link's boots.", {down}},
    {"Ocarina", "Five buttons", "While the ocarina waits for a note: L1, R1, Cross, Square and Triangle each play one.", {l1_edge, r1_edge, cross, square, triangle}},
};
inline constexpr Action menus[] = {
    {"Pause", "Options", "Opens the game's own menu.", {options}},
    {"Map", "Touchpad", "Click the touchpad.", {touch}},
    {"These settings", "L1 + R1 + touchpad", "Hold L1 and R1 and click the touchpad, also while you play.", {l1_edge, r1_edge, touch}},
    {"Headset: straight ahead", "L3 + R3", "Click both sticks. Where you look at that moment is straight ahead from then on.", {l3, r3}},
    {"Headset: other view", "L3 + R3, held", "Hold both sticks for most of a second to change between third person and first person.", {l3, r3}},
};
}
namespace sense {
inline constexpr Mark cross{kSense, 673, 358, 18, "Cross"}, circle{kSense, 659, 299, 18, "Circle"}, square{kSense, 327, 358, 18, "Square"}, triangle{kSense, 342, 299, 18, "Triangle"},
    left{kSense, 282, 312, 32, "Left stick"}, right{kSense, 718, 312, 32, "Right stick"}, l3{kSense, 282, 312, 32, "L3"}, r3{kSense, 718, 312, 32, "R3"},
    options{kSense, 757, 277, 18, "Options"},
    l1{kGrips, 200, 387, 32, "L1"}, r1{kGrips, 800, 387, 32, "R1"}, l2{kGrips, 283, 311, 40, "L2"}, r2{kGrips, 717, 311, 40, "R2"};
inline constexpr Action playing[] = {
    {"Walk and run", "Left stick", "The further you push it, the faster Link goes. In first person he goes where you look.", {left}},
    {"Look around", "Right stick", "Turns the camera. In first person it turns you.", {right}},
    {"Talk, open, pick up", "Cross", "Does what fits what is beside Link: talks, opens, checks, picks up, throws or puts down. With nothing there he rolls while he runs.", {cross}},
    {"Sword", "Square", "Takes the sword and strikes. Your hands can do it too: see Your hands.", {square}},
    {"Lock on and shield", "L2", "Hold it to keep facing what is in front of you, with the shield up.", {l2}},
    {"Jump", "Triangle", "Link jumps. The game's own option Swap Jump Controls trades this button with Circle.", {triangle}},
    {"Put away", "Circle", "Puts away all that Link holds, and cancels.", {circle}},
    {"Sprint", "L3", "Click the left stick while you walk, and again to stop. Standing still, striking and locking on end it too.", {l3}},
};
inline constexpr Action hands[] = {
    {"Take the sword", "L1", "Reach behind your back with your left hand and press it. The same again puts the sword back.", {l1}},
    {"Take the shield", "R1", "Reach behind your back with your right hand and press it. The same again puts the shield back.", {r1}},
    {"Strike", "Swing", "Swing your left hand while the sword is out. In first person the blade is where your hand is, and hits what it goes through."},
    {"Raise the shield", "R1", "Hold it with your right hand in front of you, with the shield taken. L2 does it too.", {r1}},
    {"Take hold", "L1 or R1", "With nothing drawn, close a hand low or in front of you: Link picks up, opens or talks, as with Cross.", {l1, r1}},
    {"Put down and throw", "Let go", "Open the hand to put it down. Open it while your hand moves, and Link throws it that way.", {l1, r1}},
    {"Aim", "R2", "Hold it. In first person you aim with your left hand, along the dots. In third person you turn the right controller, with Motion controls on.", {r2}},
    {"Buttons only", "VR gestures", "With VR gestures off (Gameplay), L1 and R1 are ordinary buttons and your hands do nothing by themselves.", {l1, r1}},
};
inline constexpr Action items[] = {
    {"Use an item", "R2", "Uses the item you chose. Hold it to aim, with an item that is aimed.", {r2}},
    {"Choose an item", "L3, held", "Hold the left stick down, or click it while you stand still, and choose with the same stick.", {l3}},
    {"Quick item menu", "R3", "Hold the right stick down, or click it, and point with the same stick.", {r3}},
    {"Mask or Lens of Truth", "L3 + right stick", "Hold the left stick down and push the right one up.", {l3, right}},
    {"Boots", "L3 + right stick", "Hold the left stick down and pull the right one down.", {l3, right}},
    {"Ocarina", "Five buttons", "While the ocarina waits for a note: L1, R1, Cross, Square and Triangle each play one. L1 and R1 are under your fingers.", {cross, square, triangle}},
};
inline constexpr Action menus[] = {
    {"Pause", "Options", "Opens the game's own menu.", {options}},
    {"Map", "L3 + Options", "Hold the left stick down and press Options.", {l3, options}},
    {"These settings", "Options, held", "Hold it for a second, also while you play.", {options}},
    {"Straight ahead", "L3 + R3", "Click both sticks. Where you look at that moment is straight ahead from then on.", {l3, r3}},
    {"Other view", "L3 + R3, held", "Hold both sticks for most of a second to change between third person and first person.", {l3, r3}},
};
}
template <int N> constexpr Topic topic(const char* name, const Action (&a)[N]) { static_assert(N <= kMostActions); return {name, a, N}; }
inline constexpr Controller kControllers[] = {
    {"DualSense", {topic("Playing", pad::playing), topic("Items", pad::items), topic("Menus", pad::menus)}, 3},
    {"PS VR2 Sense", {topic("Playing", sense::playing), topic("Your hands", sense::hands), topic("Items", sense::items), topic("Menus", sense::menus)}, 4},
};
inline constexpr int kControllerN = sizeof kControllers / sizeof kControllers[0];

struct State { int controller = 0, topic = 0, action = 0; };
/// Up and Down through the lines, Left and Right through the topics, L1 and R1 through the controllers, each round and round. Whether anything changed
inline bool step(State& s, int line, int topic, int controller) {
    const State was = s; const auto round = [](int v, int n) { return (v % n + n) % n; };
    if (controller) s = {round(s.controller + controller, kControllerN), 0, 0};
    if (topic) s.topic = round(s.topic + topic, kControllers[s.controller].n), s.action = 0;
    if (line) s.action = round(s.action + line, kControllers[s.controller].topics[s.topic].n);
    return s.controller != was.controller || s.topic != was.topic || s.action != was.action;
}

/// t, smaller (to three quarters) where the room asks it, its middle at y: from x, or right up to it. Too long still: its text in wrong
inline float fitted(ui::Ctx& c, ImFont* f, float px, float x, float y, float room, bool right, ImU32 ink, const char* t, std::string& wrong) {
    float w = ui::size_of(f, px, t).x;
    if (w > room) { px = std::max(px * room / w, px * .75f) * .995f, w = ui::size_of(f, px, t).x; if (w > room + 1) wrong = t; }
    ui::text_mid(c, f, px, right ? x - w : x, y, ink, t);
    return w;
}
/// The page under a banner hh high. What did not fit, for the test: nothing
inline std::string draw(ui::Ctx& c, float hh, const State& at, ImTextureData* pictures) {
    const float s = c.s, x0 = c.safe + 12 * s, x1 = c.w - c.safe - 12 * s, mid = x0 + (x1 - x0) * .56f, line = std::max(1.0f, s);
    const Controller& k = kControllers[at.controller]; const Topic& t = k.topics[at.topic]; const Action& a = t.actions[at.action]; std::string wrong;
    const float strip = hh + 10 * s, strip_h = 32 * s, top = strip + strip_h + 10 * s, bottom = ui::prompt_bar_top(c) - 8 * s;
    // the controllers, over the picture
    const float cw = (mid - 14 * s - x0 - 8 * s) / kControllerN;
    for (int i = 0; i < kControllerN; i++) {
        const ImVec2 p(x0 + i * (cw + 8 * s), strip), q = p + ImVec2(cw, strip_h); const bool on = i == at.controller;
        if (on) ui::gold(c, p, q); else c.d->AddRectFilled(p, q, ui::kCellName);
        c.d->AddRect(p, q, ui::kEdge, 0, line);
        const char* name = kControllers[i].name; ImFont* f = on ? c.f.strong : c.f.body; const float w = std::min(cw - 16 * s, ui::size_of(f, 18 * s, name).x);
        fitted(c, f, 18 * s, (p.x + q.x - w) * .5f, (p.y + q.y) * .5f, cw - 16 * s, false, on ? ui::kGoldInk : ui::kInk, name, wrong);
    }
    // the topics, over the lines
    const float tw = (x1 - mid) / k.n;
    for (int i = 0; i < k.n; i++) {
        const bool on = i == at.topic; const float a0 = mid + i * tw; ImFont* f = on ? c.f.strong : c.f.body;
        const float w = std::min(tw - 8 * s, ui::size_of(f, 17 * s, k.topics[i].name).x);
        fitted(c, f, 17 * s, a0 + (tw - w) * .5f, strip + strip_h * .5f, tw - 8 * s, false, on ? ui::kGoldHi : ui::kSoft, k.topics[i].name, wrong);
        if (on) c.d->AddRectFilled(ImVec2(a0 + 6 * s, strip + strip_h - 2 * s), ImVec2(a0 + tw - 6 * s, strip + strip_h), ui::kGoldHi);
    }
    c.d->AddLine(ImVec2(mid, strip + strip_h), ImVec2(x1, strip + strip_h), ui::alpha(ui::kEdge, .9f), line);
    // the lines: what, and the button
    const float pitch = std::min(44 * s, (bottom - top) / t.n), rh = pitch - 6 * s;
    for (int i = 0; i < t.n; i++) {
        const ImVec2 p(mid, top + i * pitch), q(x1, p.y + rh); const bool on = i == at.action; const float y = (p.y + q.y) * .5f, px = std::min(18 * s, rh * .6f), bx = std::min(17 * s, rh * .6f);
        if (on) ui::gold(c, p, q); else c.d->AddRectFilled(p, q, ui::kCellName);
        c.d->AddRect(p, q, ui::kEdge, 0, line);
        const float w = fitted(c, c.f.strong, bx, q.x - 12 * s, y, (x1 - mid) * .46f, true, on ? ui::kGoldInk : ui::kGoldHi, t.actions[i].button, wrong);
        fitted(c, on ? c.f.strong : c.f.body, px, p.x + 12 * s, y, x1 - mid - w - 36 * s, false, on ? ui::kGoldInk : ui::kInk, t.actions[i].what, wrong);
        if (on) ui::glow(c, p, q);
    }
    // how, at the foot of the left side: as high as the longest one, so that the picture stays where it is
    const float left = mid - 14 * s, px = 18 * s, room = left - x0 - 28 * s; float words = 0;
    for (const Controller& o : kControllers) for (int i = 0; i < o.n; i++) for (int j = 0; j < o.topics[i].n; j++) words = std::max(words, ui::para(c, c.f.body, px, ImVec2(), 0, o.topics[i].actions[j].how, room, false));
    const float box = bottom - words - 46 * s;
    c.d->AddRectFilled(ImVec2(x0, box), ImVec2(left, bottom), ui::kBox), c.d->AddRect(ImVec2(x0, box), ImVec2(left, bottom), ui::kBoxEdge, 0, 1.5f * s);
    fitted(c, c.f.heading, 21 * s, x0 + 14 * s, box + 20 * s, room, false, ui::kGoldHi, a.what, wrong);
    ui::para(c, c.f.body, px, ImVec2(x0 + 14 * s, box + 36 * s), ui::kInk, a.how, room);
    // the controller, and a ring with its name round each button
    const float free_h = box - 8 * s - top; if (free_h < 120 * s) wrong = "the picture";
    c.d->AddRectFilledMultiColor(ImVec2(x0, top), ImVec2(left, top + free_h), ui::rgba(104, 88, 66), ui::rgba(104, 88, 66), ui::rgba(58, 47, 34), ui::rgba(58, 47, 34));
    c.d->AddRect(ImVec2(x0, top), ImVec2(left, top + free_h), ui::kBoxEdge, 0, 1.5f * s);
    const float pw = std::min(left - x0 - 12 * s, (free_h - 8 * s) * kWidth / kHeight), ph = pw * kHeight / kWidth; const ImVec2 o((x0 + left - pw) * .5f, top + (free_h - ph) * .5f);
    const int which = a.marks[0].r ? a.marks[0].picture : at.controller ? kSense : kFace;
    if (pictures) c.d->AddImage(pictures->GetTexRef(), o, o + ImVec2(pw, ph), ImVec2(0, float(which) / kPictures), ImVec2(1, float(which + 1) / kPictures));
    else ui::text_mid_centre(c, c.f.body, 17 * s, (x0 + left) * .5f, top + free_h * .5f, ui::kSoft, "The picture is not here yet.");
    for (const Mark& m : a.marks) {
        if (!m.r || !pictures) continue;
        const ImVec2 p = o + ImVec2(m.x * pw / 1000, m.y * ph / 1000); const float r = m.r * pw / 1000 + 2 * s;
        c.d->AddCircleFilled(p, r, ui::alpha(ui::kGoldHi, .22f)), c.d->AddCircle(p, r + 1.5f * s, ui::rgba(20, 13, 6, 230), 0, 5 * s), c.d->AddCircle(p, r, ui::kGoldHi, 0, 3 * s);
        // (its name on a plate towards the nearer edge: the buttons beside it stay free)
        const ImVec2 n = ui::size_of(c.f.strong, 15 * s, m.name); const float w = n.x + 14 * s, h = 22 * s; const bool out_left = m.x < 500;
        const float px0 = std::clamp(out_left ? p.x - r - 8 * s - w : p.x + r + 8 * s, x0 + 4 * s, left - 4 * s - w), py0 = std::clamp(p.y - h * .5f, top + 4 * s, top + free_h - 4 * s - h);
        c.d->AddRectFilled(ImVec2(px0, py0), ImVec2(px0 + w, py0 + h), ui::rgba(20, 13, 6, 235), 3 * s), c.d->AddRect(ImVec2(px0, py0), ImVec2(px0 + w, py0 + h), ui::kGoldHi, 3 * s, line);
        ui::text_mid(c, c.f.strong, 15 * s, px0 + 7 * s, py0 + h * .5f, ui::kInkBright, m.name);
    }
    const ui::Prompt keys[] = {{ui::kUpDown, "Choose"}, {ui::kLeftRight, "Topic"}, {ui::kTabs, "Controller"}, {ui::kBack, "Back"}};
    ui::prompt_bar(c, keys, 4);
    return wrong;
}
} // namespace mkwvk::guide
