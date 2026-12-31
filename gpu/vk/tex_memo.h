// What a texture handle resolved to, kept for the next draw that binds it (vk_draw.cpp build_descriptors; after Longshot Oberon's TM1 and TG1). A bind
// of a texture seen before asked three tables: the slot's version, the view's (handle_hits) and the sampler's, each a wait on memory of its
// own, for some 12,000 textures of a heavy frame. Here one entry of 64 bytes answers, found by its handle in a table of 8 KB that
// stays in the nearest cache. The container alone: what makes an entry stand (the generations) is looked at by vk_draw.cpp's
// tex_memo_find, and tests/test_chunk_map.py checks the container by itself.
#pragma once

#include <cstdint>

#include <vulkan/vulkan_core.h>

namespace mkwvk {
struct Texture;

struct TexMemo {
    static constexpr uint32_t kSets = 512, kWays = 4;   // (2,048 textures, 128 KB a recording thread)
    struct Entry {
        VkImageView view;
        VkSampler sampler;
        Texture* tex;
        uint64_t destroy_gen;   // (texture_destroy_generation it is known good at)
        uint32_t reg;           // (registrations_generation, sampler_registrations_generation: their low 32 bits)
        uint32_t samp_gen;
        uint32_t samp_frame;    // (the present, while the samplers' book watches; else 0)
        uint32_t slot_version;
        uint32_t epoch;         // (texture_epoch it was last touched in)
        uint32_t handle;
        uint8_t key;            // (key_of; 0: empty)
        uint8_t next;           // (way 0's: the set's next way to fill)
    };
    static_assert(sizeof(Entry) == 64);
    alignas(64) uint32_t tag[kSets][kWays]{};   // (the entries' handles; 0: empty, and no texture's)
    alignas(64) Entry e[kSets][kWays]{};
    int64_t hits = 0, misses = 0;

    /// table: an element of a handle table, whose colour textures a depth comparison turns away in its own way
    static uint8_t key_of(VkImageViewType type, bool compare, bool table) {
        return (uint8_t)(0x80u | ((unsigned)type & 7u) | (compare ? 8u : 0u) | (table ? 16u : 0u));
    }
    static uint32_t set_of(uint32_t handle) { return handle * 0x9E3779B1u >> 23; }
    Entry* at(uint32_t handle, uint8_t key) {
        const uint32_t s = set_of(handle);
        for (uint32_t w = 0; w < kWays; w++)
            if (tag[s][w] == handle && e[s][w].key == key) return &e[s][w];
        return nullptr;
    }
    /// The entry to fill for (handle, key): its own, or the set's oldest
    Entry& take(uint32_t handle, uint8_t key) {
        const uint32_t s = set_of(handle);
        Entry* to = at(handle, key);
        if (!to) {
            const uint8_t w = e[s][0].next;
            e[s][0].next = (uint8_t)((w + 1) % kWays);
            to = &e[s][w];
        }
        tag[s][to - e[s]] = handle;
        to->handle = handle, to->key = key;
        return *to;
    }
    /// A handle about to be bound: its entry fetched
    void fetch(uint32_t handle) const {
        const uint32_t s = set_of(handle);
        for (uint32_t w = 0; w < kWays; w++)
            if (tag[s][w] == handle) __builtin_prefetch(&e[s][w]);
    }
};
} // namespace mkwvk
