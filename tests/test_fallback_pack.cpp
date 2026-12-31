// gpu/vk/fallback_pack.h with a model of shaders/meshfb_pack.comp's sums: no two draws of a batch are given the same words, none past the buffer
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>

#include "../gpu/vk/fallback_pack.h"

using namespace mkwvk::fallback_pack;

static int failures = 0;
#define CHECK(x) do { if (!(x)) { if (failures++ < 10) std::printf("line %d: %s\n", __LINE__, #x); } } while (0)

struct Slot { uint32_t record = 0, groups = 0, end = 0, used = 0; bool ours = false, cut = false; };

// the shader's deal(): the draws whose place it gives
static void deal(const Table& t, const std::vector<uint32_t>& counts, Slot* s) {
    const uint32_t area = t.end - t.first;
    uint32_t most[kMost]{};
    float likely[kMost]{};
    for (uint32_t i = 0; i < t.n; i++) {
        const Row& r = t.row[i];
        const uint32_t count = r.kind & kIndirect ? std::min(counts[i], r.groups) : r.groups;
        s[i] = Slot{};
        s[i].ours = (r.kind & (kIndirect | kTasks)) == kIndirect;
        s[i].groups = count;
        if (!s[i].ours) {
            s[i].record = r.record, s[i].end = t.end;
            continue;
        }
        most[i] = !count ? 0 : count > area / r.most ? area : std::min(count * r.most + r.words - 1, area);
        likely[i] = std::min((float)count * (float)std::max(r.per, 1u), (float)area * 0.5f);
    }
    uint32_t sum = 0, full = 0, left = area;
    for (uint32_t k = 0; k < t.n; k++) sum += most[k];
    float scale = 0;
    if (sum > area)
        for (int turn = 0; turn < 4; turn++) {
            float all = 0;
            for (uint32_t k = 0; k < t.n; k++)
                if (!(full >> k & 1)) all += likely[k];
            if (all <= 0) break;
            scale = (float)left * 0.999f / all;
            uint32_t now = full;
            for (uint32_t k = 0; k < t.n; k++)
                if (!(full >> k & 1) && (float)most[k] <= likely[k] * scale) now |= 1u << k, left -= most[k];
            if (now == full) break;
            full = now;
        }
    uint32_t before = 0;
    for (uint32_t k = 0; k < t.n; k++) {
        const uint32_t gets = sum <= area || full >> k & 1 ? most[k] : std::min(most[k], (uint32_t)(likely[k] * scale));
        if (s[k].ours) {
            const uint32_t at = t.first + std::min(before, area);
            s[k].record = record_from(k, t.row[k].words, at), s[k].end = at + std::min(gets, t.end - at);
        }
        before += gets;
    }
}
// the shader's check(): true when the mesh stages run again
static bool again(const Table& t, Slot* s) {
    bool more = false;
    for (uint32_t i = 0; i < t.n; i++) {
        if (!s[i].ours) continue;
        const uint64_t from = record_at(i, t.row[i].words, s[i].record);
        more |= s[i].used > (s[i].end > from ? (s[i].end - from) / t.row[i].words : 0);
    }
    if (!more) return false;
    const uint32_t area = t.end - t.first;
    uint32_t need[kMost]{}, sum = 0, many = 0, cut = 0, share = 0;
    for (uint32_t k = 0; k < t.n; k++) {
        const uint32_t w = s[k].ours ? t.row[k].words : 0;
        need[k] = !w ? 0 : s[k].used > area / w ? area + 1 : s[k].used * w + w;
        sum += need[k];
        if (w) cut |= 1u << k, many++;
    }
    if (sum <= area) cut = 0;
    uint32_t left = area;
    while (cut) {
        share = left / many;
        uint32_t now = cut;
        for (uint32_t k = 0; k < t.n; k++)
            if ((cut >> k & 1) && need[k] <= share) now &= ~(1u << k), left -= need[k], many--;
        if (now == cut) break;
        cut = now;
    }
    uint32_t at = t.first;
    for (uint32_t k = 0; k < 2 * t.n; k++) {
        const uint32_t j = k < t.n ? k : k - t.n, w = s[j].ours ? t.row[j].words : 0;
        if (!w || ((cut >> j & 1) != 0) != (k >= t.n)) continue;
        const uint32_t record = record_from(j, w, at), from = (uint32_t)record_at(j, w, record);
        uint32_t groups = s[j].groups, to = from + s[j].used * w;
        if (k >= t.n) {
            to = t.end, s[j].cut = true;
            if (cut >> j != 1) groups = std::min(groups, (share > w ? share - w : 0) / t.row[j].most), to = from + groups * t.row[j].most;
        }
        s[j].record = record, s[j].groups = groups, s[j].end = to;
        at = to;
    }
    return true;
}

