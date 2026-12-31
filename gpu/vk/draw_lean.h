// The descriptors of a draw on their way to the driver, with less done per draw (vk_draw.cpp bind_descriptors; Longshot #2949, #3048, #3251
// and #3328, after Longshot Oberon). The questions of draw_key.h, whose text the prepared package's identity holds, asked faster beside
// it: a write's words compared and kept in place without a store where nothing changed, the words of a whole set written in one go, and a
// descriptor update template's data, which the driver takes without looking at each write's type. Plain functions of their arguments:
// tests/test_draw_fast.py holds them against draw_key.h's.
#pragma once

#include <cstddef>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <vector>

#include <vulkan/vulkan_core.h>

#include "hyrule_env.h"

namespace mkwvk::draw_lean {

/// A switch with a check: 1 on (unset), 0 off, 2 ("2" or "check") both ways, compared
inline int mode_of(const char* name) {
    const char* e = getenv(name);
    return !e || !*e ? 1 : !std::strcmp(e, "2") || !std::strcmp(e, "check") ? 2 : env_value_off(e) ? 0 : 1;
}

/// bind_descriptors turns a combined image sampler away: no sampler, or no view on a device without null descriptors
inline bool image_unbindable(const VkDescriptorImageInfo& i, bool null_descriptor) {
    return !i.sampler || (!null_descriptor && !i.imageView);
}

/// How many words draw_key.h's words_append gives w: its type and binding, then 3 a buffer, 2 an image, 1 a texel view
inline size_t words_of(const VkWriteDescriptorSet& w) {
    return 1 + (size_t)w.descriptorCount * (w.pBufferInfo ? 3 : w.pImageInfo ? 2 : w.pTexelBufferView ? 1 : 0);
}

/// words_same_store (draw_key.h): 1 the words in [o, end) are w's, 0 they were not and are now, -1 they are not of w's size
inline int words_same_store(const VkWriteDescriptorSet& w, uint64_t* o, const uint64_t* end) {
    static_assert(sizeof(VkBuffer) == 8 && sizeof(VkSampler) == 8 && sizeof(VkImageView) == 8 && sizeof(VkBufferView) == 8);
    if ((size_t)(end - o) != words_of(w)) return -1;
    bool same = true;
    const auto put = [&](uint64_t& at, uint64_t v) {
        if (at != v) at = v, same = false;
    };
    put(*o++, (uint64_t)w.descriptorType << 32 | w.dstBinding);
    if (const VkDescriptorBufferInfo* b = w.pBufferInfo) {
        for (uint32_t k = 0; k < w.descriptorCount; k++, b++, o += 3) put(o[0], (uint64_t)b->buffer), put(o[1], b->offset), put(o[2], b->range);
    } else if (const VkDescriptorImageInfo* i = w.pImageInfo) {
        for (uint32_t k = 0; k < w.descriptorCount; k++, i++, o += 2) put(o[0], (uint64_t)i->sampler), put(o[1], (uint64_t)i->imageView);
    } else if (const VkBufferView* v = w.pTexelBufferView) {
        for (uint32_t k = 0; k < w.descriptorCount; k++) put(*o++, (uint64_t)v[k]);
    }
    return same ? 1 : 0;
}

/// draw_key.h's words_append of n writes one after another, and where each write's words begin: out sized once and filled, where
/// words_append grows it a word at a time (RX_VK_PUSH_WORDS_BULK)
inline void words_store_all(const VkWriteDescriptorSet* w, size_t n, std::vector<uint64_t>& out, std::vector<uint32_t>& at) {
    static_assert(sizeof(VkDescriptorBufferInfo) == 24 && offsetof(VkDescriptorBufferInfo, offset) == 8 && offsetof(VkDescriptorBufferInfo, range) == 16);
    size_t total = 0;
    for (size_t i = 0; i < n; i++) total += words_of(w[i]);
    out.resize(total), at.resize(n);
    uint64_t* o = out.data();
    for (size_t i = 0; i < n; i++) {
        const VkWriteDescriptorSet& x = w[i];
        const uint32_t c = x.descriptorCount;
        at[i] = (uint32_t)(o - out.data());
        *o++ = (uint64_t)x.descriptorType << 32 | x.dstBinding;
        if (x.pBufferInfo) {
            std::memcpy(o, x.pBufferInfo, (size_t)c * 24), o += (size_t)c * 3;
        } else if (x.pImageInfo) {
            for (uint32_t k = 0; k < c; k++) *o++ = (uint64_t)x.pImageInfo[k].sampler, *o++ = (uint64_t)x.pImageInfo[k].imageView;
        } else if (x.pTexelBufferView) {
            std::memcpy(o, x.pTexelBufferView, (size_t)c * 8), o += c;
        }
    }
}

// ---- descriptor update templates (RX_VK_CMD_FAST) ----
// A template's data here is the writes' infos packed in turn: right only for writes that are the template's entries, binding by binding,
// with their counts and types. Both sides are named by a hash of those (sig), compared at every draw
inline uint64_t template_sig(uint64_t h, uint32_t binding, uint32_t count, VkDescriptorType type) {
    h ^= (uint64_t)binding << 40 ^ (uint64_t)count << 8 ^ (uint64_t)type;
    return (h + 0x9e3779b97f4a7c15ull) * 0xff51afd7ed558ccdull;
}
/// The bytes one descriptor of a type takes in the data; 0: a type no draw here writes
inline size_t template_stride(VkDescriptorType type) {
    switch (type) {
    case VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER: case VK_DESCRIPTOR_TYPE_STORAGE_BUFFER: return sizeof(VkDescriptorBufferInfo);
    case VK_DESCRIPTOR_TYPE_COMBINED_IMAGE_SAMPLER: case VK_DESCRIPTOR_TYPE_STORAGE_IMAGE: return sizeof(VkDescriptorImageInfo);
    case VK_DESCRIPTOR_TYPE_UNIFORM_TEXEL_BUFFER: case VK_DESCRIPTOR_TYPE_STORAGE_TEXEL_BUFFER: return sizeof(VkBufferView);
    default: return 0;
    }
}
struct TemplateShape {
    std::vector<VkDescriptorUpdateTemplateEntry> entries;
    size_t bytes = 0;
    uint64_t sig = 0;
    bool ok = true;
    void add(uint32_t binding, uint32_t count, VkDescriptorType type) {
        if (!count) return;
        const size_t stride = template_stride(type);
        if (!stride) ok = false;
        entries.push_back({binding, 0, count, type, bytes, stride});
        bytes += count * stride;
        sig = template_sig(sig, binding, count, type);
    }
};
/// The writes packed as the data of a template of `bytes` and `sig`: true; false where they are not its entries (dst is then of no use)
inline bool template_pack(const VkWriteDescriptorSet* w, size_t n, size_t bytes, uint64_t sig, uint8_t* dst) {
    uint64_t h = 0;
    size_t at = 0;
    for (size_t i = 0; i < n; i++) {
        const VkWriteDescriptorSet& x = w[i];
        if (!x.descriptorCount) continue;
        h = template_sig(h, x.dstBinding, x.descriptorCount, x.descriptorType);
        const void* src = x.pBufferInfo ? (const void*)x.pBufferInfo : x.pImageInfo ? (const void*)x.pImageInfo : (const void*)x.pTexelBufferView;
        const size_t size = x.descriptorCount * (x.pBufferInfo || x.pImageInfo ? 24 : sizeof(VkBufferView));
        static_assert(sizeof(VkDescriptorBufferInfo) == 24 && sizeof(VkDescriptorImageInfo) == 24);
        if (!src || at + size > bytes) return false;
        if (size == 24) std::memcpy(dst + at, src, 24);
        else std::memcpy(dst + at, src, size);
        at += size;
    }
    return h == sig && at == bytes;
}
/// The same question without the packing
inline bool template_fits(const VkWriteDescriptorSet* w, size_t n, size_t bytes, uint64_t sig) {
    uint64_t h = 0;
    size_t at = 0;
    for (size_t i = 0; i < n; i++) {
        if (!w[i].descriptorCount) continue;
        h = template_sig(h, w[i].dstBinding, w[i].descriptorCount, w[i].descriptorType);
        at += w[i].descriptorCount * (w[i].pBufferInfo || w[i].pImageInfo ? 24 : sizeof(VkBufferView));
    }
    return h == sig && at == bytes;
}

} // namespace mkwvk::draw_lean
