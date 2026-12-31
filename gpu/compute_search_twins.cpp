// Prepare the bound-buffer search twins of compute programs for the PS5 package.
//
// The runtime global-table path (vk_draw.cpp global_table_program) can request a program's search twin,
// variant ^ kSearchTwinMask, whenever the live descriptor buffers are not covered by the page table. On the
// PS5 the twin must already be in the prepared package: a missing one is a terminal error (b112 exited on
// compute key 5b9ba94d1c822e80). The seed producer (offline_program_bank.cpp) makes twins for graphics
// programs only, so this tool makes them for every reachable compute base of a sealed bank.
//
// It runs the producer's own translator and serializer in the producer's exact target configuration (its
// main, as --identity, sets the device model up), and leaves offline_program_bank.cpp untouched: that file's
// bytes are the sealed package's target-model identity.
#define main offline_frontend_main
#include "offline_program_bank.cpp"
#undef main
#include "vk/global_table_eligibility.h"
#include <set>

namespace mkwvk {
void put_head(std::vector<uint8_t>& o, const Program& p);
void put_info(std::vector<uint8_t>& o, const Shader::Info& i);
}  // namespace mkwvk

namespace {
using namespace mkwvk;

// A record's plain payload exactly as program_cache_save serializes it (before its zstd frame).
std::vector<uint8_t> record_payload(const Program& p, const std::vector<std::vector<uint32_t>>& spirv) {
    std::vector<uint8_t> o;
    const auto raw = [&](const void* d, size_t n) {
        o.insert(o.end(), static_cast<const uint8_t*>(d), static_cast<const uint8_t*>(d) + n);
    };
    const auto list = [&](const auto& v) {
        const uint64_t n = v.size();
        raw(&n, 8);
        if (n) raw(v.data(), n * sizeof v[0]);
    };
    put_head(o, p);
    const uint64_t stages = p.stages.size();
    raw(&stages, 8);
    for (size_t k = 0; k < p.stages.size(); ++k) {
        const auto& st = p.stages[k];
        raw(&st.nvn_stage, sizeof st.nvn_stage);
        raw(&st.vk_stage, sizeof st.vk_stage);
        list(spirv[k]);
        list(st.c1);
        put_info(o, st.info);
    }
    return o;
}

// Translate a stored compute variant again from the owner seed, in the forced-slot environment seed_compute
// made it in, replaying its recorded texture questions and answers. search=true makes its bound-buffer search
// twin as program_search_twin does on desktop: the same answers, with force_search_loads.
std::unique_ptr<Program> replay_compute(const Program& base, bool search, std::vector<std::vector<uint32_t>>& words) {
    static const uint8_t no_types[8]{};
    const auto found = seed.index.find(base.key);
    if (found == seed.index.end() || !base.compute) return nullptr;
    const SeedStage& cs = seed.stages[found->second];
    if ((cs.stage & 7) != 5 || !cs.end) return nullptr;
    const Code code = stage_of_seed(cs);
    if (!code.ok) return nullptr;
    struct Restore {
        const uint8_t* control = seed_cs_control;
        Forced* slots = forced;
        std::vector<std::vector<uint32_t>>* capture = seed_capture;
        const std::vector<uint8_t>* questions = questions_in;
        size_t at = questions_at;
        const std::vector<Program::Answer>* answers = answers_in;
        bool search = Shader::Backend::SPIRV::force_search_loads;
        ~Restore() {
            seed_cs_control = control, forced = slots, seed_capture = capture;
            questions_in = questions, questions_at = at, answers_in = answers;
            Shader::Backend::SPIRV::force_search_loads = search;
        }
    } restore;
    auto blank = std::make_unique<NvnState>();
    blank->nvattr = 16;
    seed_cs_control = seed.blob.data() + cs.control;
    Forced slots;
    uint32_t count = 0, end = 0;
    slots.lo = compute_ssbo_table(*blank, &count, &end) + 16 * count;   // (as seed_compute lays the slots out)
    slots.hi = end;
    const auto portable = answers_portable(base);
    auto p = std::make_unique<Program>();
    p->key = base.key;
    p->compute = true;
    words.clear();
    forced = &slots, seed_capture = &words;
    questions_in = &base.questions, questions_at = 0;
    // (a base whose translation asked nothing never had record_answers run: keep it that way)
    answers_in = base.questions.empty() && base.answers.empty() ? nullptr : &portable;
    Shader::Backend::SPIRV::force_search_loads = search;
    translate_into(*p, *blank, nullptr, nullptr, &code, no_types);
    if (p->failed || words.size() != p->stages.size()) return nullptr;
    p->search_twin = search;
    p->variant = answers_hash(*p);
    return p;
}

struct TwinResult {
    std::unique_ptr<Program> twin;
    std::vector<std::vector<uint32_t>> words;
    const char* error = nullptr;
    bool same_code = false;
};

// The search twin of a stored compute base. The base is first translated again and must reproduce its stored
// record payload byte for byte: that proves the twin is made in the base's exact translation environment.
TwinResult compute_twin(const Program& base, const std::vector<uint8_t>& stored_payload) {
    TwinResult r;
    std::vector<std::vector<uint32_t>> base_words;
    auto again = replay_compute(base, false, base_words);
    if (!again) return r.error = "compute base did not translate again", std::move(r);
    if (record_payload(*again, base_words) != stored_payload)
        return r.error = "compute base replay differs from its stored record", std::move(r);
    r.twin = replay_compute(base, true, r.words);
    if (!r.twin) return r.error = "compute search twin did not translate", std::move(r);
    const auto& t = *r.twin;
    const bool same_answers = t.answers.size() == base.answers.size() &&
        std::equal(t.answers.begin(), t.answers.end(), base.answers.begin(), [](const auto& a, const auto& b) {
            return a.stage == b.stage && a.desc == b.desc && a.type == b.type && a.image == b.image;
        });
    if (t.variant != (base.variant ^ kSearchTwinMask) || t.questions != base.questions || !same_answers ||
        t.stages.size() != 1 || t.stages[0].nvn_stage != 5 || t.stages[0].vk_stage != VK_SHADER_STAGE_COMPUTE_BIT) {
        r.twin.reset();
        return r.error = "compute search twin differs from its base's answers or stage", std::move(r);
    }
    r.same_code = base_words == r.words;
    return r;
}

int usage() {
    fprintf(stderr, "usage: compute_search_twins --identity\n"
                    "       compute_search_twins OUT BASE_PREPARED [PART PARTS]\n"
                    "  OUT holds hyrule_shaders.bin; twins are written to OUT/cache, a report to OUT/compute-twins.jsonl\n");
    return 2;
}
}  // namespace

