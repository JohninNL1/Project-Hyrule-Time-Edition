// A guest image needs accepted producer submissions; recording ownership is not content.
#pragma once
#include <atomic>
#include <cstdint>
#include <memory>
#include <mutex>
#include <unordered_map>
#include <vector>
namespace mkwvk::loading_ui {
struct ContentSubmission {
    enum Status { Pending, Accepted, Rejected };
    uint64_t order;
    std::atomic<Status> status{Pending};
    std::mutex dependencies_mutex;
    std::vector<std::shared_ptr<ContentSubmission>> dependencies;
    explicit ContentSubmission(uint64_t n):order(n){}
    void depend_on(const std::shared_ptr<ContentSubmission>& producer) {
        if (producer.get()==this) return;
        std::lock_guard lock(dependencies_mutex);
        for (const auto& existing:dependencies) if (existing==producer) return;
        dependencies.push_back(producer);
    }
    void complete(bool success) {
        if (!success) { status.store(Rejected,std::memory_order_release);return; }
        std::lock_guard lock(dependencies_mutex);
        for (const auto& dependency:dependencies)
            if (dependency->status.load(std::memory_order_acquire)!=Accepted) {
                status.store(Rejected,std::memory_order_release);return;
            }
        Status expected=Pending;
        status.compare_exchange_strong(expected,Accepted,std::memory_order_release);
    }
};
using Submission = std::shared_ptr<ContentSubmission>;
struct ContentProof {
    Submission submission;
    std::shared_ptr<const ContentProof> source;
};
using Proof = std::shared_ptr<const ContentProof>;
inline std::atomic<bool> content_tracking{false};
inline thread_local Submission content_recording;
inline std::mutex content_commands_mutex;
inline std::unordered_map<uintptr_t,Submission> content_commands;
inline void start_content_tracking() { content_tracking.store(true,std::memory_order_release); }
inline void stop_content_tracking() {
    content_tracking.store(false,std::memory_order_release);
    std::lock_guard lock(content_commands_mutex);content_commands.clear();
}
inline Submission begin_content_recording(uint64_t order) {
    return content_tracking.load(std::memory_order_acquire) ? std::make_shared<ContentSubmission>(order) : Submission{};
}
inline void use_content_recording(Submission submission) { content_recording=std::move(submission); }
inline void bind_content_command(uintptr_t command,const Submission& submission) {
    if (!submission || !command) return;
    std::lock_guard lock(content_commands_mutex);content_commands[command]=submission;
}
inline void content_command_submitted(uintptr_t command,bool success) {
    if (!content_tracking.load(std::memory_order_acquire)) return;
    std::lock_guard lock(content_commands_mutex);
    const auto found=content_commands.find(command);
    if (found!=content_commands.end()) found->second->complete(success);
}
inline bool accepted_content(Proof proof) {
    // Bound a conservative copy chain; a fresh actual draw/upload starts a new root.
    for (unsigned depth=0; proof && depth<512; ++depth) {
        if (!proof->submission || proof->submission->status.load(std::memory_order_acquire)!=ContentSubmission::Accepted) return false;
        proof=proof->source;
        if (!proof) return true;
    }
    return false;
}
class GuestContent {
#if defined(__cpp_lib_atomic_shared_ptr) && __cpp_lib_atomic_shared_ptr>=201711L
    std::atomic<Proof> proof_;
    void store(Proof proof) { proof_.store(std::move(proof),std::memory_order_release); }
#else
    Proof proof_;
    void store(Proof proof) { std::atomic_store_explicit(&proof_,std::move(proof),std::memory_order_release); }
#endif
public:
    Proof snapshot() const {
#if defined(__cpp_lib_atomic_shared_ptr) && __cpp_lib_atomic_shared_ptr>=201711L
        return proof_.load(std::memory_order_acquire);
#else
        return std::atomic_load_explicit(&proof_,std::memory_order_acquire);
#endif
    }
    bool valid() const { return accepted_content(snapshot()); }
    void clear() { store({}); }
    void write(bool nonempty) {
        if (!nonempty || !content_tracking.load(std::memory_order_acquire) || !content_recording) return;
        const Proof old=snapshot();
        if (old && old->submission==content_recording && !old->source) return;
        Proof proof=std::make_shared<ContentProof>(ContentProof{content_recording,{}});
        store(std::move(proof));
    }
    void dispatch(uint32_t x,uint32_t y,uint32_t z) { write(x && y && z); }
    // A replacement allocation contains none of the old image until this recording's copy is accepted.
    void rebind_copy() {
        if (!content_tracking.load(std::memory_order_acquire)) return;
        if (!content_recording) { clear();return; }
        copy(*this,true);
    }
    void copy(const GuestContent& source,bool nonempty) {
        if (!nonempty || !content_tracking.load(std::memory_order_acquire) || !content_recording) return;
        Proof from=source.snapshot();
        // Parallel workers may publish later stream segments before the earlier copy records.
        if (!from || !from->submission || from->submission->order>content_recording->order) { clear();return; }
        content_recording->depend_on(from->submission);
        Proof proof=std::make_shared<ContentProof>(ContentProof{content_recording,std::move(from)});
        store(std::move(proof));
    }
};
}
