#pragma once
#include <functional>
#include <utility>
#include <vector>

namespace mkwvk {
// Descriptor preparation can import resources while deciding which pipeline to use.
// Publish shader writes only after that pipeline is ready. Closures hold values from
// this recording and are either committed in order or destroyed before the next item.
class DescriptorWrites {
    std::vector<std::function<void()>> pending;
    static inline thread_local DescriptorWrites* current = nullptr;
public:
    template<class Build> void capture(Build build) {
        struct Restore {
            DescriptorWrites* previous;
            ~Restore() { current = previous; }
        } restore{current};
        current = this;
        build();
    }
    template<class Write> static bool defer(Write write) {
        if (!current) return false;
        current->pending.emplace_back(std::move(write));
        return true;
    }
    void discard() { pending.clear(); }
    void commit() {
        for (auto& write : pending) write();
        discard();
    }
};
template<class Write> bool defer_descriptor_write(Write write) {
    return DescriptorWrites::defer(std::move(write));
}
template<class Write> void publish_descriptor_write(Write write) {
    if (!defer_descriptor_write(write)) write();
}
}
