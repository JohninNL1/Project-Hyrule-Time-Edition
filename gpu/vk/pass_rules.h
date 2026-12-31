// Two rules of the replay with no state of their own: when draws that read the targets they write may share a pass, and how long a
// submission's parts are. tests/test_draw_fast.py checks both.
#pragma once

#include <algorithm>
#include <cstdint>

namespace mkwvk {

/// (after Longshot Oberon's FBRUN1) A run of draws that each read a target they write themselves (snow, water). Each such draw is left as it
/// is, but the next one then "wrote a target an earlier draw sampled" and got a pass of its own behind a barrier. The game puts no barrier
/// between them (one of its own ends the pass, as ever), so they stay in one pass. Only where every target in question is both read and
/// written by this draw and by each draw before it that read it: alone holds the targets a draw of the pass read without writing them
inline bool feedback_run(uint16_t writes, uint16_t samples, uint16_t written, uint16_t sampled, uint16_t alone) {
    if (samples & written & ~writes) return false;   // (reads what the pass wrote and does not write it: a pass of its own)
    const uint16_t conflict = writes & sampled;
    return conflict && !(conflict & ~samples) && !(conflict & alone);
}

/// (after Longshot Oberon's PARTFB1; Longshot #3903) How long the parts are from a submission's third on, by the recordings the GPU has not
/// finished: 1 short (it is nearly through), 2 twice that, 3 the longest. Each step down needs one recording less than the step up, so the
/// length does not change back and forth. prior: the level of the part before; parts: the submission's parts so far
inline int part_level(uint64_t pending, int prior, int parts) {
    if (pending < 2 || (pending == 2 && prior == 1)) return 1;
    if (pending < 4 || (pending == 4 && prior <= 2)) return 2;
    return std::min(parts, 3);
}
} // namespace mkwvk
