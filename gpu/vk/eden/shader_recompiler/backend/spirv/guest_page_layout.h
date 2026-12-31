// The live renderer and offline compiler use these exact 4 KiB page indices.
#pragma once
#include <cstdint>

namespace mkwvk {
struct PageWindow {
    uint64_t base, bytes, first;   // (first: the window's first entry in the table, after the windows before it)
};
inline constexpr PageWindow kPS5PageWindows[] = {
    {0x400000000ull, 8ull << 30, 0}, {0xf00000000ull, 4ull << 30, 8ull << 18},
    {1ull << 40, 4ull << 30, 12ull << 18}};
inline constexpr PageWindow kDesktopPageWindows[] = {
    {0x1000000000ull, 8ull << 30, 0}, {0x7f00000000ull, 4ull << 30, 8ull << 18},
    {1ull << 40, 4ull << 30, 12ull << 18}};
#ifdef __PROSPERO__
inline constexpr auto& kPageWindows = kPS5PageWindows;
#else
inline constexpr auto& kPageWindows = kDesktopPageWindows;
#endif
inline constexpr uint64_t kPageTableEntries = kPageWindows[2].first + (kPageWindows[2].bytes >> 12);

} // namespace mkwvk
