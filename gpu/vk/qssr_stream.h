// A QSSR frame as commands in a Vulkan command buffer: no submit of its own, no wait for the GPU, any number of frames under way. An extension beside
// the shared bridge's API v1 (third_party/qssr), whose source it runs unchanged; v1's own dispatch submits and waits.
//
// How: the module writes a frame's commands (PM4: compute dispatches and what orders them) into a block of memory. emit() lets the bridge do that into
// a block of the frame's own and stops where the bridge would submit. The caller records the pieces with vkCmdUpdateBuffer into one marked buffer:
// RADV writes an update of less than 1 KB into the command stream in line, through ac_emit_cp_write_data, and the title's link puts qssr_stream.cpp in
// front of that function (--wrap): for the marked address it writes the data as commands, in place of a command that would copy it. (The console runs no
// indirect buffers of a title's, so the block cannot simply be called.)
//
// What the caller owes: a full barrier before the pieces and one after; another compute pipeline at the next dispatch than at the last one (the driver
// does not know that its compute registers were changed; a change of pipeline sends the pipeline's again); and a block kept until the GPU is done.
//
// Two registers no pipeline sends again: COMPUTE_USER_DATA_0 and _1, where the driver has its compute scratch memory (GFX10; 638 of the game's 134233
// compute programs use it). It sets them at the start of a submit alone, and a frame's commands write over them. So a frame's last command loads them
// back from a small table, and qssrStreamSubmitting copies the driver's values into that table from the start of each submit, before it is sent.
#pragma once

#include <cstdint>

#include "qssr_vulkan_bridge.h"

namespace qssr_stream {

constexpr int kVersion = 1;
constexpr int32_t ERR_LAYOUT = 0x7fff0101;    // (the module's commands are not those this was tested with: the frame is not to be recorded)
constexpr uint32_t kPieceWords = 255;         // (the driver writes less than 1 KB in line)

/// Memory for one frame's commands and what they point at
struct Block {
    uint32_t* words = nullptr;
    int64_t physical = -1;
};
bool make_block(Block& b);
void free_block(Block& b);

/// The bridge's own three (its module, its context for one output size), by other names: a program may hold v1 as well
int32_t create(VkPhysicalDevice physical, VkDevice device, VkQueue queue, uint32_t family, const QssrBridgeParams& params, QssrBridge** out);
void destroy(QssrBridge* bridge);
void defaults(QssrBridgeFrame& f, uint32_t out_w, uint32_t out_h);
/// The context's memory, in bytes
uint64_t context_bytes(const QssrBridge* bridge);

struct Frame {
    const uint32_t* words = nullptr;
    uint32_t count = 0;
};
/// One frame's commands into b. fresh: with no history, as the first frame of a new context. 0, or the bridge's or the module's error, or ERR_LAYOUT.
/// Frames run in the order they are emitted in
int32_t emit(QssrBridge* bridge, const QssrBridgeFrame& f, const Block& b, bool fresh, Frame& out);

/// Whether every packet is one the frames of the tests had, and whole
bool known(const Frame& f);
/// The frame in pieces of whole packets, for piece(words, count) to record in this order. The data between the packets stays behind: the commands
/// reach it in the block. false: not known, and nothing was asked of piece
template <class Piece>
bool pieces(const Frame& f, Piece piece);

/// The title's hook on sceAgcDriverSubmitDcb calls this with the submit's description before it is sent (host/ps5/win32_ps5.c)
extern "C" void qssrStreamSubmitting(const void* description);

/// The buffer address whose updates are commands (0: none), and how many words the driver has taken as such
void mark(uint64_t address);
uint64_t taken();

// ----
constexpr uint32_t kNop = 0x10;
inline uint32_t packet_words(uint32_t header) { return header == 0xffff1000u ? 1 : (header >> 16 & 0x3fffu) + 2; }

template <class Piece>
bool pieces(const Frame& f, Piece piece) {
    if (!known(f)) return false;
    uint32_t from = 0, at = 0;
    const auto send = [&] {
        if (at > from) piece(f.words + from, at - from);
        from = at;
    };
    while (at < f.count) {
        const uint32_t header = f.words[at], n = packet_words(header);
        const bool data = (header >> 8 & 0xffu) == kNop;
        if (data || at + n - from > kPieceWords) send();
        at += n;
        if (data) from = at;
    }
    send();
    return true;
}

}  // namespace qssr_stream
