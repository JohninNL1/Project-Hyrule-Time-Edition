// gpu/vk/guest_pool_table.h against a look at every pool
#include "guest_pool_table.h"
#include "import_dead.h"
#include <cstdio>
#include <cstdlib>
#include <random>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)
int main() {
    std::mt19937 rng(11);
    for (int run = 0; run < 3000; run++) {
        std::vector<GuestPool> t;
        const int n = rng() % 24;
        const unsigned space = 40 + rng() % 200;
        for (int i = 0; i < n; i++) {
            GuestPool p;
            p.glo = 4 * (rng() % space) + rng() % 4, p.ghi = p.glo + 1 + rng() % (rng() % 3 ? 20 : 300);
            p.lo = p.glo & ~3ull, p.hi = (p.ghi + 3) & ~3ull;
            t.push_back(p);
            if (rng() % 6 == 0) t.push_back(p);
        }
        GuestPool::link(t);
        for (size_t i = 1; i < t.size(); i++) CHECK(t[i - 1].lo < t[i].lo || (t[i - 1].lo == t[i].lo && t[i - 1].hi <= t[i].hi));
        for (int k = 0; k < 200; k++) {
            const uint64_t a = rng() % (4 * space + 320), size = rng() % 40;
            const GuestPool *held = nullptr, *made = nullptr;
            bool over = false;
            for (const GuestPool& p : t) {
                if (size && p.lo <= a && a + size <= p.hi) held = &p;
                if (p.glo <= a && a < p.ghi) made = &p;
                over |= size && p.lo < a + size && p.hi > a;
            }
            CHECK(GuestPool::holding(t, a, size) == held);
            CHECK(GuestPool::made_over(t, a) == made);
            CHECK(GuestPool::overlapping(t, a, a + size) == over);
        }
    }
    using import_dead::due;   // (an import no pool covers: when it goes back)
    CHECK(due(1000, 1002, 1600, 1002, 900, 1500, false) && !due(1000, 1002, 1599, 1002, 900, 1500, false));
    CHECK(!due(0, 0, 9000, 9000, 1, 9000, false));            // (inside a pool at the last look)
    CHECK(!due(1000, 1002, 9000, 1001, 900, 9000, false));    // (work queued before it was dropped is not replayed yet)
    CHECK(!due(1000, 1002, 9000, 9000, 8999, 8998, true));    // (the GPU still reads it)
    CHECK(!due(1000, 1002, 9000, 9000, 8950, 8998, true) && due(1000, 1002, 9000, 9000, 8900, 8998, true));
    std::vector<GuestPool> t(2);   // (the case it is for: a short pool inside a long one)
    t[0].lo = t[0].glo = 0x1000, t[0].hi = t[0].ghi = 0x9000;
    t[1].lo = t[1].glo = 0x2000, t[1].hi = t[1].ghi = 0x3000;
    GuestPool::link(t);
    CHECK(GuestPool::holding(t, 0x5000, 0x100) == &t[0] && GuestPool::holding(t, 0x2800, 0x100) == &t[1]);
    CHECK(GuestPool::holding(t, 0x2800, 0x1000) == &t[0] && !GuestPool::holding(t, 0x8000, UINT64_MAX) && !GuestPool::holding(t, 0xffff, 1));
    std::puts("PASS: overlapping pools");
}
