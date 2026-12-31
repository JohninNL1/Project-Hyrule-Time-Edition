// Native SPIR-V pack admission adapted from SpaceAnimalsRecomp ps5_fg_lossless.cpp.
// Metadata only: shader bytes stay in the local owner-supplied pack.
#pragma once
#include "sha256.h"
#include <map>
#include <vector>

namespace mkwvk::lossless {
using ShaderModules = std::map<uint32_t, std::vector<uint32_t>>;
inline constexpr size_t pack_bytes = 327948;
inline constexpr char pack_sha256[] = "eb4db9fdfdd94de18c15b739c25a146865d2580ef4c141bdcc9d8de3894e2d7d";

inline bool valid_module(const std::vector<uint32_t>& words) {
    if (words.size() < 5 || words[0] != 0x07230203 || words[1] < 0x00010000 || words[1] > 0x00010600 ||
        !words[3] || words[3] > 16 * 1024 * 1024 || words[4]) return false;
    bool entry = false, memory_model = false, function = false, function_end = false;
    for (size_t offset = 5; offset < words.size();) {
        const uint32_t length = words[offset] >> 16, opcode = words[offset] & 65535;
        if (!length || length > words.size() - offset) return false;
        if (opcode == 14) { if (length != 3) return false; memory_model = true; }
        if (opcode == 15) {
            if (length < 5 || words[offset + 1] != 5 || !words[offset + 2] || words[offset + 2] >= words[3]) return false;
            const char* name = reinterpret_cast<const char*>(words.data() + offset + 3);
            if (!*name || !std::memchr(name, 0, (length - 3) * sizeof(uint32_t))) return false;
            entry = true;
        }
        if (opcode == 54) { if (length != 5) return false; function = true; }
        if (opcode == 56) { if (length != 1) return false; function_end = true; }
        offset += length;
    }
    return entry && memory_model && function && function_end;
}

inline bool load_pack(const char* path, ShaderModules& modules, std::string& error) {
    modules.clear(); error.clear();
    if (!path || !*path) { error = "empty Lossless shader pack path"; return false; }
    FILE* file = std::fopen(path, "rb");
    if (!file) { error = std::string("cannot open Lossless shader pack ") + path; return false; }
    const auto fail = [&]() { std::fclose(file); modules.clear(); error = std::string("invalid Lossless shader pack ") + path; return false; };
    if (std::fseek(file, 0, SEEK_END)) return fail();
    const long bytes = std::ftell(file);
    if (bytes != static_cast<long>(pack_bytes) || std::fseek(file, 0, SEEK_SET)) return fail();
    // Hash and parse the same bounded snapshot, including if the owner updates
    // a writable override in place while this read is in progress.
    std::vector<unsigned char> data(pack_bytes);
    if (std::fread(data.data(), 1, data.size(), file) != data.size() || std::ferror(file)) return fail();
    asset_hash::Sha256 hash;
    hash.update(data.data(), data.size());
    if (hash.finish() != pack_sha256) return fail();
    size_t offset = 8;
    const auto word = [&](uint32_t& value) {
        if (data.size() - offset < 4) return false;
        const auto* b = data.data() + offset; offset += 4;
        value = uint32_t(b[0]) | uint32_t(b[1]) << 8 | uint32_t(b[2]) << 16 | uint32_t(b[3]) << 24;
        return true;
    };
    uint32_t count;
    if (std::memcmp(data.data(), "LSFGSPV1", 8) || !word(count) || count != 25) return fail();
    for (uint32_t i = 0; i < count; ++i) {
        uint32_t id, size;
        if (!word(id) || !word(size) || !(id == 255 || id == 256 || (id >= 280 && id <= 302)) ||
            modules.count(id) || size < 5 || size > 1024 * 1024 ||
            static_cast<uint64_t>(size) * 4 > static_cast<uint64_t>(data.size() - offset)) return fail();
        std::vector<uint32_t> words(size);
        for (auto& value : words) if (!word(value)) return fail();
        if (!valid_module(words)) return fail();
        modules.emplace(id, std::move(words));
    }
    if (offset != data.size()) return fail();
    std::fclose(file);
    return true;
}
}
