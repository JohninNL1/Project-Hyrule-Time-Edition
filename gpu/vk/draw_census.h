/* RX_VK_DRAW_CENSUS=1 (off unless set): where the recording threads' time goes, by program and kind of draw. The frame line gives
   one sum for all draws; on the base PS5 820 draws left out saved nothing of it, so what matters is which draws cost it.
   A draw's time is its own: what is drawn inside it (a mesh batch that it ends) counts for itself. Reported with the frame
   statistics, the dearest programs first. Two clock reads and one lock a draw while on; one test of a flag while off. */
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <mutex>

namespace mkwvk::draw_census {

/// A mesh draw on the compute fallback passes draw() twice when it goes with others: once to wait, once to be drawn
enum Kind : uint32_t { kPlain, kMesh, kWaits, kBatched, kAlone, kBatch, kDispatch, kShort, kKinds };
inline constexpr const char* kKindName[kKinds] = {"plain", "mesh", "mesh put in a batch", "mesh in a batch", "mesh alone",
                                                  "batches' compute", "dispatch", "the short way"};
/// How a draw follows the one before it: another program or pass; the same with another state; the state too; its textures too
enum Like : uint32_t { kOther, kState, kTextures, kSame, kLikes };
/// What its program needs bound: buffers it reads and textures one by one; pointers followed into the game's memory; those through the
/// page table; what no short way can bind (images, written buffers, tables of textures, or its set is not pushed)
enum Class : uint32_t { kFree, kPointers, kPageTable, kNever, kClasses };
inline constexpr const char* kLikeName[kLikes] = {"another program or pass", "another state", "other textures", "all the same"};
inline constexpr const char* kClassName[kClasses] = {"with buffers and textures alone", "that follow pointers", "that use the page table", "with images, writes or tables"};
inline constexpr size_t kRows = 2048, kFull = kRows / 4 * 3, kShown = 24;

struct Row {
    uint64_t key;
    uint32_t kind, width, height;
    bool colour;
    int64_t n, ns, most;
    void add(int64_t t) { n++, ns += t, most = std::max(most, t); }
};
struct Table {
    std::mutex mu;
    Row rows[kRows]{};
    Row other{}, kinds[kKinds]{}, runs[kClasses][kLikes]{};
    size_t used = 0;
};
inline Table table;

inline void add(uint64_t key, uint32_t kind, uint32_t width, uint32_t height, bool colour, int64_t ns) {
    std::lock_guard lock(table.mu);
    table.kinds[kind].add(ns);
    uint64_t h = (key ^ (uint64_t)width << 40 ^ (uint64_t)height << 20 ^ kind << 1 ^ (uint64_t)colour) * 0x9E3779B97F4A7C15ull;
    for (size_t i = h >> 53;; i = (i + 1) % kRows) {   // (kRows is 2^11; it ends: a quarter of the rows stays free)
        Row& r = table.rows[i];
        if (!r.n) {
            if (table.used == kFull) return table.other.add(ns);
            table.used++;
            r = {key, kind, width, height, colour, 0, 0, 0};
        } else if (r.key != key || r.kind != kind || r.width != width || r.height != height || r.colour != colour) {
            continue;
        }
        return r.add(ns);
    }
}

struct Scope {
    Scope(bool on, Kind kind, int64_t (*clock)()) : clock_(on ? clock : nullptr), kind_(kind) {
        if (clock_) outer_ = open, open = this, t0_ = clock_();
    }
    ~Scope() {
        if (!clock_) return;
        const int64_t all = clock_() - t0_;
        open = outer_;
        if (outer_) outer_->inside_ += all;
        add(key_, kind_, width_, height_, colour_, all - inside_);
        if (class_ == kClasses) return;
        std::lock_guard lock(table.mu);
        table.runs[class_][like_].add(all - inside_);
    }
    Scope(const Scope&) = delete;
    Scope& operator=(const Scope&) = delete;
    void program(uint64_t key, uint32_t width, uint32_t height, bool colour) { key_ = key, width_ = width, height_ = height, colour_ = colour; }
    void kind(Kind k) { kind_ = k; }
    void run(Class c, Like l) { class_ = c, like_ = l; }

private:
    static inline thread_local Scope* open = nullptr;
    int64_t (*clock_)();
    Scope* outer_ = nullptr;
    int64_t t0_ = 0, inside_ = 0;
    uint64_t key_ = 0;
    uint32_t kind_, width_ = 0, height_ = 0;
    bool colour_ = false;
    Class class_ = kClasses;
    Like like_ = kOther;
};

/// What was counted since the last report, over `frames` frames; nothing while off
inline void report(double frames, void (*say)(const char*)) {
    std::lock_guard lock(table.mu);
    char line[512];
    int64_t all = 0;
    for (const Row& k : table.kinds) all += k.ns;
    if (!std::any_of(table.kinds, table.kinds + kKinds, [](const Row& k) { return k.n != 0; })) return;
    int at = snprintf(line, sizeof line, "vk: draw census: %.2f ms a frame:", all / frames / 1e6);
    for (uint32_t k = 0; k < kKinds; k++)
        if (const Row& r = table.kinds[k]; r.n && at < (int)sizeof line)
            at += snprintf(line + at, sizeof line - (size_t)at, " %s %.1f draws %.2f ms;", kKindName[k], r.n / frames, r.ns / frames / 1e6);
    say(line);
    for (uint32_t c = 0; c < kClasses; c++) {
        Row* const r = table.runs[c];
        if (!(r[0].n | r[1].n | r[2].n | r[3].n)) continue;
        at = snprintf(line, sizeof line, "vk: draw census: draws in a row, of programs %s:", kClassName[c]);
        for (uint32_t l = 0; l < kLikes; l++)
            at += snprintf(line + at, sizeof line - (size_t)at, "%s %s %.1f (%.2f ms)", l ? "," : "", kLikeName[l], r[l].n / frames, r[l].ns / frames / 1e6);
        say(line);
        std::fill(r, r + kLikes, Row{});
    }
    const Row* top[kRows + 1];
    size_t n = 0;
    for (const Row& r : table.rows)
        if (r.n) top[n++] = &r;
    if (table.other.n) top[n++] = &table.other;
    const size_t shown = std::min(n, kShown);
    std::partial_sort(top, top + shown, top + n, [](const Row* a, const Row* b) { return a->ns > b->ns; });
    for (size_t i = 0; i < shown; i++) {
        const Row& r = *top[i];
        char what[96];
        if (&r == &table.other) snprintf(what, sizeof what, "other programs");
        else snprintf(what, sizeof what, "%016llx %s %ux%u%s", (unsigned long long)r.key, kKindName[r.kind], r.width, r.height,
                      r.colour || r.kind == kBatch || r.kind == kDispatch ? "" : ", no colour");
        snprintf(line, sizeof line, "vk: draw census: %2zu. %s: %.1f a frame, %.2f ms (%.1f us each, the slowest %.0f us)", i + 1, what,
                 r.n / frames, r.ns / frames / 1e6, r.ns / 1e3 / (double)r.n, r.most / 1e3);
        say(line);
    }
    for (Row& r : table.rows) r = {};
    for (Row& r : table.kinds) r = {};
    table.other = {}, table.used = 0;
}

}  // namespace mkwvk::draw_census
