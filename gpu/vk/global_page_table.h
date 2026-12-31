#pragma once
#include "page_table_census.h"
#include <array>
#include <bit>


namespace mkwvk {

// The CPU owns the image the next shader will see. A flush copies changed words into the
// command buffer. Later writes cannot modify that command's data, including while it is in flight.
class GlobalPageTable {
    static constexpr uint64_t virtual_base = kPageWindows[2].base;
    static constexpr size_t virtual_blocks = kPageWindows[2].bytes >> 16;
    static constexpr size_t words = kPageTableEntries / 64;
    std::array<uint64_t, kPageTableEntries> image{};
    std::array<uint64_t, words> dirty{};
    std::array<uint64_t, words / 64> groups{};
    std::array<uint64_t, virtual_blocks / 64> known{};
    std::array<uint16_t, virtual_blocks> aliases{};
    size_t alias_count = 0;
    struct Checked {
        uint64_t gpu, bytes, guest, device, revision;
    };
    std::array<Checked, 1024> checked{};
    uint64_t revision = 1;
    uint32_t vmap_generation = 0;
    bool snapshot_valid = false;
    bool changed_physical = false;
    bool pending = false;

    bool write(size_t i, uint64_t address) {
        if (image[i] == address) return false;
        image[i] = address;
        dirty[i / 64] |= uint64_t{1} << (i % 64);
        groups[i / 4096] |= uint64_t{1} << (i / 64 % 64);
        pending = true;
        return true;
    }

    template<class Resolve> void update_alias(size_t block, Resolve resolve) {
        const auto guest = resolve(virtual_base + (uint64_t(block) << 16));
        const int64_t physical = page_table_index(guest);
        const bool valid = physical >= 0 && guest < virtual_base && !(guest & 0xfff)
                           && page_table_index(guest + 0xffff) == physical + 15;
        for (size_t j = 0; j < 16; ++j)
            write(kPageWindows[2].first + block*16 + j, valid ? image[physical + j] : 0);
    }

public:
    uint64_t generation() const { return revision; }
    bool has_updates() const { return pending; }

    void set(uint64_t lo, uint64_t hi, uint64_t address) {
        if (hi <= lo) return;
        bool changed = false;
        for (const auto& w : kPageWindows) {
            if (w.base >= virtual_base) break;
            const uint64_t begin = std::max(lo, w.base) & ~uint64_t{4095};
            const uint64_t end = std::min(hi, w.base + w.bytes);
            for (auto page = begin; page < end; page += 4096) {
                const size_t slot = w.first + ((page - w.base) >> 12);
                uint64_t value = address ? address + (page - lo) : 0;
                // Only a whole page can introduce a different backing. A contradictory partial
                // mapping cannot represent the other bytes. Bound accesses then use their descriptor.
                if ((page < lo || end - page < 4096) && image[slot] != value) value = 0;
                changed |= write(slot, value);
            }
        }
        if (changed) ++revision, changed_physical = true;
    }

    bool needs_alias_snapshot(uint32_t generation) const {
        return !snapshot_valid || generation != vmap_generation;
    }
    void note_alias(uint64_t gpu) {
        const size_t k = (gpu - virtual_base) >> 16;
        if (k >= virtual_blocks || (known[k/64] & (uint64_t{1} << (k%64)))) return;
        known[k/64] |= uint64_t{1} << (k%64);
        aliases[alias_count++] = static_cast<uint16_t>(k);
    }

    // resolve returns the physical guest base of a contiguous 64 KiB NVN mapping, or zero.
    template<class Resolve> void refresh(uint32_t generation, Resolve resolve) {
        if (!changed_physical && !needs_alias_snapshot(generation)) return;
        for (size_t i = 0; i < alias_count; ++i) update_alias(aliases[i], resolve);
        if (generation != vmap_generation) ++revision;
        snapshot_valid = true;
        vmap_generation = generation;
        changed_physical = false;
    }

    template<class Resolve>
    bool cover(uint64_t gpu, uint64_t bytes, uint64_t guest, uint64_t device, Resolve resolve) {
        if (!bytes || !device || !guest || guest >= virtual_base || (guest & 4095) != (gpu & 4095)
            || bytes-1 > UINT64_MAX-gpu || bytes-1 > UINT64_MAX-guest || bytes-1 > UINT64_MAX-device
            || device <= (gpu & 4095)) return false;
        const uint64_t last = gpu + bytes - 1;
        const uint64_t pages = (last >> 12) - (gpu >> 12) + 1;
        const auto first = page_table_index(gpu), backing = page_table_index(guest);
        if (first < 0 || backing < 0 || page_table_index(last) != first + (int64_t)pages-1
            || page_table_index(guest + bytes-1) != backing + (int64_t)pages-1) return false;
        auto& memo = checked[((gpu >> 12) ^ (bytes >> 4) ^ (device >> 8)) % checked.size()];
        if (memo.revision == revision && memo.gpu == gpu && memo.bytes == bytes &&
            memo.device == device && memo.guest == guest) return true;
        if (gpu >= virtual_base) {
            for (uint64_t va = gpu & ~uint64_t{65535}; va <= last; va += 65536) {
                const auto physical = resolve(va);
                if (!physical || physical + (gpu & 65535) != guest + (va - (gpu & ~uint64_t{65535}))) return false;

            }
        } else if (gpu != guest) return false;
        const uint64_t page0 = device - (gpu & 4095);
        for (uint64_t j = 0; j < pages; ++j)
            if (image[first+j] != page0 + (j<<12)) return false;
        memo = {gpu, bytes, guest, device, revision};
        return true;
    }

    template<class Emit> void flush(Emit emit) {
        size_t start = 0, count = 0;
        for (size_t g = 0; g < groups.size() && pending; ++g) {
            for (uint64_t blocks = groups[g]; blocks; blocks &= blocks-1) {
                const auto w = g*64 + std::countr_zero(blocks);
                uint64_t bits = dirty[w];
                while (bits) {
                    const unsigned skip = std::countr_zero(bits);
                    const unsigned n = std::countr_one(bits >> skip);
                    const size_t at = w*64 + skip;
                    if (count && (at != start + count || count + n > 8192)) {
                        emit(start, image.data()+start, count);
                        count = 0;
                    }
                    if (!count) start = at;
                    count += n;
                    bits &= (n == 64 ? 0 : ~(((uint64_t{1} << n)-1) << skip));
                }
                dirty[w] = 0;
            }
            groups[g] = 0;
        }
        if (count) emit(start, image.data()+start, count);
        pending = false;
    }
};
}
