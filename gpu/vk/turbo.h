// RX_VK_TURBO=1: the renderer's own thread on the PS5, as one switch (after Longshot Oberon's TURBO; off unless set).
//
// The replay leaves the game's submitting thread for a thread of its own (threaded_rendering.h), with a core kept for it, and the game goes on
// with its next frame meanwhile: a frame costs the larger of the two, not their sum. What a submit reads must then be as it was at the
// submit, so the submit-time capture is on with it (capture_policy.h). RX_VK_CAPTURE itself stays unset: that variable also chooses how a
// shader's answers are compared, which the prepared selection fixes.
//
// Unset, everything is as without this file. RX_VK_ASYNC=0 or RX_VK_CAPTURE=0 beside it, or the Threaded rendering row at Off: the replay stays on the
// submitting thread. What comes with it, each with a switch of its own:
//   RX_VK_RT_PRIO=64        the render thread's priority raised by so many steps (vk_replay.cpp)
//   RX_VK_RT_SPIN_US=300    how long it watches for its next job before it sleeps, where a core is kept for it
//   RX_VK_COLLECT_AHEAD=1   the written pages looked for where the submit is made (vk_memory.cpp)
//   RX_VK_RECORDER_PIN=next the recorder on the core beside it
//   HOS_RESERVE_CORE=1, HOS_SPIN_US=60, HOS_SPIN_OTHER_US=60   (host/hos_main.c)
// Beside it, off unless set: RX_VK_OVERLAP2=4, the frame loop in the console's order (console_order.h), and with that RX_VK_CO_LIVE.
#pragma once

#include <cstdlib>
#include <cstring>

#include "hyrule_env.h"

namespace mkwvk::turbo {

inline bool set_on(const char* e) { return e && *e && !env_value_off(e); }
inline bool set_off(const char* e) { return e && env_value_off(e); }

/// The switch, and nothing beside it that keeps the replay where it was
inline bool on() {
    static const bool v = set_on(std::getenv("RX_VK_TURBO")) && !set_off(std::getenv("RX_VK_ASYNC")) && !set_off(std::getenv("RX_VK_CAPTURE"));
    return v;
}
/// A number that is `with` under the switch and `without` else, unless its variable is set
inline int value(const char* name, int with, int without) {
    const char* e = std::getenv(name);
    return e && *e ? std::atoi(e) : on() ? with : without;
}

/// RX_VK_OVERLAP2=4 (or console), only with the switch: the frame loop in the console's order (console_order.h, after Longshot Oberon's CO1). Oberon's
/// values 1 to 3, an older way that copied every small buffer of a frame, are not here
inline bool console_order() {
    static const bool v = [] {
        const char* e = std::getenv("RX_VK_OVERLAP2");
        return on() && e && (!std::strcmp(e, "4") || !std::strcmp(e, "console"));
    }();
    return v;
}
/// RX_VK_CO_LIVE (after Longshot Oberon's CO2; on with the console's order, 1: with the switch alone, 0 off): the replay reads the game's memory where
/// it lies, as the console's GPU does, and a submit's capture only lists the written pages: no copies of them, no buffers for those, no late pages
inline bool live_reads() {
    static const bool v = on() && value("RX_VK_CO_LIVE", 1, 0) != 0 && (console_order() || set_on(std::getenv("RX_VK_CO_LIVE")));
    return v;
}
/// (after Longshot Oberon's D1, D2, D4 and R4; each off unless set to 1, only with the console's order; vk_api.h CO_HOOK_*) RX_VK_CO_NOWAIT: a frame's end reads some of
/// the GPU's results a frame older, and one block is reset by the GPU. RX_VK_CO_LATE: the wait for the GPU is not right after the signal but where the frame first
/// writes what that may still read; a frame of fewer than RX_VK_CO_LIGHT (1000) draws and dispatches still waits at the signal. RX_VK_CO_DEPTH_OLD: a light's
/// record is always the one of the frame before last
inline bool co_nowait() {
    static const bool v = console_order() && set_on(std::getenv("RX_VK_CO_NOWAIT"));
    return v;
}
inline bool co_late() {
    static const bool v = console_order() && set_on(std::getenv("RX_VK_CO_LATE"));
    return v;
}
inline bool co_depth_old() {
    static const bool v = console_order() && set_on(std::getenv("RX_VK_CO_DEPTH_OLD"));
    return v;
}
inline int64_t co_light() {
    const char* e = std::getenv("RX_VK_CO_LIGHT");
    return e && *e ? std::atoll(e) : 1000;
}

} // namespace mkwvk::turbo
