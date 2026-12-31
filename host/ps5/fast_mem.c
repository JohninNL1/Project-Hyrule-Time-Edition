/* PS5: memcmp and bcmp of the executable's own, 32 bytes at a time (AVX2), for every caller linked into it: the renderer
   (per-draw state and constant compares, the texture change checks), RADV, the host, and the game's calls host/nn_libc.c
   passes on (after Longshot Oberon's FM1). The console's memcmp, imported from libSceLibcInternal, compares a byte at a time.
   The names are bound by hidden aliases: a title that defined libc's names as global symbols would export them, and the title
   converter refuses exports. Same results as memcmp's (the difference of the first unequal bytes, as unsigned chars), and no
   byte read past either end. HOS_FAST_MEMCMP=0 (hyrule_env.txt): a byte at a time, as the console's.
   tests/fast_mem_test.c. */
#include <immintrin.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static int fast_memcmp_on = 1;   /* (until the env file is read: the fast one) */

/* (host/hos_main.c, once hyrule_env.txt is read) */
int hos_fast_mem_env(void) {
    const char *e = getenv("HOS_FAST_MEMCMP");
    const int on = !(e && e[0] == '0' && !e[1]);
    __atomic_store_n(&fast_memcmp_on, on, __ATOMIC_RELAXED);
    return on;
}

/* (no_builtin: the compiler must not make a loop here a call to memcmp or bcmp, which would be this function again) */
__attribute__((no_builtin("memcmp", "bcmp"), noinline)) static int bytes_compare(const unsigned char *a, const unsigned char *b,
                                                                                 size_t n) {
    for (size_t i = 0; i < n; i++)
        if (a[i] != b[i]) return (int)a[i] - (int)b[i];
    return 0;
}

__attribute__((no_builtin("memcmp", "bcmp"), target("avx2"), visibility("hidden"))) int hyrule_memcmp(const void *pa, const void *pb,
                                                                                                        size_t n) {
    const unsigned char *a = (const unsigned char *)pa, *b = (const unsigned char *)pb;
    if (__builtin_expect(!__atomic_load_n(&fast_memcmp_on, __ATOMIC_RELAXED), 0)) return bytes_compare(a, b, n);
    size_t i = 0;
    for (; i + 64 <= n; i += 64) {   /* (two 32-byte compares a step, one test) */
        const __m256i x0 = _mm256_loadu_si256((const __m256i *)(a + i)), y0 = _mm256_loadu_si256((const __m256i *)(b + i));
        const __m256i x1 = _mm256_loadu_si256((const __m256i *)(a + i + 32)), y1 = _mm256_loadu_si256((const __m256i *)(b + i + 32));
        const __m256i same = _mm256_and_si256(_mm256_cmpeq_epi8(x0, y0), _mm256_cmpeq_epi8(x1, y1));
        if ((unsigned)_mm256_movemask_epi8(same) != 0xffffffffu) break;   /* (which of the two: below) */
    }
    for (; i + 32 <= n; i += 32) {
        const __m256i x = _mm256_loadu_si256((const __m256i *)(a + i)), y = _mm256_loadu_si256((const __m256i *)(b + i));
        const unsigned m = (unsigned)_mm256_movemask_epi8(_mm256_cmpeq_epi8(x, y));
        if (m != 0xffffffffu) {
            const unsigned k = (unsigned)__builtin_ctz(~m);
            return (int)a[i + k] - (int)b[i + k];
        }
    }
    for (; i + 8 <= n; i += 8) {
        uint64_t x, y;
        __builtin_memcpy(&x, a + i, 8);
        __builtin_memcpy(&y, b + i, 8);
        if (x != y) {
            const unsigned k = (unsigned)__builtin_ctzll(x ^ y) >> 3;   /* (little-endian: the lowest address is the lowest byte) */
            return (int)a[i + k] - (int)b[i + k];
        }
    }
    for (; i < n; i++)
        if (a[i] != b[i]) return (int)a[i] - (int)b[i];
    return 0;
}

#ifdef __PROSPERO__
__asm__(".globl memcmp\n.hidden memcmp\n.set memcmp, hyrule_memcmp\n"
        ".globl bcmp\n.hidden bcmp\n.set bcmp, hyrule_memcmp\n");
#endif
