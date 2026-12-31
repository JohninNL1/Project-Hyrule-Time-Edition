/* Zero-before-map ordering adapted from Longshot Plus 2d8a4fcf.
 * SPDX-License-Identifier: GPL-3.0-or-later
 *
 * A guest mapping is visible to all game threads before MapDirectMemory returns. Clearing it afterwards can erase
 * another thread's stores. Clear a private CPU mapping first, then expose the pages. A failed private map or unmap
 * must not fall back to clearing guest memory. Keep one failed cleanup for retry under the caller's window lock.
 */
#pragma once
#include <stdint.h>
#include <string.h>

typedef int (*ps5_zf_map)(void **at, uint64_t size, int64_t phys, int fixed);
typedef int (*ps5_zf_unmap)(void *at, uint64_t size);
typedef struct { void *pending; uint64_t bytes; } ps5_zero_first_state;

/* 1: the requested guest mapping is ready, with no writes to it after publication. 0: failed; *err is the kernel
 * error or -1 for an unexpected mapping address. The caller retains physical ownership on failure. A private alias
 * can remain in state when unmap fails; clean it before any later mapping attempt. It is never touched again.
 */
static inline int ps5_map_zeroed(void *want, uint64_t size, int64_t phys, ps5_zero_first_state *state,
                                 ps5_zf_map map, ps5_zf_unmap unmap, int *err) {
    *err = 0;
    if (state->pending) {
        const int r = unmap(state->pending, state->bytes);
        if (r) { *err = r; return 0; }
        state->pending = NULL;
    }
    void *own = NULL;
    const int made = map(&own, size, phys, 0);
    if (made || !own) { *err = made ? made : -1; return 0; }
    memset(own, 0, size);
    const int removed = unmap(own, size);
    if (removed) {
        state->pending = own;
        state->bytes = size;
        *err = removed;
        return 0;
    }
    void *at = want;
    const int r = map(&at, size, phys, 1);
    if (r || at != want) {
        if (!r && at && unmap(at, size)) { state->pending = at; state->bytes = size; }
        *err = r ? r : -1;
        return 0;
    }
    return 1;
}
