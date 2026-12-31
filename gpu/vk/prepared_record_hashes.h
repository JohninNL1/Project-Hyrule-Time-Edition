// PC-sealed fingerprints for the immutable payload ranges consumed on demand.
#pragma once
#include <algorithm>
#include <array>
#include <bit>
#include <charconv>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <memory>
#include <string>
#include <string_view>
#include <vector>
#include "sha256.h"

namespace mkwvk::prepared_hashes {
using Digest = std::array<uint8_t, 32>;
enum class Source { Program, Driver };

inline std::string hex(const Digest& digest) {
    constexpr char digits[] = "0123456789abcdef";
    std::string text(64, '0');
    for (size_t i = 0; i < digest.size(); ++i) {
        text[i * 2] = digits[digest[i] >> 4];
        text[i * 2 + 1] = digits[digest[i] & 15];
    }
    return text;
}

inline std::string sha256(const void* bytes, size_t size) {
    asset_hash::Sha256 hash;
    hash.update(bytes, size);
    return hash.finish();
}

inline bool read_manifest(const std::string& path, std::string& text) {
    std::unique_ptr<FILE, int(*)(FILE*)> file(std::fopen(path.c_str(), "rb"), std::fclose);
    if (!file) return false;
    char buffer[2048];
    const size_t size = std::fread(buffer, 1, sizeof buffer, file.get());
    if (!size || size == sizeof buffer || std::ferror(file.get())) return false;
    text.assign(buffer, size);
    return true;
}

struct Manifest {
    uint64_t seed_bytes = 0;
    std::string program_manifest_hash, driver_manifest_hash, program_table_hash, driver_table_hash;
};

inline bool load_manifest(const std::string& dir, uint64_t stamp, Source source, std::string_view original, Manifest& manifest) {
    std::string text;
    if (!read_manifest(dir + "/records.manifest", text)) return false;
    std::string_view rest(text);
    const auto value = [&](std::string_view prefix) -> std::string_view {
        const auto end = rest.find('\n');
        if (end == rest.npos || !rest.starts_with(prefix) || prefix.size() >= end) return {};
        const auto field = rest.substr(prefix.size(), end - prefix.size());
        rest.remove_prefix(end + 1);
        return field;
    };
    constexpr std::string_view magic = "HYRULE_RECORD_HASHES_1\n";
    if (!rest.starts_with(magic)) return false;
    rest.remove_prefix(magic.size());
    constexpr std::string_view digits = "0123456789abcdef";
    const auto number = [](std::string_view field, uint64_t& result, int base) {
        if (field.empty()) return false;
        const auto end = field.data() + field.size();
        const auto parsed = std::from_chars(field.data(), end, result, base);
        return parsed.ec == std::errc{} && parsed.ptr == end;
    };
    const auto digest = [&](std::string_view prefix, std::string& result) {
        const auto field = value(prefix);
        if (field.size() != 64 || field.find_first_not_of(digits) != field.npos) return false;
        result = field;
        return true;
    };
    const auto stamp_field = value("program_stamp ");
    uint64_t kept = 0;
    if (stamp_field.size() != 16 || stamp_field.find_first_not_of(digits) != stamp_field.npos ||
        !number(stamp_field, kept, 16) || kept != stamp ||
        !digest("program_manifest_sha256 ", manifest.program_manifest_hash) ||
        !digest("driver_manifest_sha256 ", manifest.driver_manifest_hash) ||
        !number(value("seed_bytes "), manifest.seed_bytes, 10) || manifest.seed_bytes < 16 ||
        !digest("program_hashes_sha256 ", manifest.program_table_hash) ||
        !digest("driver_hashes_sha256 ", manifest.driver_table_hash) || rest != "complete 1\n") return false;

    const bool driver = source == Source::Driver;
    const auto& original_hash = driver ? manifest.driver_manifest_hash : manifest.program_manifest_hash;
    const auto& other_hash = driver ? manifest.program_manifest_hash : manifest.driver_manifest_hash;
    if (sha256(original.data(), original.size()) != original_hash) return false;
    std::string other;
    return read_manifest(dir + (driver ? "/programs.manifest" : "/driver.manifest"), other) &&
           sha256(other.data(), other.size()) == other_hash;
}

struct Entry {
    uint64_t offset, size;
    Digest digest;
};

class Table {
    std::vector<Entry> entries_;

public:
    const std::vector<Entry>& entries() const { return entries_; }

    bool load(const std::string& path, uint64_t stamp, uint64_t source_bytes, std::string_view source_hash,
              std::string_view table_hash, size_t count) {
        struct Header {
            char magic[8];
            uint64_t stamp, source_bytes, count;
            Digest source_hash;
        } header{};
        static_assert(std::endian::native == std::endian::little);
        static_assert(sizeof(Header) == 64 && sizeof(Entry) == 48);
        if (!count || count > 1000000) return false;
        std::error_code ec;
        const auto size = std::filesystem::file_size(path, ec);
        if (ec || size != sizeof header + count * sizeof(Entry)) return false;
        std::unique_ptr<FILE, int(*)(FILE*)> file(std::fopen(path.c_str(), "rb"), std::fclose);
        if (!file || std::fread(&header, sizeof header, 1, file.get()) != 1 ||
            std::memcmp(header.magic, "OBRHASH1", 8) || header.stamp != stamp || header.source_bytes != source_bytes ||
            header.count != count || hex(header.source_hash) != source_hash) return false;
        std::vector<Entry> next(count);
        if (std::fread(next.data(), sizeof(Entry), count, file.get()) != count ||
            std::fgetc(file.get()) != EOF || std::ferror(file.get())) return false;
        asset_hash::Sha256 hash;
        hash.update(&header, sizeof header);
        hash.update(next.data(), next.size() * sizeof(Entry));
        if (hash.finish() != table_hash) return false;

        uint64_t end = 0;
        for (const auto& entry : next) {
            if (entry.offset < end || entry.offset > source_bytes || !entry.size || entry.size > source_bytes - entry.offset)
                return false;
            end = entry.offset + entry.size;
        }
        entries_ = std::move(next);
        return true;
    }

    const Digest* find(uint64_t offset, uint64_t size) const {
        const auto it = std::lower_bound(entries_.begin(), entries_.end(), offset,
            [](const Entry& entry, uint64_t at) { return entry.offset < at; });
        return it != entries_.end() && it->offset == offset && it->size == size ? &it->digest : nullptr;
    }

    bool verify(uint64_t offset, const void* bytes, size_t size) const {
        const auto* digest = find(offset, size);
        return digest && sha256(bytes, size) == hex(*digest);
    }
};
} // namespace mkwvk::prepared_hashes
