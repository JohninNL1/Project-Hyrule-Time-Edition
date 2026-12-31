// A sorted map kept in chunks of neighbouring entries, for the address ranges the texture path looks up thousands of times a frame
// (gpu_write_history.h, vk_texture.cpp's gpu_owned; the idea is Longshot #3001's, which wrote each of its trees out by hand). A
// std::map of a few ten thousand ranges is a node of its own an entry: some sixteen waits on memory a look. Here the chunks' first keys
// lie in one array, and a chunk's entries side by side: two or three.
//
// The part of std::map's interface its users need, with one difference: an insert or an erase ends every iterator but the one it returns.
// The keys and values are plain data. tests/test_chunk_map.py runs it beside std::map.
#pragma once

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <iterator>
#include <memory>
#include <type_traits>
#include <utility>
#include <vector>

namespace mkwvk {

template <class K, class V, uint32_t Cap = 128>
class ChunkMap {
    static_assert(Cap >= 4);
public:
    struct Entry {
        K first;
        V second;
    };
private:
    struct Chunk {
        uint32_t n = 0;
        Entry at[Cap];
    };
    std::vector<std::unique_ptr<Chunk>> chunks;   // (none empty)
    std::vector<K> firsts;                        // (each chunk's first key)
    size_t count = 0;

    template <bool Const>
    class Iter {
        friend class ChunkMap;
        template <bool> friend class Iter;
        using Map = std::conditional_t<Const, const ChunkMap, ChunkMap>;
        Map* m = nullptr;
        size_t c = 0;
        uint32_t i = 0;   // (the end: c the number of chunks, i 0)
        Iter(Map* map, size_t chunk, uint32_t index) : m(map), c(chunk), i(index) {}
    public:
        using iterator_category = std::bidirectional_iterator_tag;
        using value_type = Entry;
        using difference_type = std::ptrdiff_t;
        using pointer = std::conditional_t<Const, const Entry*, Entry*>;
        using reference = std::conditional_t<Const, const Entry&, Entry&>;
        Iter() = default;
        operator Iter<true>() const requires (!Const) { return Iter<true>(m, c, i); }
        reference operator*() const { return m->chunks[c]->at[i]; }
        pointer operator->() const { return &m->chunks[c]->at[i]; }
        Iter& operator++() {
            if (++i == m->chunks[c]->n) c++, i = 0;
            return *this;
        }
        Iter operator++(int) { Iter was = *this; ++*this; return was; }
        Iter& operator--() {
            if (i) i--;
            else c--, i = m->chunks[c]->n - 1;
            return *this;
        }
        bool operator==(const Iter& o) const { return c == o.c && i == o.i; }
    };

    /// The first entry whose key is not before k (Above: after k)
    template <bool Above, class It, class Map>
    static It bound(Map* m, const K& k) {
        const auto before = [&](const K& at) { return Above ? !(k < at) : at < k; };
        // (the last chunk that begins before the place, and in it)
        const size_t c = (size_t)(std::partition_point(m->firsts.begin(), m->firsts.end(), before) - m->firsts.begin());
        if (!c) return It(m, 0, 0);
        const Chunk& in = *m->chunks[c - 1];
        const uint32_t i = (uint32_t)(std::partition_point(in.at, in.at + in.n, [&](const Entry& e) { return before(e.first); }) - in.at);
        return i == in.n ? It(m, c, 0) : It(m, c - 1, i);
    }

public:
    using iterator = Iter<false>;
    using const_iterator = Iter<true>;

    iterator begin() { return {this, 0, 0}; }
    iterator end() { return {this, chunks.size(), 0}; }
    const_iterator begin() const { return {this, 0, 0}; }
    const_iterator end() const { return {this, chunks.size(), 0}; }
    size_t size() const { return count; }
    bool empty() const { return !count; }
    void clear() { chunks.clear(), firsts.clear(), count = 0; }
    /// The last key (of a map that is not empty)
    const K& last_key() const { return chunks.back()->at[chunks.back()->n - 1].first; }

    iterator lower_bound(const K& k) { return bound<false, iterator>(this, k); }
    iterator upper_bound(const K& k) { return bound<true, iterator>(this, k); }
    const_iterator lower_bound(const K& k) const { return bound<false, const_iterator>(this, k); }
    const_iterator upper_bound(const K& k) const { return bound<true, const_iterator>(this, k); }
    iterator find(const K& k) {
        const iterator it = lower_bound(k);
        return it == end() || k < it->first ? end() : it;
    }
    const_iterator find(const K& k) const {
        const const_iterator it = lower_bound(k);
        return it == end() || k < it->first ? end() : it;
    }

    /// k put in at `at`, its place in the order (lower_bound of a key that is not here). The new entry's place
    iterator insert_at(iterator at, const K& k, const V& v) {
        size_t c = at.c;
        uint32_t i = at.i;
        if (i == 0 && c > 0 && chunks[c - 1]->n < Cap) c--, i = chunks[c]->n;   // (between two chunks: after the first of them)
        if (c == chunks.size()) {
            chunks.push_back(std::make_unique<Chunk>()), firsts.push_back(k);
        } else if (chunks[c]->n == Cap) {
            // (full: its later half goes to a chunk of its own)
            auto half = std::make_unique<Chunk>();
            Chunk& from = *chunks[c];
            constexpr uint32_t keep = Cap / 2;
            half->n = Cap - keep;
            std::copy(from.at + keep, from.at + Cap, half->at);
            from.n = keep;
            firsts.insert(firsts.begin() + (std::ptrdiff_t)c + 1, half->at[0].first);
            chunks.insert(chunks.begin() + (std::ptrdiff_t)c + 1, std::move(half));
            if (i > keep) c++, i -= keep;
        }
        Chunk& in = *chunks[c];
        std::copy_backward(in.at + i, in.at + in.n, in.at + in.n + 1);
        in.at[i] = Entry{k, v};
        in.n++, count++;
        if (!i) firsts[c] = k;
        return {this, c, i};
    }
    std::pair<iterator, bool> try_emplace(const K& k, const V& v) {
        const iterator it = lower_bound(k);
        if (it != end() && !(k < it->first)) return {it, false};
        return {insert_at(it, k, v), true};
    }
    void set(const K& k, const V& v) {
        const auto [it, made] = try_emplace(k, v);
        if (!made) it->second = v;
    }

    /// The entry after the one taken out
    iterator erase(iterator at) {
        size_t c = at.c;
        uint32_t i = at.i;
        Chunk& in = *chunks[c];
        std::copy(in.at + i + 1, in.at + in.n, in.at + i);
        in.n--, count--;
        if (!in.n) {
            chunks.erase(chunks.begin() + (std::ptrdiff_t)c), firsts.erase(firsts.begin() + (std::ptrdiff_t)c);
            return {this, c, 0};
        }
        if (!i) firsts[c] = in.at[0].first;
        if (c + 1 < chunks.size() && in.n + chunks[c + 1]->n <= Cap / 2) {   // (two that have emptied: one)
            const Chunk& next = *chunks[c + 1];
            std::copy(next.at, next.at + next.n, in.at + in.n);
            in.n += next.n;
            chunks.erase(chunks.begin() + (std::ptrdiff_t)c + 1), firsts.erase(firsts.begin() + (std::ptrdiff_t)c + 1);
        }
        return i == in.n ? iterator(this, c + 1, 0) : iterator(this, c, i);
    }
    size_t erase(const K& k) {
        const iterator it = find(k);
        if (it == end()) return 0;
        erase(it);
        return 1;
    }
};
} // namespace mkwvk