int main(int argc, char** argv) {
    // The producer's main sets the target device model and translator options, then answers --identity.
    char identity[] = "--identity", executable[] = "compute-search-twins";
    char* init[] = {executable, identity};
    if (argc == 2 && std::string_view(argv[1]) == "--identity") return offline_frontend_main(2, init);
    if (argc != 3 && argc != 5) return usage();
    {
        // (the identity line goes to stderr here: stdout carries only this tool's report)
        fflush(stdout);
        const int saved = dup(1);
        dup2(2, 1);
        const int ready = offline_frontend_main(2, init);
        fflush(stdout);
        dup2(saved, 1);
        close(saved);
        if (ready) return 3;
    }
    output_root = argv[1];
    const std::string base_dir = argv[2];
    const uint64_t part = argc == 5 ? strtoull(argv[3], nullptr, 10) : 0, parts = argc == 5 ? strtoull(argv[4], nullptr, 10) : 1;
    if (!parts || part >= parts) return usage();
    if (!env_on("RX_VK_PROGRAM_CACHE_ZSTD") || !Shader::Backend::SPIRV::graphics_table_loads) {
        fprintf(stderr, "compute search twins need RX_VK_PROGRAM_CACHE_ZSTD=1 and the global table enabled\n");
        return 2;
    }
    if (!seed_open()) return 3;

    FILE* idx = fopen((base_dir + "/hyrule_programs.zst.idx").c_str(), "rb");
    FILE* bank = fopen((base_dir + "/hyrule_programs.zst.bin").c_str(), "rb");
    uint32_t ih[2]{}, bh[2]{};
    uint64_t istamp = 0, bstamp = 0;
    if (!idx || !bank || fread(ih, 4, 2, idx) != 2 || fread(&istamp, 8, 1, idx) != 1 || fread(bh, 4, 2, bank) != 2 ||
        fread(&bstamp, 8, 1, bank) != 1 || ih[0] != 0x58495048 || ih[1] != 1 || bh[0] != 0x32505348 || bh[1] != 0 ||
        istamp != program_cache_stamp() || bstamp != istamp) {
        fprintf(stderr, "base bank missing or not for this target\n");
        return 14;
    }
    struct Row { uint64_t key; DiskRecord record; };
    std::vector<Row> rows;
    for (int64_t at = 16;;) {
        uint64_t key = 0, size = 0;
        uint32_t kind = 0;
        if (fread(&key, 8, 1, idx) != 1) break;
        if (fread(&size, 8, 1, idx) != 1 || fread(&kind, 4, 1, idx) != 1 || !size || size > (256u << 20)) return 14;
        rows.push_back({key, {at + 20, size_t(size), kind}});   // (DiskRecord::at: the payload, after the 20-byte head)
        at += 20 + int64_t(size);
    }
    fclose(idx);
    disk_init();
    if (!disk_on) return 6;
    // Twins already in the base are not made again.
    std::set<std::pair<uint64_t, uint64_t>> present_twins;
    for (const auto& row : rows)
        if ((row.record.kind & 33) == 33 && !(row.record.kind & 64)) {
            std::vector<std::unique_ptr<Program>> got;
            program_cache_read(bank, nullptr, row.key, {row.record}, got);
            if (got.size() != 1) return 15;
            present_twins.emplace(row.key, got[0]->variant);
        }
    FILE* report = fopen((output_root + "/compute-twins.jsonl").c_str(), "w");
    if (!report) return 4;
    size_t bases = 0, eligible = 0, made = 0, present = 0, failed = 0, same = 0;
    for (const auto& row : rows) {
        if (!(row.record.kind & 1) || (row.record.kind & (32 | 64)) || row.key % parts != part) continue;
        ++bases;
        std::vector<std::unique_ptr<Program>> got;
        program_cache_read(bank, nullptr, row.key, {row.record}, got);
        if (got.size() != 1 || !got[0]->compute) {
            ++failed;
            fprintf(report, "{\"key\":\"%016llx\",\"at\":%lld,\"status\":\"unreadable-base\"}\n", (unsigned long long)row.key,
                    (long long)row.record.at);
            continue;
        }
        const Program& base = *got[0];
        if (!search_twin_reachable(base)) continue;
        ++eligible;
        if (present_twins.count({row.key, base.variant ^ kSearchTwinMask})) { ++present; continue; }
        std::vector<uint8_t> stored(row.record.size), plain;
        const uint8_t* payload = nullptr;
        size_t payload_size = 0;
        if (_fseeki64(bank, row.record.at, SEEK_SET) || fread(stored.data(), 1, stored.size(), bank) != stored.size() ||
            !program_cache_payload(stored.data(), stored.size(), row.record.kind, plain, &payload, &payload_size)) {
            ++failed;
            fprintf(report, "{\"key\":\"%016llx\",\"variant\":\"%016llx\",\"status\":\"unreadable-payload\"}\n",
                    (unsigned long long)row.key, (unsigned long long)base.variant);
            continue;
        }
        auto result = compute_twin(base, std::vector<uint8_t>(payload, payload + payload_size));
        if (!result.twin) {
            ++failed;
            fprintf(report, "{\"key\":\"%016llx\",\"variant\":\"%016llx\",\"status\":\"failed\",\"reason\":\"%s\"}\n",
                    (unsigned long long)row.key, (unsigned long long)base.variant, result.error);
            continue;
        }
        program_cache_save(*result.twin, result.words);
        ++made;
        same += result.same_code;
        fprintf(report, "{\"key\":\"%016llx\",\"base\":\"%016llx\",\"variant\":\"%016llx\",\"same_code\":%s,\"status\":\"translated\"}\n",
                (unsigned long long)row.key, (unsigned long long)base.variant, (unsigned long long)result.twin->variant,
                result.same_code ? "true" : "false");
        if (made % 200 == 0) {
            fflush(report);
            fprintf(stderr, "COMPUTE TWINS part %llu/%llu: bases=%zu eligible=%zu made=%zu failed=%zu\n", (unsigned long long)part,
                    (unsigned long long)parts, bases, eligible, made, failed);
        }
    }
    program_cache_flush();
    fclose(report);
    fclose(bank);
    seed_close();
    printf("{\"part\":%llu,\"parts\":%llu,\"compute_bases\":%zu,\"eligible\":%zu,\"made\":%zu,\"present\":%zu,\"same_code\":%zu,"
           "\"failed\":%zu}\n",
           (unsigned long long)part, (unsigned long long)parts, bases, eligible, made, present, same, failed);
    return failed || made + present != eligible ? 5 : 0;
}
