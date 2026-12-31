// SPDX-License-Identifier: GPL-3.0-or-later
// The PC-prepared driver caches of the renderer's own large compute kernels (AMD FSR 4 Lite's networks): prepared/hyrule_kernels.pack.
// The guest's programs have theirs in hyrule_driver.pack, admitted before the guest starts. This one is not opened at the start: the
// kernels' owner reads its one record when it is first chosen, and the console never compiles what is missing (the owner then says no).
//
// The file (nx2/build_offline_driver.py has gpu/offline_driver_kernels.cpp write it, little endian):
//   Header, then `count` rows, then the rows' data in their order without gaps, then the SHA-256 (64 hex digits) of header and rows.
#pragma once
#include <array>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
#include "sha256.h"
namespace mkwvk::prepared_kernels {

struct Header {
    char magic[8];            // ("OBKRN001")
    uint32_t vendor, device;
    uint8_t uuid[16];         // (the driver's pipelineCacheUUID)
    char kernels[64];         // (what they were compiled from: nx2/fsr4_sets.py kernels_identity)
    uint32_t count, zero;
};
struct Row {
    char name[24];            // (zero padded)
    uint64_t offset, size;
    char sha256[64];
};
static_assert(sizeof(Header) == 104 && sizeof(Row) == 104);
inline constexpr char kMagic[9] = "OBKRN001";
inline constexpr char kRenderer[] = "renderer";   // (the renderer's own small ones: host_kernel.h)
inline constexpr uint32_t kMostRows = 64;
inline constexpr uint64_t kMostBytes = 64u << 20;   // (a record's)

struct Identity {
    uint32_t vendor = 0, device = 0;
    std::array<uint8_t, 16> uuid{};
    std::string kernels;
};

/// The table, checked against the file's length and its own digest. false: why says what is wrong
inline bool read_table(std::FILE* f, const Identity& id, std::vector<Row>& rows, std::string& why) {
    const auto no = [&](const char* text) { return why = text, false; };
    Header h{};
    if (std::fseek(f, 0, SEEK_END) != 0) return no("its file cannot be read");
    const long long length = std::ftell(f);
    if (std::fseek(f, 0, SEEK_SET) != 0 || std::fread(&h, sizeof h, 1, f) != 1 || std::memcmp(h.magic, kMagic, 8) != 0 || h.zero ||
        !h.count || h.count > kMostRows)
        return no("its file is not right");
    if (h.vendor != id.vendor || h.device != id.device || std::memcmp(h.uuid, id.uuid.data(), 16) != 0) return no("it is for another driver");
    if (id.kernels.size() != 64 || std::memcmp(h.kernels, id.kernels.data(), 64) != 0) return no("it is for another build's kernels");
    std::vector<Row> read(h.count);
    if (std::fread(read.data(), sizeof(Row), h.count, f) != h.count) return no("its table is cut short");
    uint64_t at = sizeof h + sizeof(Row) * uint64_t(h.count);
    for (size_t i = 0; i < read.size(); i++) {
        const Row& r = read[i];
        if (!r.name[0] || r.name[sizeof r.name - 1] || r.offset != at || r.size < 32 || r.size > kMostBytes) return no("its table is not right");
        for (size_t k = 0; k < i; k++)
            if (!std::strncmp(read[k].name, r.name, sizeof r.name)) return no("its table names a record twice");
        at += r.size;
    }
    char digest[64];
    if (length < 0 || uint64_t(length) != at + sizeof digest || std::fseek(f, (long)at, SEEK_SET) != 0 ||
        std::fread(digest, sizeof digest, 1, f) != 1)
        return no("its length differs");
    asset_hash::Sha256 hash;
    hash.update(&h, sizeof h), hash.update(read.data(), sizeof(Row) * read.size());
    if (std::memcmp(hash.finish().data(), digest, sizeof digest) != 0) return no("its table's SHA-256 differs");
    rows = std::move(read);
    return true;
}

/// One record: a VkPipelineCache's data, its digest and driver header checked
inline bool read(const std::string& path, const Identity& id, const char* name, std::vector<uint8_t>& out, std::string& why) {
    out.clear();
    std::FILE* f = std::fopen(path.c_str(), "rb");
    if (!f) return why = "this package was prepared without it", false;
    struct Close { std::FILE* f; ~Close() { std::fclose(f); } } close{f};
    std::vector<Row> rows;
    if (!read_table(f, id, rows, why)) return false;
    for (const Row& r : rows) {
        if (std::strncmp(r.name, name, sizeof r.name) != 0) continue;
        std::vector<uint8_t> data((size_t)r.size);
        if (std::fseek(f, (long)r.offset, SEEK_SET) != 0 || std::fread(data.data(), 1, data.size(), f) != data.size()) return why = "its record cannot be read", false;
        asset_hash::Sha256 hash;
        hash.update(data.data(), data.size());
        if (std::memcmp(hash.finish().data(), r.sha256, sizeof r.sha256) != 0) return why = "its record's SHA-256 differs", false;
        uint32_t w[4];
        std::memcpy(w, data.data(), sizeof w);
        if (w[0] < 32 || w[0] > data.size() || w[1] != 1 || w[2] != id.vendor || w[3] != id.device || std::memcmp(data.data() + 16, id.uuid.data(), 16) != 0)
            return why = "its record is for another driver", false;
        return out = std::move(data), true;
    }
    return why = "it has no record of them", false;
}

} // namespace mkwvk::prepared_kernels
