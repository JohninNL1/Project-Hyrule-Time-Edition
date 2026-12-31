// SPDX-License-Identifier: GPL-3.0-or-later
// Which of the game's pictures the eyes are made from (docs/headset.md): the game draws about 40 a second, the headset gets 60. The world is
// shown a little later than it is known, always as much later, so that there is a picture before and one after nearly every time shown; the
// one for that very time is made from those two (world.comp MOVE, LAND). After VIVR's BLEND 60 (vivr-qssr, GPL-3.0-or-later), which has fixed
// thirds; here it follows the game's own times, so an uneven 38 a second still moves evenly. Tested on a PC (tests/test_headset.py).
#pragma once
#include "headset.h"

namespace headset {

/// One of the game's pictures. at: when its world was; arrived: since when the eyes may be made from it (both in microseconds); follows: its
/// motion leads to the picture before it (no cut, none left out)
struct Shown { int set = -1; uint64_t at = 0, arrived = 0; bool follows = false; };
/// What to show: `part` of the way from one to the other (sets), or with from < 0 the picture `to` as it is. at: its world's time
struct Pair { int from = -1, to = -1; float part = 1; uint64_t at = 0; };

constexpr uint64_t kGap = 60000, kMostLag = 120000;   // (further apart, two pictures are not one movement)

struct Flow {
    uint64_t lag = 0, seen = 0, last = 0;
    /// s: the newest n pictures, the newest first
    Pair choose(const Shown* s, int n, uint64_t now) {
        if (n <= 0) return {};
        const auto joined = [&](int i) { return i + 1 < n && s[i].follows && s[i].at > s[i + 1].at && s[i].at - s[i + 1].at <= kGap; };
        if (s[0].at != seen) {
            // (it came: what was shown until now may be no later than the one before it. The latest of late decides, and that wears off)
            seen = s[0].at;
            if (joined(0) && s[0].arrived > s[1].at) lag = std::min(std::max(s[0].arrived - s[1].at, lag > 100 ? lag - 100 : 0), kMostLag);
        }
        const uint64_t t = std::max(now > lag ? now - lag : 0, last);
        int i = 0;   // (the oldest that is not yet over)
        while (i + 1 < n && s[i + 1].at >= t) i++;
        const auto whole = [&](int k) { return last = std::max(last, std::min(t, s[k].at)), Pair{-1, s[k].set, 1, s[k].at}; };
        if (s[i].at <= t || i + 1 >= n) return whole(i);
        if (!joined(i)) return whole(i + 1);
        const float part = float(t - s[i + 1].at) / float(s[i].at - s[i + 1].at);
        if (part >= .95f) return whole(i);
        if (part <= .05f) return whole(i + 1);
        last = t;
        return {s[i + 1].set, s[i].set, part, t};
    }
};

/// Where the head is taken to have been between two of them
inline Tracking mixed(const Tracking& a, const Tracking& b, float part) {
    Tracking r = b;
    for (int e = 0; e < 2; e++) {
        float same = 0, size = 0;
        for (int i = 0; i < 4; i++) same += a.q[e][i] * b.q[e][i];
        for (int i = 0; i < 4; i++) r.q[e][i] = (1 - part) * (same < 0 ? -a.q[e][i] : a.q[e][i]) + part * b.q[e][i], size += r.q[e][i] * r.q[e][i];
        size = std::sqrt(size);
        for (int i = 0; i < 4; i++) r.q[e][i] = size > .1f ? r.q[e][i] / size : b.q[e][i];
        for (int i = 0; i < 3; i++) r.eye[e][i] = (1 - part) * a.eye[e][i] + part * b.eye[e][i];
    }
    return r;
}

}   // namespace headset
