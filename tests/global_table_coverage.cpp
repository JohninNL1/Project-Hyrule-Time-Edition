#include "page_table_census.h"
#include <cassert>
#include <cstdio>
#include <memory>
#include <vector>
#if __has_include("global_page_table.h")
#define HYRULE_GLOBAL_PAGE_TABLE
#include "global_page_table.h"
#endif
using namespace mkwvk;
int main() {
#ifndef HYRULE_GLOBAL_PAGE_TABLE
    std::fputs("Missing ordered GPU table coverage\n", stderr);
    return 1;
#else
    std::unique_ptr<GlobalPageTable> t(new GlobalPageTable{});
    const auto phys = kPageWindows[0].base, end = kPageWindows[1].base+kPageWindows[1].bytes;
    const auto virt = kPageWindows[2].base;
    uint64_t host = phys;
    auto resolve = [&](uint64_t gpu) -> uint64_t {return gpu == virt ? host : 0;};
    assert(page_table_index(phys-1)<0 && page_table_index(end)<0);
    assert(page_table_index(end-1)>=0 && page_table_index(virt+ (4ull<<30))<0);
    uint64_t dev = 0x123400000ull;
    t->set(phys,phys+0x20000,dev);
    // A subpage assignment cannot replace disjoint bytes with another allocation's address.
    t->set(phys+4,phys+8,dev+0x1004);
    assert(!t->cover(phys+4,4,phys+4,dev+0x1004,resolve));
    t->set(phys,phys+0x1000,dev);
    t->note_alias(virt);
    t->refresh(10, resolve);
    assert(t->cover(virt+7, 0x1234, phys+7, dev+7, resolve));
    assert(!t->cover(virt+8, 1, phys+8, dev+0x1008, resolve));
    assert(!t->cover(virt, 1, phys, 0, resolve));
    assert(!t->cover(end-2, 4, end-2, dev, resolve));
    assert(!t->cover(UINT64_MAX, 8, phys, dev, resolve));
    assert(!t->cover(virt+0xffff, 2, phys+0xffff, dev+0xffff, resolve));
    const auto vi = page_table_index(virt);
    uint64_t device_seen = 0;
    std::vector<uint64_t> queued;
    auto flush = [&] {
        t->flush([&](uint64_t i, const uint64_t* entries, size_t count) {
            assert(count && count <= 8192);
            if (vi >= (int64_t)i && uint64_t(vi)-i < count) queued.push_back(entries[vi-i]);
        });
    };
    flush();
    auto old = t->generation();
    t->set(phys,phys+0x10000,dev+0x800000);
    t->refresh(10,resolve);
    assert(t->generation()!=old);
    assert(!t->cover(virt, 8, phys, dev, resolve));
    assert(t->cover(virt, 8, phys, dev+0x800000, resolve));
    flush();
    assert(queued.size()==2 && device_seen==0);
    device_seen=queued[0]; assert(device_seen==dev);
    device_seen=queued[1]; assert(device_seen==dev+0x800000);
    host=phys+0x10000;
    t->refresh(11,resolve);
    assert(!t->cover(virt, 4, phys, dev+0x800000, resolve));
    assert(t->cover(virt, 4, host, dev+0x10000, resolve));
    flush();
    assert(queued.back()==dev+0x10000);
    host=0;
    t->refresh(12,resolve);
    flush();
    assert(queued.back()==0);
    host=phys;
    t->set(phys,phys+0x20000,0);
    t->refresh(13,resolve);
    assert(!t->cover(virt,4,phys,dev,resolve));
    t->set(phys,phys+0x20000,dev);
    t->refresh(13,resolve);
    assert(t->cover(virt,4,phys,dev,resolve));
    flush();
    assert(queued.back()==dev);
    std::puts("PASS: ordered aliases, physical backing replacement, unmap/reuse, refused conflicts and replay");
#endif
}