int main() {
    std::mt19937 rng(7);
    const auto up_to = [&](uint32_t n) { return (uint32_t)(rng() % n); };
    int seconds = 0, cuts = 0, refused = 0;
    for (int turn = 0; turn < 40000; turn++) {
        const uint32_t area = turn % 3 ? (16u << 20) + 8 : 60000 + up_to(200000), n = 1 + up_to(kMost);
        Learned l;
        Draw d[kMost];
        std::vector<uint32_t> counts(n), output(n);
        uint64_t direct = 0;
        for (uint32_t i = 0; i < n; i++) {
            d[i].indirect = up_to(3) != 0, d[i].task = !d[i].indirect && up_to(2);
            d[i].words = 5 + up_to(60), d[i].most = d[i].words * 3 * (1 + up_to(126)), d[i].program = 1 + up_to(6);
            counts[i] = up_to(5) ? up_to(400) : 0;
            d[i].groups = d[i].indirect ? 65535 : 1 + up_to(8);
            if (!d[i].indirect) d[i].bound = (uint64_t)d[i].groups * d[i].most, d[i].payload = d[i].task ? up_to(3000) : 0;
            direct += d[i].dealt() ? 0 : d[i].bound + d[i].payload + d[i].words;
            const uint32_t each = d[i].most / d[i].words;
            output[i] = (d[i].indirect ? counts[i] : d[i].groups) * (up_to(4) ? up_to(each / 3 + 1) : each);
            if (up_to(2) && d[i].dealt()) l.told(d[i].program, d[i].words, output[i] / 2, counts[i]);
        }
        Table t;
        if (!plan(d, n, area, 5, l, t)) {
            CHECK(direct + kFirst > area);
            refused++;
            continue;
        }
        CHECK(t.n == n && t.seq == 5 && t.end == area && t.first >= kFirst && t.first <= area);
        Slot s[kMost];
        deal(t, counts, s);
        const auto apart = [&](const std::vector<uint32_t>& used) {   // (the words each draw's records take)
            std::vector<std::pair<uint64_t, uint64_t>> at;
            for (uint32_t i = 0; i < n; i++) {
                const uint64_t from = record_at(i, t.row[i].words, s[i].record), to = from + (uint64_t)used[i] * t.row[i].words;
                CHECK(from >= kFirst);
                if (used[i]) at.push_back({from, to});
                CHECK(!used[i] || to <= area + slot(i) || s[i].cut);
            }
            std::sort(at.begin(), at.end());
            for (size_t i = 1; i < at.size(); i++) CHECK(at[i - 1].second <= at[i].first);
        };
        bool fits = true;
        for (uint32_t i = 0; i < n; i++) {
            s[i].used = output[i];
            if (s[i].ours && n > 1)
                fits &= record_at(i, t.row[i].words, s[i].record) + (uint64_t)output[i] * t.row[i].words <= s[i].end || !output[i];
        }
        const bool more = n > 1 && again(t, s);
        CHECK(n == 1 || more == !fits);
        if (!more) {
            if (n > 1) apart(output);
            continue;
        }
        seconds++;
        std::vector<uint32_t> now = output;
        uint32_t last = kMost;
        for (uint32_t i = 0; i < n; i++)
            if (s[i].cut) last = i, cuts++;
        for (uint32_t i = 0; i < n; i++)
            if (s[i].cut) {
                const uint64_t from = record_at(i, t.row[i].words, s[i].record);
                const uint32_t holds = s[i].end > from ? (uint32_t)((s[i].end - from) / t.row[i].words) : 0;
                if (i != last) CHECK((uint64_t)s[i].groups * t.row[i].most <= (uint64_t)holds * t.row[i].words);   // (sure to fit)
                now[i] = std::min(output[i], holds);
            }
        apart(now);
    }
    CHECK(seconds > 100 && cuts > 20 && refused > 20);

    Learned l;
    CHECK(l.per(9, 700) == 700 && l.all(9) == Learned::kUnseen);
    l.told(9, 10, 100, 4);   // (1000 words of 4 workgroups)
    CHECK(l.per(9, 700) == 375 && l.per(9, 300) == 300 && l.all(9) == 1500);
    l.told(9, 10, 0, 0);     // (nothing ran: nothing learned)
    CHECK(l.all(9) == 1500);
    for (int i = 0; i < 600; i++) l.told(9, 10, 10, 4);
    CHECK(l.all(9) < 1500 && l.all(9) >= 150);   // (an older peak fades)
    std::printf(failures ? "%d fallback pack checks failed\n" : "fallback pack checks passed (%d batches dealt again, %d draws cut)\n", failures ? failures : seconds, cuts);
    return failures != 0;
}
