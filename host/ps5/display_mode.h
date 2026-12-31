/* Connected-display selection; Vulkan's enumeration order is not a preference list. */
#pragma once
#include <vulkan/vulkan.h>

static inline int
ps5_display_mode(const VkDisplayModePropertiesKHR *modes, uint32_t count, int width, int height)
{
    int best = -1;
    int explicit_available = 0;
    for (uint32_t i = 0; i < count; ++i) {
        const VkDisplayModeParametersKHR *p = &modes[i].parameters;
        if (width > 0 && height > 0 && p->visibleRegion.width == (uint32_t)width &&
            p->visibleRegion.height == (uint32_t)height && p->refreshRate)
            explicit_available = 1;
    }
    for (uint32_t i = 0; i < count; ++i) {
        const VkDisplayModeParametersKHR *p = &modes[i].parameters;
        const uint32_t w = p->visibleRegion.width, h = p->visibleRegion.height;
        if (!w || !h || !p->refreshRate) continue;
        if (explicit_available) {
            if (w != (uint32_t)width || h != (uint32_t)height) continue;
        } else if (w > 3840 || h > 2160 || (uint64_t)w * 9 != (uint64_t)h * 16) {
            continue;
        }
        if (best < 0) { best = (int)i; continue; }
        const VkDisplayModeParametersKHR *b = &modes[best].parameters;
        const int enough = p->refreshRate >= 59000, old_enough = b->refreshRate >= 59000;
        const uint64_t area = (uint64_t)w * h;
        const uint64_t old_area = (uint64_t)b->visibleRegion.width * b->visibleRegion.height;
        const uint32_t distance = p->refreshRate > 60000 ? p->refreshRate - 60000 : 60000 - p->refreshRate;
        const uint32_t old_distance = b->refreshRate > 60000 ? b->refreshRate - 60000 : 60000 - b->refreshRate;
        if (enough > old_enough || (enough == old_enough &&
            (area > old_area || (area == old_area && distance < old_distance)))) best = (int)i;
    }
    return best;
}
