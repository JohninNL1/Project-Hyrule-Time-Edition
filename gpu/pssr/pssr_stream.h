// Streaming validation/splitter for system Psml MFSR2 command packets.
// (In a folder of its own: the prepared shaders are bound to every header in gpu/vk, and a finished package has to stay one that fits. tests/test_ps5_pssr.py)
#pragma once

#include "qssr_stream.h"

namespace qssr_stream {

constexpr uint32_t kBlockWords = 0x10000;     // (0x40000 bytes of per-frame commands)
/// Append the driver scratch-register restore command used after a native upscaler packet stream (gpu/vk/qssr_stream.cpp), and write the whole block back to
/// memory for the GPU. Returns the new word count, or 0 when there is no room or scratch storage is unavailable.
uint32_t append_scratch(uint32_t* words, uint32_t capacity, uint32_t count);

} // namespace qssr_stream

namespace pssr_stream {

struct Frame {
    const uint32_t* words = nullptr;
    uint32_t count = 0;
};

inline bool known(const Frame& f) {
    if (!f.words || !f.count || f.count > qssr_stream::kBlockWords) return false;
    bool dispatched = false;
    uint32_t at = 0;
    while (at < f.count) {
        const uint32_t header = f.words[at];
        const uint32_t kind = header >> 30;
        uint32_t n = 1;
        if (header == 0xffff1000u || kind == 2) {
            n = 1;
        } else if (kind == 3) {
            n = ((header >> 16) & 0x3fffu) + 2;
            if (n > f.count - at) return false;
            if (((header >> 8) & 0xffu) != qssr_stream::kNop) {
                // (a command goes through the driver whole, which writes less than 1 KB in line; data stays in the block, of any size)
                if (n > qssr_stream::kPieceWords) return false;
                dispatched = true;
            }
        } else {
            return false;
        }
        at += n;
    }
    return dispatched;
}

template <class Piece>
bool pieces(const Frame& f, Piece piece) {
    if (!known(f)) return false;
    uint32_t from = 0, at = 0;
    const auto send = [&] {
        if (at > from) piece(f.words + from, at - from);
        from = at;
    };
    while (at < f.count) {
        const uint32_t header = f.words[at];
        const uint32_t kind = header >> 30;
        const bool filler = header == 0xffff1000u || kind == 2;
        const uint32_t n = filler ? 1 : ((header >> 16) & 0x3fffu) + 2;
        const bool data = filler || ((header >> 8) & 0xffu) == qssr_stream::kNop;
        if (data || at + n - from > qssr_stream::kPieceWords) send();
        at += n;
        if (data) from = at;
    }
    send();
    return true;
}

} // namespace pssr_stream
