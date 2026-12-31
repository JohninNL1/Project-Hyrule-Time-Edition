/* RX_VK_RUNS=<1 to 6> (off unless set): draws in a row the short way (after Longshot Oberon's RUN1 to RUN4, written for this tree's descriptors, copies
   and page table). A part of vk_draw.cpp, included just before draw().

   A draw goes the whole way of draw(): its program and pipeline looked up, every buffer and texture resolved, every piece of state compared. Many draws
   follow one of the same program in the same pass, and differ from it in an object's own buffers, its vertices and its indices. Such a draw binds what
   changed and draws, while all that the whole way would look at is as it was for the draw before: the program, the targets, the pass, the command buffer,
   the primitive, the state, the textures registered, and what is bound on the command buffer (the trackers the whole way itself goes by).
     1: draws with a depth target alone
     2: with colour targets too, and with other textures. The scene's camera and a moving model's bones are noted here as there
     3: of programs that follow pointers into the game's memory too, or pick their buffers among pointers
     4: through another state too (vertex format, strides, culling, depth bias, viewport, scissor, stencil words): its pipeline is looked up and the dynamic
        state set by the whole way's own functions. Not through one that tests or writes depth, blends or writes colour another way. And draws of programs
        with more descriptors than the driver pushes (32 with RADV): each that differs gets a set of its own, as the whole way gives it
     5: and a draw that follows none of its program begins a run by itself, where the whole way would have opened its pass: everything of it is looked up
        and bound anew (draw_run_start), but for what the whole way asks each time and is answered once: the program's shape, its page table, its lists
     6: and draws of a program's variant that searches the bound buffers, which the whole way takes while the game writes a buffer the program reads through the
        page table (it is read from a copy then: co_storage). The whole way builds the descriptors of both to know
   Anything that is not certain goes the whole way. It proves itself as it runs: Proof (draw_run_rules.h) says which draws go the whole way with what the
   short one would have bound worked out before; RunCheck compares the two, and the third difference ends the short way for that kind of draw.
   RX_VK_RUNS_TRIAL=1: on and off in turns, and what the renderer's time is with it and without (Trial). =2: always on, and its parts (RunPart) on and off
   in turns, one after the other (Trials).
   RX_VK_RUNS_TIME=1: where a short draw's time goes (Laps), and which draws go the whole way still: how many of which program, for how long and why. */
#pragma once

namespace {

enum RunKind : uint8_t { kRunDepth, kRunColour, kRunFollow, kRunLarge, kRunStart, kRunSearch, kRunKinds };   // (what a draw is counted, compared and turned off by)
constexpr const char* kRunKindName[kRunKinds] = {"with a depth target alone", "with a colour target", "of programs that follow pointers", "of programs with more descriptors than are pushed",
                                                 "that follow none of their program", "of variants that search the bound buffers"};
enum RunWhy { kRunProgram, kRunPass, kRunDraw, kRunState, kRunRegistered, kRunTexture, kRunBuffer, kRunTable, kRunSeldom, kRunNever, kRunNotReady, kRunUnfit, kRunOff, kRunWhys };
constexpr const char* kRunWhyName[kRunWhys] = {"another program", "another pass", "another kind of draw", "another state", "textures registered since", "a texture", "a buffer",
                                               "the page table", "seldom worth it", "a program none can bind", "nothing to go on from", "no depth target, or quads", "a kind that is off"};

/// What RX_VK_RUNS_TRIAL=2 measures by itself: draws of variants that search the bound buffers (RX_VK_RUNS=6); what may move noted for the upscaler on a thread of
/// its own, and what stands still not noted (motion_later, for draws either way); and the present left to the thread that submits its copy (present_image).
/// (2026-12-31, measured at one place, 4,040 draws a frame: the notes 1.02 ms less, the present 51.5 fps against 49.1)
enum RunPart : uint32_t { kPartNotes = 1, kPartStill = 2, kPartPresent = 4, kPartSearch = 8 };
constexpr int kRunTrials = 2;
constexpr uint32_t kRunTrialParts[kRunTrials] = {kPartSearch, kPartNotes | kPartStill | kPartPresent | kPartSearch};
constexpr const char* kRunTrialName[kRunTrials] = {"variants that search the bound buffers the short way", "that, what may move and the present"};
/// (RUN5) Why a draw began no run by itself
enum RunStartWhy { kStartKind, kStartSmall, kStartPass, kStartProgram, kStartNever, kStartSeldom, kStartTarget, kStartPipeline, kStartTexture, kStartEntry, kStartNew, kStartBuffer, kStartTable, kStartNone, kStartWhys };
constexpr const char* kRunStartWhyName[kStartWhys] = {"a kind of draw none is for", "six vertices or fewer", "its targets, or nothing bound yet", "a program not known yet", "a program none can bind", "seldom worth it",
                                                      "a target of the pass is read", "its pipeline", "a texture", "an entry of a table of textures", "a texture registered meanwhile", "a buffer", "the page table",
                                                      "compared, or a run not asked for"};

enum RunLap { kLapState, kLapTextures, kLapBuffers, kLapTable, kLapPush, kLapVertices, kLapIndices, kLapSet, kLapDraw, kLaps };
constexpr const char* kRunLapName[kLaps] = {"what must be as it was", "textures", "buffers", "page table", "the push", "vertices", "indices", "camera and state", "the draw"};
/// (RX_VK_RUNS_TIME) The sections of a draw the whole way, as draw() goes by them
enum WholeLap { kWholeTried, kWholeTargets, kWholeProgram, kWholeTable, kWholePipe, kWholeMotion, kWholeDesc, kWholeHazards, kWholePass, kWholeBind, kWholeDyn, kWholeVertices, kWholeDraw, kWholeNext, kWholeLaps };
constexpr const char* kWholeLapName[kWholeLaps] = {"the short way asked first", "targets and camera", "program", "page table", "pipeline", "what may move", "descriptors", "hazards", "the pass",
                                                   "pipeline and descriptors bound", "dynamic state", "vertices", "indices and the draw", "a run begun"};
enum RunWhole { kWholeSame, kWholeBack, kWholeFirst, kWholeKind, kWholes };
constexpr const char* kRunWholeName[kWholes] = {"of the program of the draw before", "of a program drawn before in the pass", "a program's first in a pass", "of a kind left out"};

/// A descriptor of a program, and what it was bound to last
struct RunBuf {
    enum What : uint8_t { kUniform, kStorage, kTexture };
    enum Stands : uint8_t { kFixed, kAny, kNothing };   // (a texture's: another one ends the run; another may take its place; none is bound for its word)
    const Stage* st;
    const Shader::TextureDescriptor* tex;
    uint64_t addr, size;       // (a buffer's; a texture's handle is in size)
    uint64_t from, from_size;  // (what a storage buffer's address, a bank's words or a texture's handle were read from, as that was)
    uint32_t offset;           // (a storage buffer's: its words in the bank; a uniform buffer's: how far its program reads it)
    uint8_t what, ns, index;
    uint8_t bank;              // (a texture's: the constant buffer its whole handle lies in, 2 or a game's own; 0: read again for each draw)
    uint8_t stands;
    uint16_t slot, count;      // (its first descriptor among the program's, and how many: over 1 for a table of textures alone)
    bool picked, table;        // (a storage buffer's: its address may be bare, Info::native_global_bounds; its program reads it through the page table)
};
/// A constant word some texture's handle is worked out from
struct RunRead {
    const Stage* st;
    uint32_t offset;
    uint8_t ns, bank;
    bool operator==(const RunRead&) const = default;
};
/// What a program needs bound, made once for each
struct RunShape {
    static constexpr uint32_t kMost = 60, kMostSlots = Pushed::kPackedMost / 24, kMostReads = 24;   // (bindings: a bit each in textures and buffers; descriptors)
    uint32_t n = 0, slots = 0;
    uint32_t kinds[3]{};                    // (its uniform buffers, storage buffers and textures: what a set of it takes from a pool)
    bool large = false;                     // (more than the driver pushes: a set of its own for each draw that differs)
    bool known = false;                     // (reads is all its textures' handles are worked out from)
    std::vector<RunRead> reads;
    size_t bytes() const { return (size_t)slots * 24; }
    uint64_t textures = 0, buffers = 0;     // (which are textures, and which buffers may be others for the next draw)
    int tabled = -1;                        // (the one of buf that is a table of textures)
    bool pointers = false;                  // (kRunFollow)
    bool follows = false;                   // (as push_constants has it: it reads the game's memory where it lies)
    bool table = false, each = false;       // (it goes through the page table; something of it is read again for each draw)
    bool search = false;                    // (a variant that searches what is bound, and follows the page table only past that: kRunSearch)
    std::vector<RunBuf> buf;
};
/// (RUN5) What the whole way bound a program's textures to: some handles name none, and the memo knows nothing of those (a light without a shadow map)
struct RunTable {
    uint64_t registered = 0, destroyed = 0, samplers = 0;
    uint32_t handles[RunShape::kMostSlots]{};
    uint8_t bound[Pushed::kPackedMost]{};
};
struct RunProg {
    const Program* p = nullptr;
    const RunShape* shape = nullptr;
    draw_runs::Kept kept{};
    int64_t last_pass = -1;                 // (the pass of its last draw the whole way)
    draw_runs::Starts starts{};
    RunTable* table = nullptr;
    bool table_old = false;                 // (a draw had an entry it does not know: the next one the whole way fills it again)
    const Program* twin = nullptr;          // (kRunSearch: the variant its last draw the whole way took; null: itself)
    const Program* base = nullptr;          // (a variant's: the program the picker names)
    struct { int64_t n = 0, timed = 0, seldom = 0; uint64_t ticks = 0; uint8_t why = kStartNone; } whole{};   // (RX_VK_RUNS_TIME: its draws the whole way)
};
struct DrawRun {
    static constexpr size_t kAt1 = offsetof(NvnState, blend), kTo1 = offsetof(NvnState, vbuf);             // (blend, depth, polygon.., vertex attributes, strides)
    static constexpr size_t kAt2 = offsetof(NvnState, viewport), kTo2 = offsetof(NvnState, copy_stride);   // (viewport, scissor, stencil, bias.., render enable)
    bool on = false;                        // (the next draw may go the short way)
    bool complete = false, colour = false;  // (every vertex stream bound; it has a colour target)
    RunKind kind = kRunDepth;
    int prim = 0;
    VkPrimitiveTopology topo = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    const Program* p = nullptr;
    const Program* base = nullptr;          // (the one the picker names: p, or what p is the variant of)
    const RunShape* shape = nullptr;
    draw_runs::Kept* kept = nullptr;
    draw_runs::Copied copied{};             // (kRunSearch)
    PipeEntry* entry = nullptr;
    VkPipeline pipeline = VK_NULL_HANDLE;
    VkDescriptorUpdateTemplate tpl = VK_NULL_HANDLE;
    VkCommandBuffer cmd = VK_NULL_HANDLE;
    int64_t pass = 0;
    uint64_t serial = 0, rt_serial = 0, bind_gen = 0, stamp = 0, updates = 0, vb_stamp = 0, table_seen = 0;
    uint64_t tex_gen[kNvnStages]{}, registered = 0, destroyed = 0, samplers = 0;
    uint32_t epoch = 0;
    uint64_t camera = 0, camera_size = 0, camera_updates = 0;   // (the scene's uniform block as the camera was last asked for in it)
    uint8_t types[8]{};
    Targets at;
    NVNbufferRange vbuf[16]{};
    uint8_t state1[kTo1 - kAt1]{}, state2[kTo2 - kAt2]{};
    RunBuf buf[RunShape::kMost]{};
    bool computed = false;                  // (reads holds the words of shape->reads as the last draw had them)
    struct { uint64_t from, from_size; uint32_t word; } reads[RunShape::kMostReads]{};
    uint32_t table[RunShape::kMostSlots]{};  // (the handles of its table of textures)
    const Program* last = nullptr;          // (the draw before, whichever way it went)
    int64_t last_pass = -1;
};
TLS_OBJECT(run_of_thread, DrawRun)
struct {
    draw_runs::Proof proof[kRunKinds];
    draw_runs::Trial trial;
    draw_runs::Trials<kRunTrials> trials;
    uint32_t resting = 0;                   // (the parts that are off in this turn of theirs)
    draw_runs::Laps<kLaps> laps;
    draw_runs::Laps<kWholeLaps> whole_laps, whole_opens;   // (draws the whole way; those of them that opened a pass)
    int64_t whole[kWholes]{};
    bool rest = false;                      // (the trial's turn without it)
    int64_t start_why[kStartWhys]{};
    uint8_t start_last = kStartNone;        // (this draw's)
    int64_t drawn[kRunKinds]{}, all = 0, textures = 0, states = 0, why[kRunWhys]{};   // (since the last report; all: since the start)
} run_st;
inline bool run_no(RunWhy w) { return run_st.why[w]++, false; }
inline void whole_laps_begin(bool mesh) {
    if (run_st.whole_laps.wanted) [[unlikely]] mesh ? void(run_st.whole_laps.on = false) : void(run_st.whole_laps.begin(HYRULE_RDTSC()));
}
inline void whole_lap(WholeLap l) {
    if (run_st.whole_laps.on) [[unlikely]] run_st.whole_laps.lap(l, HYRULE_RDTSC());
}
inline void run_lap(RunLap l) {
    if (run_st.laps.on) [[unlikely]] run_st.laps.lap(l, HYRULE_RDTSC());
}

int runs_wanted() {
    const char* const e = getenv("RX_VK_RUNS");
    const int mode = !e || env_value_off(e) ? 0 : std::clamp(atoi(e), 0, 6);
    if (!mode) return 0;
    const char* why = nullptr;
    // (what looks at each draw as it goes the whole way, or has it bound in another manner)
    for (const char* name : {"RX_VK_BARRIER_EVERY_DRAW", "RX_VK_ORDER_WATCH", "RX_VK_SKIP_FILE", "RX_VK_DUMP_EACH", "RX_VK_LOG_RESTART", "RX_VK_PUSH_STATE_OLD",
                             "RX_VK_PROBE", "RX_VK_PASS_TRACE", "RX_VK_COND_LOG", "RX_VK_COND_REC_CLEAR", "RX_VK_EXPOSURE_LOG", "RX_VK_FLASH_RECORD", "RX_VK_PUSH_ALL",
                             "RX_VK_PROF_FINE", "RX_VK_LOG_DRAWS", "RX_VK_PARALLEL", "RX_VK_BANK_GEN_OFF", "RX_VK_LIGHT_CAP", "RX_VK_DLSS_TRACE", "RX_VK_TRACE_TEX",
                             "RX_VK_LOG_IMG", "RX_VK_WATCH_PROG", "RX_VK_MASK_BLEND", "RX_VK_TWIN_CARRY", "RX_VK_SKIP_PROG_DEPTH", "RX_VK_SKIP_PROG_COLOR"})
        if (const char* v = getenv(name); v && *v && !env_value_off(v)) why = name;
    if (const char* v = getenv("RX_VK_VB_RANGE"); v && atoi(v) == 0) why = "RX_VK_VB_RANGE";
    if (stats_dir()) why = "RX_VK_DRAW_STATS";
    if (ub_snapshot_wanted()) why = "RX_VK_UB_SNAPSHOT";
    if (desc_reuse_level() == 0) why = "RX_VK_DESC_REUSE";
    if (tex_memo_mode() != 1) why = "RX_VK_TEX_DESC_MEMO";
    if (draw_lean_mode() != 1) why = "RX_VK_DRAW_OVERHEAD_LEAN";
    if (!build_lean()) why = "RX_VK_BUILD_LEAN (on with RX_VK_TURBO=1)";
    if (!push_packed_on()) why = "RX_VK_PUSH_PACKED (on with RX_VK_TURBO=1)";
    if (why) logf("vk: draws in a row go the whole way each: %s stands against RX_VK_RUNS", why);
    else logf("vk: draws in a row go a short way (RX_VK_RUNS=%d: %s), checked against the whole one: the first 2,000 of a kind, the first 16 of a program, then one in 64, "
              "in 256 and in 1,024%s", mode, mode == 1 ? "with a depth target alone" : mode == 2 ? "with colour targets too" : mode == 3 ? "of programs that follow pointers too"
              : mode == 4 ? "of programs that follow pointers and of many descriptors, and through other states too"
              : mode == 5 ? "of programs that follow pointers and of many descriptors, through other states, and begun by a program's first draw"
              : "of programs that follow pointers and of many descriptors, through other states, begun by a program's first draw, and of variants that search the bound buffers", env_on("RX_VK_RUNS_TRIAL") ? "; on and off in turns (RX_VK_RUNS_TRIAL)" : "");
    return why ? 0 : mode;
}
inline int runs_mode() {
    static const int mode = runs_wanted();
    return mode;
}
inline bool part_on(RunPart part) { return !(run_st.resting & part); }
inline bool runs_on(RunKind kind) { return runs_mode() > kind && !run_st.proof[kind].broken && !run_st.rest; }
inline bool run_search_on() { return runs_on(kRunSearch) && part_on(kPartSearch); }
inline RunKind run_kind(const RunShape& shape, bool colour) {
    return shape.search ? kRunSearch : shape.large ? kRunLarge : shape.pointers ? kRunFollow : colour ? kRunColour : kRunDepth;
}

/// The page table's answers are compared for each load (RX_VK_GP_TABLE=2), something is dumped or timed, or the start-up looks on: the whole way
bool runs_held_now() {
    return Shader::Backend::SPIRV::graphics_table_loads == 2 || dump_on() || g_fine || gprof_on() || checkpoints_on() || loading_ui::state.active() || reactive::wanted() ||
           par_active.load(std::memory_order_relaxed);
}

constexpr uint32_t kRunProgs = 4096;
RunProg* run_progs() {
    static RunProg* const at = new RunProg[kRunProgs]();
    return at;
}
template <class Each>
void run_prog_each(Each&& each) {
    for (uint32_t i = 0; i < kRunProgs; i++)
        if (run_progs()[i].p) each(run_progs()[i]);
}
RunProg& run_prog(const Program* p) {
    constexpr uint32_t kProgs = kRunProgs, kNear = 32;   // (each program its own place: one that lost it would prove itself again, sixteen draws the whole way)
    static RunProg* const at = run_progs();
    const uint32_t home = (uint32_t)(((uintptr_t)p * 0x9E3779B97F4A7C15ull) >> 52);
    for (uint32_t i = 0; i < kNear; i++) {
        RunProg& r = at[(home + i) & (kProgs - 1)];
        if (r.p == p) [[likely]] return r;
        if (!r.p) return r.p = p, r;
    }
    return at[home] = {.p = p};   // (all near it taken: the last one's that came. Its shape is left: a run may still go by it)
}

/// Null: the program has something no short way binds, and why
const RunShape* run_shape_make(const Program& p, const char*& why) {
    const auto no = [&](const char* w) { return why = w, (const RunShape*)nullptr; };
    if (p.fallback || p.fallback_task) return no("it stands in for a mesh program");
    if (p.search_twin && runs_mode() <= kRunSearch) return no("it searches the bound buffers");
    if (p.key == 0x3427a1dbefd5e02cull || p.key == 0xd547af983903a518ull) return no("it has passes of its own around it");   // (draw()'s MaskGuard and LensGuard)
    auto shape = std::make_unique<RunShape>();
    static const bool pointers_everywhere = env_on("RX_VK_HANDLE_POINTER_ALL");
    const auto add = [&](RunBuf b) {
        b.count = std::max<uint16_t>(b.count, 1), b.slot = (uint16_t)shape->slots;
        if (shape->buf.size() == RunShape::kMost || shape->slots + b.count > RunShape::kMostSlots) return false;
        shape->slots += b.count, shape->kinds[b.what] += b.count;
        return shape->buf.push_back(b), true;
    };
    shape->large = !p.push, shape->known = true, shape->search = p.search_twin;
    const auto reads = [&](const Stage& st, uint32_t program) {   // (the words a handle is worked out from; those of the storage buffers' addresses too)
        const auto word = [&](uint32_t bank, uint32_t offset) {
            if (bank == 1) return;   // (the program's own words)
            const RunRead r{&st, offset, (uint8_t)st.nvn_stage, (uint8_t)std::min(bank, 255u)};
            if (bank >= 3 + 16) shape->known = false;
            else if (std::find(shape->reads.begin(), shape->reads.end(), r) == shape->reads.end()) shape->reads.push_back(r);
        };
        const auto storage = [&](uint32_t binding) {
            if (binding >= st.info.storage_buffers_descriptors.size()) return;   // (it reads as 0)
            const auto& b = st.info.storage_buffers_descriptors[binding];
            word(b.cbuf_index, b.cbuf_offset), word(b.cbuf_index, b.cbuf_offset + 4);
        };
        if (program >= st.info.handle_programs.size()) return;
        const auto& code = st.info.handle_programs[program];
        shape->known &= handle_eval::inputs(code.data(), code.size(), word, storage);
    };
    bool a_table = false;
    for (const Stage& st : p.stages) {
        const Shader::Info& in = st.info;
        if (!in.image_descriptors.empty() || !in.texture_buffer_descriptors.empty() || !in.image_buffer_descriptors.empty()) return no("images, or textures that are buffers");
        if ((unsigned)st.nvn_stage > 4) return no("another stage");
        const uint8_t ns = (uint8_t)st.nvn_stage;
        const bool table = Shader::Backend::SPIRV::graphics_table_loads && uses_global_table(st, p);
        shape->pointers |= in.uses_global_memory || in.native_global_bounds, shape->follows |= in.uses_global_memory && p.uses_push, shape->table |= table;
        for (const auto& c : in.constant_buffer_descriptors)
            for (uint32_t index = c.index; index < c.index + c.count; index++) {
                if (index >= 3 + 16 || index >= Shader::Info::MAX_CBUFS) return no("a constant buffer past the last");
                uint32_t used = in.constant_buffer_used_sizes[index];   // (uniform_range's)
                if (in.uses_global_memory)
                    for (const auto& b : in.storage_buffers_descriptors)
                        if (b.cbuf_index == index) used = std::max(used, b.cbuf_offset + b.count * 16u);
                if (index != 1) shape->buffers |= 1ull << shape->buf.size();   // (c1 is the program's own words: one copy a recording)
                if (!add({.st = &st, .offset = used, .what = RunBuf::kUniform, .ns = ns, .index = (uint8_t)index})) return no("too many descriptors");
            }
        for (const auto& b : in.storage_buffers_descriptors) {
            if (b.count != 1 || b.is_written || b.cbuf_index >= 3 + 16 || (b.cbuf_index == 0 && b.cbuf_offset >= 0x880))
                return no(b.is_written ? "a buffer it writes" : b.count != 1 ? "a table of buffers" : "a buffer whose address lies elsewhere");   // (0x880: the pointer table)
            shape->buffers |= 1ull << shape->buf.size();
            if (!add({.st = &st, .offset = b.cbuf_offset, .what = RunBuf::kStorage, .ns = ns, .index = (uint8_t)b.cbuf_index, .picked = in.native_global_bounds && b.cbuf_index != 0,
                      .table = table}))
                return no("too many descriptors");
        }
        for (const auto& t : in.texture_descriptors) {
            const bool computed = t.handle_program != ~0U;
            if (t.count != 1 && (!computed || !t.count || std::exchange(a_table, true))) return no("tables of textures of another kind, or two");   // (a handle table, one at most)
            if (computed) reads(st, t.handle_program);
            if (t.count != 1) shape->tabled = (int)shape->buf.size();
            const bool plain = t.handle_program == ~0U && (!t.has_secondary || t.secondary_cbuf_index == t.cbuf_index);
            const uint8_t bank = plain && t.cbuf_index >= 2 && t.cbuf_index < 3 + 16 ? (uint8_t)t.cbuf_index : (uint8_t)0;
            const bool nothing = (pointers_everywhere || st.vk_stage == VK_SHADER_STAGE_FRAGMENT_BIT) && handle_is_storage_pointer(in, t, 0);   // (build_descriptors' single_handle)
            shape->each |= !bank, shape->textures |= 1ull << shape->buf.size();
            if (!add({.st = &st, .tex = &t, .what = RunBuf::kTexture, .ns = ns, .index = TexMemo::key_of(view_type(t.type), t.is_depth, t.count > 1), .bank = bank,
                      .stands = nothing ? RunBuf::kNothing : RunBuf::kFixed, .count = (uint16_t)std::min<uint32_t>(t.count, 0xffff)}))
                return no("too many descriptors");
        }
    }
    shape->n = (uint32_t)shape->buf.size();
    if (shape->reads.empty() || shape->reads.size() > RunShape::kMostReads) shape->known = false;
    return shape->n ? shape.release() : no("it needs nothing bound");   // (kept as long as the program: for good)
}

/// The program's, made at its first draw. Null: none, said once
const RunShape* run_shape(const Program& p, RunProg& prog) {
    if (prog.shape || prog.kept.never) return prog.shape;
    const char* why = "";
    if (!(prog.shape = run_shape_make(p, why))) {
        prog.kept.never = true;
        static int told = 0;
        if (told++ < 100) logf("vk: no short way for program %016llx: %s", (unsigned long long)p.key, why);
    }
    return prog.shape;
}

/// Another vertex format or another texture may ask for another of the program's variants: what picks it for the whole way is asked
bool run_other_program(const NvnState& s, const DrawRun& r) {
    return program_for(s, ProgramKind::Graphics, r.types) != r.base;
}
/// A texture another may take the place of: not a depth texture nor one the GPU draws, for which layouts and passes change
bool run_texture_free(const Texture& t) {
    return !t.gpu_written && !(t.aspect & (VK_IMAGE_ASPECT_DEPTH_BIT | VK_IMAGE_ASPECT_STENCIL_BIT));
}
/// Whether all that the handles are worked out from is as it was for the draw before: the words, and the memory they point into
bool run_reads_same(const NvnState& s, DrawRun& r, bool stands) {
    bool same = stands;
    for (size_t i = 0; i < r.shape->reads.size(); i++) {
        const RunRead& w = r.shape->reads[i];
        auto& was = r.reads[i];
        if (w.bank >= 3) {
            const nvn_p_bind_buf& u = s.ubo[w.ns][w.bank - 3];
            if (stands && u.addr == was.from && u.size == was.from_size) continue;
            was.from = u.addr, was.from_size = u.size;
        }
        const uint32_t word = bank_word(s, *w.st, w.bank, w.offset);
        same &= word == was.word, was.word = word;
    }
    return same;
}
/// A table's handles, as build_descriptors has them: the game's own entries, and nothing past them
void run_table(const NvnState& s, const Program& p, const RunBuf& b, uint32_t* out) {
    const uint32_t live = handle_table_live_count(s, *b.st, b.tex->handle_program, b.count, p.key);
    draw_handles(s, *b.st, b.tex->handle_program, live, out);
    std::fill(out + live, out + b.count, 0u);
}
/// The next draw's textures, over the ones pushed for the draw before (packed). 0: the same, 1: some changed, -1: only the whole way can say
int run_textures(const NvnState& s, const DrawArgs& d, DrawRun& r, bool stands, uint8_t* packed) {
    int changed = 0;
    bool words = false;
    TexMemoSeen seen{};
    const bool computed_stand = r.computed && run_reads_same(s, r, stands);
    for (uint64_t left = r.shape->textures; left; left &= left - 1) {
        const uint32_t i = (uint32_t)__builtin_ctzll(left);
        RunBuf& b = r.buf[i];
        if (b.bank == 2) {
            if (s.tex_gen[b.ns] == r.tex_gen[b.ns]) continue;
        } else if (b.bank) {
            const nvn_p_bind_buf& u = s.ubo[b.ns][b.bank - 3];
            if (stands && u.addr == b.from && u.size == b.from_size) continue;
            b.from = u.addr, b.from_size = u.size;
        } else if (computed_stand && b.tex->handle_program != ~0U) {
            continue;
        }
        if (b.count > 1) {
            uint32_t now[RunShape::kMostSlots];
            run_table(s, *r.p, b, now);
            if (std::memcmp(now, r.table, b.count * sizeof *now)) return -1;
            continue;
        }
        const uint32_t handle = handle_of(s, *b.st, *b.tex, 0);
        if (handle == (uint32_t)b.size) continue;
        words = true;
        if (b.stands == RunBuf::kNothing) {   // (nothing is bound for it, but the program was picked by what it says)
            b.size = handle;
            continue;
        }
        if (!handle || b.stands != RunBuf::kAny) return -1;
        if (!changed) seen = tex_memo_seen(), draw_is_character = character_draw(s, d);   // (as draw() has it for a texture's touch)
        upload_defer_ok = !draw_is_character;
        const TexMemo::Entry* const e = tex_memo_find(tex_memos(), handle, b.index, seen);
        upload_defer_ok = false;
        if (!e || !run_texture_free(*e->tex)) return -1;
        const VkDescriptorImageInfo img{e->sampler, e->view, VK_IMAGE_LAYOUT_GENERAL};
        if (draw_lean::image_unbindable(img, dev.null_descriptor)) return -1;
        static_assert(sizeof img == 24 && offsetof(VkDescriptorImageInfo, imageLayout) == 16);
        std::memcpy(packed + b.slot * 24, &img, 20);
        tex_memos().hits++, b.size = handle, changed = 1;
    }
    if (words && !r.base->answers.empty() && run_other_program(s, r)) return -1;
    if (changed && (registrations_generation() != r.registered || texture_destroy_generation() != r.destroyed || sampler_registrations_generation() != r.samplers))
        return -1;   // (a texture brought up to date took another one's place)
    std::memcpy(r.tex_gen, s.tex_gen, sizeof r.tex_gen);
    return changed;
}
/// What the whole way binds for a handle that names no texture
bool run_names_nothing(const Shader::TextureDescriptor& t, const VkDescriptorImageInfo& img) {
    const int vt = (int)view_type(t.type);
    return img.imageView && img.imageView == (t.is_depth ? dummies.depth_view[vt] : dummies.view[vt]);
}
/// (RUN5) The program's textures as the whole way has just bound them
void run_table_keep(const NvnState& s, const Program& p, RunProg& prog) {
    const RunShape& shape = *prog.shape;
    const Pushed& pd = pushed()[0];
    if (pd.layout != p.layout || pd.packed_n != shape.bytes()) return;
    RunTable*& t = prog.table;
    const uint64_t registered = registrations_generation(), destroyed = texture_destroy_generation(), samplers = sampler_registrations_generation();
    if (t && !prog.table_old && t->registered == registered && t->destroyed == destroyed && t->samplers == samplers) return;
    if (!t) t = new RunTable;
    for (uint64_t left = shape.textures; left; left &= left - 1) {
        const RunBuf& b = shape.buf[__builtin_ctzll(left)];
        if (b.count > 1) run_table(s, p, b, t->handles + b.slot);
        else t->handles[b.slot] = handle_of(s, *b.st, *b.tex, 0);
    }
    std::memcpy(t->bound, pd.packed, shape.bytes());
    t->registered = registered, t->destroyed = destroyed, t->samplers = samplers, prog.table_old = false;
}
/// (RUN5) Every texture of a draw that follows none of its program, as build_descriptors has them. False: only the whole way can bind them, for why
bool run_textures_all(const NvnState& s, const DrawArgs& d, DrawRun& r, RunProg& prog, const Targets& at, uint8_t* packed, RunStartWhy& why) {
    const TexMemoSeen seen = tex_memo_seen();
    r.registered = registrations_generation(), r.destroyed = texture_destroy_generation(), r.samplers = sampler_registrations_generation(), r.epoch = seen.epoch;
    TexMemo& memo = tex_memos();
    why = kStartTexture;
    draw_is_character = character_draw(s, d);   // (as draw() has it for a texture's touch)
    if (r.computed) run_reads_same(s, r, false);
    const auto put = [&](uint32_t slot, const VkDescriptorImageInfo& img) {
        if (draw_lean::image_unbindable(img, dev.null_descriptor)) return false;
        return std::memcpy(packed + slot * 24, &img, 20), true;
    };
    const auto nothing = [](const Shader::TextureDescriptor& t) {
        const int vt = (int)view_type(t.type);
        return VkDescriptorImageInfo{sampler_for(0, t.is_depth, false), t.is_depth ? dummies.depth_view[vt] : dummies.view[vt], VK_IMAGE_LAYOUT_GENERAL};
    };
    const auto find = [&](uint32_t handle, uint8_t key) -> const TexMemo::Entry* {
        upload_defer_ok = !draw_is_character;
        const TexMemo::Entry* const e = tex_memo_find(memo, handle, key, seen);
        upload_defer_ok = false;
        if (!e) return nullptr;
        memo.hits++;
        if (const Texture* const t = e->tex; t->gpu_written) {   // (draw_hazards: such a draw may need a pass of its own)
            bool of_pass = at.depth == t;
            for (int i = 0; i < at.n; i++) of_pass |= at.color[i] == t;
            if (of_pass) return why = kStartTarget, nullptr;
        }
        return e;
    };
    const RunTable* const was = prog.table;
    const bool known = was && was->registered == r.registered && was->destroyed == r.destroyed && was->samplers == r.samplers;
    for (uint64_t left = r.shape->textures; left; left &= left - 1) {   // (the memo's places first: each was a wait on memory of its own)
        RunBuf& b = r.buf[__builtin_ctzll(left)];
        if (b.count > 1) continue;
        b.size = handle_of(s, *b.st, *b.tex, 0);
        if (b.size) memo.fetch((uint32_t)b.size);
    }
    for (uint64_t left = r.shape->textures; left; left &= left - 1) {
        RunBuf& b = r.buf[__builtin_ctzll(left)];
        if (b.bank >= 3) b.from = s.ubo[b.ns][b.bank - 3].addr, b.from_size = s.ubo[b.ns][b.bank - 3].size;
        if (b.count > 1) {
            run_table(s, *r.p, b, r.table);
            for (uint32_t k = 0; k < b.count; k++) {
                const uint32_t handle = r.table[k];
                if (k && handle == r.table[k - 1]) {
                    std::memcpy(packed + (b.slot + k) * 24, packed + (b.slot + k - 1) * 24, 24);
                } else if (!handle) {
                    if (!put(b.slot + k, nothing(*b.tex))) return false;
                } else if (const TexMemo::Entry* const e = find(handle, b.index)) {
                    if (!put(b.slot + k, {e->sampler, e->view, VK_IMAGE_LAYOUT_GENERAL})) return false;
                } else if (why == kStartTexture && known && was->handles[b.slot + k] == handle) {
                    std::memcpy(packed + (b.slot + k) * 24, was->bound + (b.slot + k) * 24, 24);
                } else {
                    if (why == kStartTexture) why = kStartEntry;
                    return prog.table_old = true, false;
                }
            }
            continue;
        }
        if (!b.size || b.stands == RunBuf::kNothing) {
            if (!put(b.slot, nothing(*b.tex))) return false;
            continue;
        }
        const TexMemo::Entry* const e = find((uint32_t)b.size, b.index);
        if (!e && why == kStartTexture) {
            VkDescriptorImageInfo its{};
            if (known && was->handles[b.slot] == (uint32_t)b.size) std::memcpy(&its, was->bound + b.slot * 24, sizeof its);
            if (run_names_nothing(*b.tex, its) && put(b.slot, its)) continue;   // (kFixed: another handle ends the run)
            prog.table_old = true;
        }
        if (!e || !put(b.slot, {e->sampler, e->view, VK_IMAGE_LAYOUT_GENERAL})) return false;
        b.stands = run_texture_free(*e->tex) ? RunBuf::kAny : RunBuf::kFixed;
    }
    std::memcpy(r.tex_gen, s.tex_gen, sizeof r.tex_gen);
    why = kStartNew;
    return registrations_generation() == r.registered && texture_destroy_generation() == r.destroyed && sampler_registrations_generation() == r.samplers;
}
/// uniform_range's answer for a buffer the game bound, in its order: the stream's updates to it, a copy where the game writes it, where it lies
VkDescriptorBufferInfo run_uniform(const NvnState& s, const RunBuf& b, const nvn_p_bind_buf& u, uint64_t align) {
    if (!u.addr) return {VK_NULL_HANDLE, 0, VK_WHOLE_SIZE};
    const uint64_t want = std::max<uint64_t>(b.offset ? b.offset : u.size, 16);
    const uint64_t n = std::min<uint64_t>(std::min<uint64_t>(want, u.size ? std::max<uint64_t>(u.size, 16) : want), dev.props.limits.maxUniformBufferRange);
    if (stream_reserve(n, align))
        if (const uint64_t at = ub_overlay(u.addr, n, cur->mapped, stream_alloc, align); at != UINT64_MAX) return {cur->stream, at, n};
    if (g_co_watch && memory_co_touches(u.addr, n))
        if (const BufferRef copy = co_copy(u.addr, n, align)) return {copy.buffer, copy.offset, n};
    {
        const CoHandled co_handled(g_co_watch);
        if (const BufferRef q = gpu_buffer_bind(u.addr, n, false); q && !(q.offset & (align - 1))) return {q.buffer, q.offset, n};
    }
    return uniform_range(s, *b.st, b.index);
}
/// What a storage buffer's address was read from, as it is now: {0, 0}: read it again each time
std::pair<uint64_t, uint64_t> run_storage_from(const NvnState& s, const RunBuf& b) {
    if (b.index == 0) return {s.ssbo_gen[b.ns] + 1, 0};
    if (b.index == 1) return {1, 0};
    if (b.index == 2) return {s.tex_gen[b.ns] + 1, 0};
    return {s.ubo[b.ns][b.index - 3].addr, s.ubo[b.ns][b.index - 3].size};
}
/// build_descriptors' answer for a storage buffer read alone. False: only the whole way can bind it. copied: a variant's that searches what is bound; i: which it is
bool run_storage(const NvnState& s, RunBuf& b, uint64_t salign, VkDescriptorBufferInfo& now, BufferRef& q, draw_runs::Copied* copied, uint32_t i) {
    const uint64_t addr = bank_word(s, *b.st, b.index, b.offset) | (uint64_t)bank_word(s, *b.st, b.index, b.offset + 4) << 32;
    uint64_t size = bank_word(s, *b.st, b.index, b.offset + 8);
    bool bare = false;
    if (b.picked && addr && !(addr & 3) && host->gpu_guest(addr)) {
        const uint64_t end = gpu_pool_end(addr);
        const bool sized = size && !bank_word(s, *b.st, b.index, b.offset + 12) && end > addr && size <= end - addr;
        if (!sized && end > addr) size = std::min<uint64_t>(end - addr, 8ull << 20) & ~3ull, bare = true;
    }
    const uint64_t base = addr & ~(salign - 1), n = std::max<uint64_t>(((size + (addr - base)) + 3) & ~3ull, 16);
    b.addr = addr ? base : 0, b.size = n;
    if (copied) copied->set(i, false);
    if (!addr) return now = {dev.null_descriptor ? VK_NULL_HANDLE : zero_buffer, 0, dev.null_descriptor ? VK_WHOLE_SIZE : 16}, true;
    if (!bare && g_co_watch && memory_co_touches(base, n)) {
        if (b.table && !copied) return false;   // (co_storage: the program's search variant reads the copy)
        if (b.table) copied->set(i, true);
        q = co_copy(base, n, salign);
    }
    if (!q) {
        const CoHandled co_handled(g_co_watch);
        q = gpu_buffer_bind(base, n, false);
    }
    return now = {q.buffer, q.offset, n}, (bool)q;
}
/// The next draw's buffers, as run_textures. table: those its program reads through the page table that changed
int run_buffers(const NvnState& s, DrawRun& r, bool stands, uint8_t* packed, GlobalBufferBinding* table, size_t& table_n) {
    const uint64_t salign = storage_binding_align(), align = std::max<uint64_t>(dev.props.limits.minUniformBufferOffsetAlignment, 16);
    int changed = 0;
    r.copied.look();
    for (uint64_t left = r.shape->buffers; left; left &= left - 1) {
        const uint32_t i = (uint32_t)__builtin_ctzll(left);
        RunBuf& b = r.buf[i];
        VkDescriptorBufferInfo now;
        if (b.what == RunBuf::kStorage) {
            const auto [from, from_size] = run_storage_from(s, b);
            if (stands && from && from == b.from && from_size == b.from_size) continue;
            b.from = from, b.from_size = from_size;
            BufferRef q{};
            if (!run_storage(s, b, salign, now, q, r.shape->search ? &r.copied : nullptr, i)) return -1;
            if (b.table && b.addr && !r.shape->search) table[table_n++] = {b.addr, q};
        } else if (b.index >= 3) {
            const nvn_p_bind_buf& u = s.ubo[b.ns][b.index - 3];
            if (stands && u.addr == b.addr && u.size == b.size) continue;
            b.addr = u.addr, b.size = u.size;
            now = run_uniform(s, b, u, align);
        } else {   // (the driver's banks: made of a stage's storage buffers, or of its textures)
            const uint64_t from = b.index ? s.tex_gen[b.ns] : s.ssbo_gen[b.ns];
            if (from == b.from) continue;
            b.from = from;
            now = uniform_range(s, *b.st, b.index);
        }
        if (std::memcmp(packed + b.slot * 24, &now, 24)) std::memcpy(packed + b.slot * 24, &now, 24), changed = 1;
    }
    return changed;
}
/// Both, and the page table asked. -1: only the whole way will do (counted), and packed is not what is pushed any more
int run_bindings(const NvnState& s, const DrawArgs& d, DrawRun& r, uint8_t* packed) {
    const uint64_t stamp = gpu_bind_stamp(), updates = ub_generation();
    const bool stands = stamp == r.stamp && updates == r.updates;
    GlobalBufferBinding table[RunShape::kMost];
    size_t table_n = 0;
    int changed = 0;
    if (!stands || r.shape->each || s.bind_gen != r.bind_gen) {
        const int textures = r.shape->textures ? run_textures(s, d, r, stands, packed) : 0;
        run_lap(kLapTextures);
        if (textures < 0) return run_no(kRunTexture), -1;
        const int buffers = run_buffers(s, r, stands, packed, table, table_n);
        if (buffers < 0) return run_no(kRunBuffer), -1;
        run_st.textures += textures, changed = textures | buffers;
        r.stamp = gpu_bind_stamp() == stamp ? stamp : ~0ull, r.updates = updates, r.bind_gen = s.bind_gen;
    }
    run_lap(kLapBuffers);
    if (r.shape->search && !r.copied.any()) return run_no(kRunTable), -1;   // (the whole way takes the program itself now)
    if (r.shape->table && !memory_table_stands(table, table_n, r.table_seen)) return run_no(kRunTable), -1;
    run_lap(kLapTable);
    return changed;
}
/// Its vertex streams, over the ones bound (vb): those that changed, [lo, hi)
void run_vertices(const NvnState& s, DrawRun& r, LastVb& vb, uint32_t& lo, uint32_t& hi) {
    const uint64_t stamp = gpu_bind_stamp();
    const bool stands = stamp == r.vb_stamp && r.complete;
    lo = 16, hi = 0;
    if (stands && !std::memcmp(r.vbuf, s.vbuf, sizeof r.vbuf)) return;
    bool complete = true;
    for (uint32_t b = 0; b < 16; b++) {
        const NVNbufferRange& v = s.vbuf[b];
        if (stands && v.address == r.vbuf[b].address && v.size == r.vbuf[b].size) continue;
        VkBuffer buffer = zero_buffer;   // (as draw() has a stream the game has not bound, or one that cannot be)
        VkDeviceSize o = 0, z = 65536, stride = 0;
        if (b != 15 && v.address) {
            const uint64_t size = std::max<uint64_t>(v.size, 1);
            BufferRef q{};
            if (v.size && memory_co_touches(v.address, size)) q = co_copy(v.address, size, 16);
            if (!q) {
                const CoHandled co_handled(g_co_watch && v.size);
                q = gpu_buffer_bind(v.address, size, false);
            }
            if (q) buffer = q.buffer, o = q.offset, z = v.size ? v.size : VK_WHOLE_SIZE, stride = s.vstream[b].stride;
            else complete = false;
        }
        if (vb.b[b] == buffer && vb.o[b] == o && vb.z[b] == z && vb.s[b] == stride) continue;
        vb.b[b] = buffer, vb.o[b] = o, vb.z[b] = z, vb.s[b] = stride;
        lo = std::min(lo, b), hi = b + 1;
    }
    std::memcpy(r.vbuf, s.vbuf, sizeof r.vbuf);
    r.complete = complete, r.vb_stamp = gpu_bind_stamp() == stamp ? stamp : ~0ull;
}
BufferRef run_index(const DrawArgs& d) {
    const uint64_t size = (uint64_t)d.count * (d.itype == 0 ? 1 : d.itype == 1 ? 2 : 4);
    if (memory_co_touches(d.ibuf, size))
        if (const BufferRef copy = co_copy(d.ibuf, size, 16)) return copy;
    const CoHandled co_handled(g_co_watch);
    return gpu_buffer_bind(d.ibuf, size, false);
}

/// (RUN4) The pipeline of the next draw in another state. Null: only the whole way will do
PipeEntry* run_restate(const NvnState& s, DrawRun& r) {
    if (runs_mode() < 4) return nullptr;
    // (what may be another: the polygons' state, the vertices' format and strides; the viewport, scissor, depth range and bias, stencil words, blend colour)
    constexpr size_t kPoly = offsetof(NvnState, poly), kDepth = offsetof(NvnState, ds), kFormat = offsetof(NvnState, vattr), kStrides = offsetof(NvnState, vstream),
                     kRest = offsetof(NvnState, restart), kAt1 = DrawRun::kAt1, kAt2 = DrawRun::kAt2;
    static_assert(kAt1 < kPoly && kPoly < kDepth && kDepth < kFormat && kFormat < kStrides && kStrides < DrawRun::kTo1 && kAt2 < kRest && kRest < DrawRun::kTo2);
    const uint8_t* const now = reinterpret_cast<const uint8_t*>(&s);
    if (std::memcmp(now + kAt1, r.state1, kPoly - kAt1) || std::memcmp(now + kDepth, r.state1 + (kDepth - kAt1), kFormat - kDepth) ||
        std::memcmp(now + kRest, r.state2 + (kRest - kAt2), DrawRun::kTo2 - kRest))
        return nullptr;
    if (std::memcmp(now + kFormat, r.state1 + (kFormat - kAt1), kStrides - kFormat) && run_other_program(s, r)) return nullptr;
    PipeEntry* const pe = graphics_pipeline(*r.p, s, r.at, r.topo, r.types);
    if (!pe->ready.load(std::memory_order_acquire) || !pe->pipeline.load(std::memory_order_acquire)) return nullptr;
    r.vb_stamp = ~0ull;   // (the streams' strides may be others: every one looked at)
    return pe;
}
void run_state_keep(const NvnState& s, DrawRun& r) {
    const uint8_t* const now = reinterpret_cast<const uint8_t*>(&s);
    std::memcpy(r.state1, now + DrawRun::kAt1, sizeof r.state1), std::memcpy(r.state2, now + DrawRun::kAt2, sizeof r.state2);
}
/// (RUN4) and that state on the command buffer: the run's from here on
void run_restated(VkCommandBuffer cmd, const NvnState& s, DrawRun& r, PipeEntry& pe) {
    if (pr_keep()) pe.area.store(pr_area.load(std::memory_order_relaxed), std::memory_order_relaxed);   // (PR1)
    CmdBound& cb = bound();
    const VkPipeline pl = pe.pipeline.load(std::memory_order_acquire);
    if (pl != cb.pipeline) vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pl), cb.pipeline = pl;   // (cb.stores: the program's, the same)
    dynamic_state(cmd, s, r.at, r.topo, false, *r.p);
    run_state_keep(s, r);
    r.entry = &pe, r.pipeline = pl;
    run_st.states++;
}

/// Two bound ranges the same: the same place, or the same bytes: two copies, or a copy and the place in the game's memory it is of (from)
bool run_same_range(VkBuffer a, VkDeviceSize ao, VkDeviceSize az, VkBuffer b, VkDeviceSize bo, VkDeviceSize bz, uint64_t from) {
    if (az != bz) return false;
    if (a == b && ao == bo) return true;
    if (az == VK_WHOLE_SIZE || !a || !b || a == zero_buffer || b == zero_buffer) return false;
    const auto copy = [&](VkBuffer q, VkDeviceSize o) -> const uint8_t* {
        for (const RecordingRes::Stream& st : cur->streams)
            if (st.buffer == q) return o + az <= st.size ? st.mapped + o : nullptr;
        return q == cur->stream && o + az <= cur->size ? cur->mapped + o : nullptr;
    };
    if (!cur) return false;
    const uint8_t *x = copy(a, ao), *y = copy(b, bo);
    if (!x && !y) return false;
    std::vector<uint8_t> there;
    if (!x || !y) {
        there.resize(az);
        if (!from || !memory_read_as_submitted(from, there.data(), az)) return false;
        (x ? y : x) = there.data();
    }
    return !std::memcmp(x, y, az);
}
/// What the short way would have bound for a draw that goes the whole way instead; compared when that is done
struct RunCheck {
    bool armed = false;
    // (nothing below is set but by draw_run_next: every draw has one of these)
    bool textures, restated, tie, indexed, start;
    uint16_t written;          // (start: the targets drawn to so far with it)
    RunKind kind;
    int draws;
    int64_t which_pass;
    const Program* p;
    const RunShape* shape;
    const PipeEntry* entry;
    BufferRef ib;
    VkIndexType itype;
    uint64_t ib_from, ib_size, from[RunShape::kMost], vb_from[16];
    uint8_t packed[Pushed::kPackedMost], push[kPushSize];
    LastVb vb;
    DynState dyn;
    RunCheck() {}
    RunCheck(const RunCheck&) = delete;
    RunCheck& operator=(const RunCheck&) = delete;
    ~RunCheck() { if (armed) [[unlikely]] say("that it is drawn at all", 0); }
    /// The draw went the whole way, with this program and pipeline
    void compare(const Program& whole, const PipeEntry* whole_entry);
private:
    void say(const char* what, uint32_t at);
};
[[gnu::noinline, gnu::cold]] void RunCheck::compare(const Program& whole, const PipeEntry* whole_entry) {
    const Pass& ps = pass();
    const CmdBound& cb = bound();
    const Pushed& pd = pushed()[0];
    const PushedConstants& pc = pushed_constants();
    const char* what = nullptr;
    uint32_t at = 0;
    if (&whole != p) what = "its program";
    else if (!ps.open || st_passes != which_pass || ps.draws != draws + 1) what = "its pass";
    else if (whole_entry != entry) what = "its pipeline";
    else if (!cb.dyn_valid || (!restated && tie == cb.dyn_fast.tie && std::memcmp(&cb.dyn, &dyn, sizeof dyn))) what = "its dynamic state";   // (tie: the scene's camera was taken from this draw)
    else if (start && !ps.resumed && (ps.written != written || ps.sampled_targets)) what = "what it writes";
    else if (!start && p->uses_push && std::memcmp(pc.data, push, sizeof push)) what = "its push constants";
    else if (pd.packed_n != shape->bytes()) what = "how much it has bound";
    else if (indexed && (cb.ib.type != (uint32_t)itype || !run_same_range((VkBuffer)(uintptr_t)cb.ib.buffer, cb.ib.offset, ib_size, ib.buffer, ib.offset, ib_size, ib_from)))
        what = "its indices";
    for (uint32_t i = 0; i < shape->n && !what; i++) {
        const uint8_t *const mine = packed + shape->buf[i].slot * 24, *const its = pd.packed + shape->buf[i].slot * 24;
        if (shape->textures >> i & 1) {   // (a sampler, a view, a layout, and four bytes of nothing)
            for (uint32_t k = 0; k < shape->buf[i].count && !what; k++)
                if (std::memcmp(mine + k * 24, its + k * 24, 20)) what = "a texture", at = i;
            continue;
        }
        VkDescriptorBufferInfo a, b;
        std::memcpy(&a, mine, 24), std::memcpy(&b, its, 24);
        if (!run_same_range(a.buffer, a.offset, a.range, b.buffer, b.offset, b.range, from[i])) what = "a buffer", at = i;
    }
    for (uint32_t i = 0; i < 16 && !what; i++)
        if (vb.s[i] != cb.vb.s[i] || !run_same_range(vb.b[i], vb.o[i], vb.z[i], cb.vb.b[i], cb.vb.o[i], cb.vb.z[i], vb_from[i])) what = "a vertex stream", at = i;
    say(what, at);
}
[[gnu::noinline, gnu::cold]] void RunCheck::say(const char* what, uint32_t at) {
    armed = false;
    draw_runs::Proof& proof = run_st.proof[kind];
    const bool over = proof.checked(!what);
    if (what)
        logf("vk: the short way: after %lld equal draws, one of program %016llx%s%s would have differed in %s (%u of %u)%s%s%s", (long long)proof.equal, (unsigned long long)p->key,
             start ? ", its first," : textures ? " with other textures" : "", restated && !start ? " in another state" : "", what, at, shape->n, over ? ": the third; draws " : "", over ? kRunKindName[kind] : "",
             over ? " go the whole way from here on" : "");
}

/// The rest of what is compared, the same for a draw of a run and for one that begins it
void run_check_arm(const NvnState& s, const DrawArgs& d, const DrawRun& r, RunCheck& check, RunKind kind, const PipeEntry* entry, VkIndexType itype) {
    for (uint32_t i = 0; i < r.shape->n; i++)
        check.from[i] = r.buf[i].what == RunBuf::kStorage || (r.buf[i].what == RunBuf::kUniform && r.buf[i].index >= 3) ? r.buf[i].addr : 0;
    for (uint32_t i = 0; i < 16; i++) check.vb_from[i] = s.vbuf[i].address;
    check.kind = kind, check.p = r.p, check.shape = r.shape, check.entry = entry, check.indexed = d.indexed;
    check.itype = itype, check.ib_from = d.ibuf, check.ib_size = (uint64_t)d.count * (d.itype == 0 ? 1 : d.itype == 1 ? 2 : 4);
    check.armed = true;
}
/// What a run changed, in a set of its own (as bind_descriptors has it for a program of more descriptors than are pushed). False: there is none left
bool run_set_bind(VkCommandBuffer cmd, const DrawRun& r, const uint8_t* packed) {
    const RunShape& shape = *r.shape;
    const VkDescriptorSet set = descriptor_set_take(*r.p);
    if (!set) return false;
    for (int i = 0; i < 3; i++) cur->pool_descs[i] += shape.kinds[i];   // (make_pool's order, and RunBuf::What's)
    rec::update_and_bind_descriptor_set(dev.device, set, r.tpl, cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, r.p->layout, shape.bytes(),
                                        [&](uint8_t* dst) { std::memcpy(dst, packed, shape.bytes()); });
    return true;
}
/// The next draw. True: drawn. False: it goes the whole way, and is compared when check is armed
bool draw_run_next(VkCommandBuffer cmd, const NvnState& s, const DrawArgs& d, DrawRun& r, RunCheck& check) {
    if (run_st.laps.wanted) [[unlikely]] run_st.laps.begin(HYRULE_RDTSC());
    if (s.prog.serial != r.serial || !s.has_prog) return run_no(kRunProgram);
    if (s.rt_serial != r.rt_serial || targets_serial != s.rt_serial || cmd != r.cmd || st_passes != r.pass) return run_no(kRunPass);
    if (d.mesh || d.indirect || d.prim != r.prim || d.count <= 0 || (d.count <= 6 && d.instances <= 1) || (d.indexed && d.itype == 0 && !dev.index_uint8)) return run_no(kRunDraw);
    Pass& ps = pass();
    CmdBound& cb = bound();
    Pushed& pd = pushed()[0];
    const Program& p = *r.p;
    const RunShape& shape = *r.shape;
    if (!ps.open || cb.pipeline != r.pipeline || !cb.dyn_valid || !cb.vb_valid || pd.cmd != cmd || pd.layout != p.layout || pd.packed_n != shape.bytes()) return run_no(kRunPass);
    if (p.uses_push)
        if (const PushedConstants& pc = pushed_constants(); pc.cmd != cmd || pc.epoch != g_push_epoch || pc.layout != p.layout || pc.stages != p.push_stages) return run_no(kRunPass);
    if (shape.textures && (registrations_generation() != r.registered || texture_destroy_generation() != r.destroyed || sampler_registrations_generation() != r.samplers ||
                           texture_epoch() != r.epoch))
        return run_no(kRunRegistered);
    const uint8_t* const state = reinterpret_cast<const uint8_t*>(&s);
    PipeEntry* restate = nullptr;
    if ((std::memcmp(state + DrawRun::kAt1, r.state1, sizeof r.state1) || std::memcmp(state + DrawRun::kAt2, r.state2, sizeof r.state2)) && !(restate = run_restate(s, r)))
        return run_no(kRunState);
    const VkIndexType itype = d.itype == 0 ? VK_INDEX_TYPE_UINT8_EXT : d.itype == 1 ? VK_INDEX_TYPE_UINT16 : VK_INDEX_TYPE_UINT32;
    uint32_t lo, hi;
    if (run_st.proof[r.kind].ask(r.kept->checks)) [[unlikely]] {
        run_st.laps.on = false, run_st.start_last = kStartNone;
        std::memcpy(check.packed, pd.packed, shape.bytes()), check.vb = cb.vb;
        const int64_t textures = run_st.textures;
        if (run_bindings(s, d, r, check.packed) < 0) return false;
        run_vertices(s, r, check.vb, lo, hi);
        if (d.indexed && !(check.ib = run_index(d))) return run_no(kRunBuffer);
        check.start = false, check.textures = run_st.textures != textures, check.restated = restate != nullptr, check.tie = cb.dyn_fast.tie;
        check.draws = ps.draws, check.which_pass = r.pass, check.dyn = cb.dyn;
        std::memcpy(check.push, pushed_constants().data, sizeof check.push);
        run_check_arm(s, d, r, check, r.kind, restate ? restate : r.entry, itype);
        r.kept->checks++, r.kept->begun--;   // (it did not end the run: the next one goes on for it)
        return false;
    }
    run_lap(kLapState);
    const int changed = run_bindings(s, d, r, pd.packed);
    if (changed < 0 || !ps.open || st_passes != r.pass) {   // (what was pushed is not what is noted any more)
        pd.cmd = VK_NULL_HANDLE;
        return changed < 0 ? false : run_no(kRunPass);
    }
    if (changed) {
        if (!shape.large) {
            rec::push_descriptor_set_with_template(cmd, r.tpl, p.layout, 0, shape.bytes(), [&](uint8_t* dst) { std::memcpy(dst, pd.packed, shape.bytes()); });
        } else if (!run_set_bind(cmd, r, pd.packed)) {
            pd.cmd = VK_NULL_HANDLE;
            return run_no(kRunBuffer);
        }
        pd.n = SIZE_MAX;
    }
    cb.desc.valid = false;   // (the draw after the run builds its own)
    run_lap(kLapPush);
    run_vertices(s, r, cb.vb, lo, hi);
    if (lo < hi) {
        vkCmdBindVertexBuffers2(cmd, lo, hi - lo, cb.vb.b + lo, cb.vb.o + lo, cb.vb.z + lo, cb.vb.s + lo);
        cb.vertex_set.on = false;
    }
    run_lap(kLapVertices);
    if (d.indexed) {
        const BufferRef ib = run_index(d);
        if (!ib) return run_no(kRunBuffer);
        bind_index(cmd, ib.buffer, ib.offset, itype);
    }
    run_lap(kLapIndices);
    // (from here on it is drawn, and once)
    bool camera = false;
    if (r.colour && (s.ubo[0][0].addr != r.camera || s.ubo[0][0].size != r.camera_size || r.updates != r.camera_updates)) {
        camera = note_scene_camera(s, r.at);
        r.camera = s.ubo[0][0].addr, r.camera_size = s.ubo[0][0].size, r.camera_updates = r.updates;
    }
    if (restate) run_restated(cmd, s, r, *restate);
    else if (camera) dynamic_state(cmd, s, r.at, r.topo, false, p);   // (the scene is jittered from here on: tie_bias_wanted)
    frame_overlap_op(shape.follows);
    if (r.colour) skin_check(s, p, d, r.at);
    run_lap(kLapSet);
    OccGuard occ(cmd, d);
    if (!r.complete) occ.drop(kOccVertexInput);
    occ.issue();
    if (d.indexed) vkCmdDrawIndexed(cmd, (uint32_t)d.count, (uint32_t)std::max(1, d.instances), 0, d.base_vertex, (uint32_t)d.base_instance);
    else vkCmdDraw(cmd, (uint32_t)d.count, (uint32_t)std::max(1, d.instances), (uint32_t)d.first, (uint32_t)d.base_instance);
    st_draws++, ps.draws++, run_st.drawn[r.kind]++, run_st.all++, r.kept->drawn++;
    run_lap(kLapDraw), run_st.laps.end();
    return true;
}

/// (RUN5) A draw that follows none of its program, in the pass that is open or in one it opens: all of it looked up and bound anew, as the whole way has it, and
/// the draws after it go on from it. True: drawn. False: it goes the whole way, and is compared when check is armed
bool draw_run_start(VkCommandBuffer cmd, NvnState& s, const DrawArgs& d, DrawRun& r, RunCheck& check) {
    run_st.start_last = kStartNone;
    if (runs_mode() < 5 || !runs_on(kRunStart)) return false;
    const auto no = [](RunStartWhy why) { return run_st.start_why[why]++, run_st.start_last = why, false; };
    run_st.laps.on = false;
    VkPrimitiveTopology topo = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
    if (d.mesh || d.indirect || d.prim == NVN_DRAW_PRIMITIVE_QUADS || d.count <= 0 || (d.indexed && d.itype == 0 && !dev.index_uint8) || !s.has_prog || !topology(d.prim, topo))
        return no(kStartKind);
    if (d.count <= 6 && d.instances <= 1) return no(kStartSmall);
    Pass& ps = pass();
    CmdBound& cb = bound();
    Pushed& pd = pushed()[0];
    if (!cb.dyn_valid || !cb.vb_valid || runs_held_now()) return no(kStartPass);
    const Targets at = targets(s);   // (kept for the whole way, if it comes to that)
    if (!at.depth || !at.width || !at.height || at.has_block_images || cubemap_face_skipped(at)) return no(kStartPass);
    uint8_t types[8];
    color_types_of(at, types);
    const Program* const base = program_for(s, ProgramKind::Graphics, types);
    const Program* const cp = base && run_search_on() && run_prog(base).twin ? run_prog(base).twin : base;   // (the one its last draw the whole way took)
    if (!cp || !cp->ready.load(std::memory_order_acquire) || cp->failed || !cp->layout) return no(kStartProgram);
    const Program& p = *cp;
    if (p.key == 0x1a7482c0ec9991eaull || p.key == 0x02ff9920c2571cc2ull) return no(kStartProgram);   // (draw() notes when these are drawn)
    RunProg& prog = run_prog(cp);
    if (prog.kept.never) return no(kStartNever);
    if (!prog.shape) return no(kStartProgram);
    const RunShape& shape = *prog.shape;
    const bool colour = at.n != 0;
    const RunKind kind = run_kind(shape, colour);
    if (!runs_on(kind) || !runs_on(colour ? kRunColour : kRunDepth) || (shape.pointers && !runs_on(kRunFollow))) return no(kStartProgram);
    const RunKind proven = shape.search ? kRunSearch : kRunStart;
    if (!prog.starts.look()) return no(kStartSeldom);
    const auto here = [&] {   // (begin_pass: the pass that is open is its own)
        bool same = ps.open && ps.depth == at.depth_view && ps.n == at.n && ps.width == at.width && ps.height == at.height;
        for (int i = 0; i < at.n && same; i++) same = ps.color[i] == at.color_view[i];
        return same;
    };
    if (ps.sampled_targets && here()) return no(kStartTarget);   // (draw_hazards)
    uint16_t writes = s.ds.dw ? 1u << 8 : 0u;
    for (int i = 0; i < at.n; i++)
        if (at.color[i] && target_write_mask(p, s, i)) writes |= (uint16_t)(1u << i);
    topo = pipeline_topology(p, topo);
    PipeEntry* const pe = graphics_pipeline(p, s, at, topo, types);
    const VkPipeline pl = pe->ready.load(std::memory_order_acquire) ? pe->pipeline.load(std::memory_order_acquire) : VK_NULL_HANDLE;
    const DescTemplate* const dt = desc_template_for(p);
    const VkDescriptorUpdateTemplate tpl = !dt ? VK_NULL_HANDLE : shape.large ? dt->set : dt->push[0];
    if (!pl || !tpl || dt->bytes != shape.bytes()) return no(kStartPipeline);

    std::memcpy(r.buf, shape.buf.data(), shape.n * sizeof(RunBuf));
    r.p = &p, r.base = base, r.shape = &shape, r.computed = shape.known;
    std::memcpy(r.types, types, sizeof r.types);
    alignas(8) uint8_t packed[Pushed::kPackedMost];
    std::memset(packed, 0, shape.bytes());
    const uint64_t stamp = gpu_bind_stamp(), updates = ub_generation();
    RunStartWhy why = kStartTexture;
    if (!run_textures_all(s, d, r, prog, at, packed, why)) return no(why);
    for (uint32_t i = 0; i < shape.n; i++) {
        RunBuf& b = r.buf[i];
        if (b.what != RunBuf::kUniform || b.index >= 3) continue;
        b.from = ~0ull;   // (a driver's bank: run_buffers makes it)
        if (b.index != 1) continue;
        const VkDescriptorBufferInfo own = uniform_range(s, *b.st, 1);   // (the program's own words: one copy a recording)
        std::memcpy(packed + b.slot * 24, &own, 24);
    }
    GlobalBufferBinding table[RunShape::kMost];
    size_t table_n = 0;
    if (run_buffers(s, r, false, packed, table, table_n) < 0) return no(kStartBuffer);
    if (shape.search && !r.copied.any()) return no(kStartTable);   // (the whole way takes the program itself now)
    r.table_seen = ~0ull;
    if (shape.table && !memory_table_stands(table, table_n, r.table_seen)) return no(kStartTable);
    const VkIndexType itype = d.itype == 0 ? VK_INDEX_TYPE_UINT8_EXT : d.itype == 1 ? VK_INDEX_TYPE_UINT16 : VK_INDEX_TYPE_UINT32;
    BufferRef ib{};
    if (d.indexed && !(ib = run_index(d))) return no(kStartBuffer);
    r.vb_stamp = ~0ull;   // (every stream looked at)
    uint32_t lo, hi;
    prog.starts.made++;
    if (run_st.proof[proven].ask(prog.starts.checks)) [[unlikely]] {
        prog.starts.checks++;
        std::memcpy(check.packed, packed, shape.bytes()), check.vb = cb.vb, check.ib = ib;
        run_vertices(s, r, check.vb, lo, hi);
        const bool open = here();
        check.start = check.restated = true, check.textures = check.tie = false;
        check.draws = open ? ps.draws : 0, check.which_pass = open ? st_passes : st_passes + 1, check.written = (uint16_t)(open ? ps.written | writes : writes);
        run_check_arm(s, d, r, check, proven, pe, itype);
        return false;
    }

    // (from here on it is drawn, and once: draw()'s own steps, in its order)
    if (colour) note_scene_camera(s, at);
    begin_pass(cmd, at);
    ps.prog = p.key;
    if (!ps.first_prog) ps.first_prog = p.key;
    ps.written |= writes;
    if (pl != cb.pipeline) vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_GRAPHICS, pl), cb.pipeline = pl;
    cb.stores = writes_memory(p);
    ps.stores |= cb.stores;
    if (pr_keep()) pe->area.store(pr_area.load(std::memory_order_relaxed), std::memory_order_relaxed);   // (PR1)
    if (pd.cmd != cmd || pd.layout != p.layout || pd.packed_n != shape.bytes() || std::memcmp(pd.packed, packed, shape.bytes())) {
        if (!shape.large) {
            rec::push_descriptor_set_with_template(cmd, tpl, p.layout, 0, shape.bytes(), [&](uint8_t* dst) { std::memcpy(dst, packed, shape.bytes()); });
        } else {
            r.tpl = tpl;
            if (!run_set_bind(cmd, r, packed)) return pd.cmd = VK_NULL_HANDLE, no(kStartBuffer);
        }
        std::memcpy(pd.packed, packed, shape.bytes());
        pd.cmd = cmd, pd.layout = p.layout, pd.n = SIZE_MAX, pd.packed_n = shape.bytes();
    }
    cb.desc.valid = false;   // (the next draw the whole way builds its own)
    push_constants(cmd, p, &at);
    dynamic_state(cmd, s, at, topo, false, p);
    run_vertices(s, r, cb.vb, lo, hi);
    if (lo < hi) {
        vkCmdBindVertexBuffers2(cmd, lo, hi - lo, cb.vb.b + lo, cb.vb.o + lo, cb.vb.z + lo, cb.vb.s + lo);
        cb.vertex_set.on = false;
    }
    if (d.indexed) bind_index(cmd, ib.buffer, ib.offset, itype);
    if (colour) skin_check(s, p, d, at);
    OccGuard occ(cmd, d);
    if (!r.complete) occ.drop(kOccVertexInput);
    occ.issue();
    if (d.indexed) vkCmdDrawIndexed(cmd, (uint32_t)d.count, (uint32_t)std::max(1, d.instances), 0, d.base_vertex, (uint32_t)d.base_instance);
    else vkCmdDraw(cmd, (uint32_t)d.count, (uint32_t)std::max(1, d.instances), (uint32_t)d.first, (uint32_t)d.base_instance);
    st_draws++, ps.draws++, run_st.drawn[kRunStart]++, run_st.all++;
    r.kept = &prog.kept, prog.kept.begun++, prog.kept.drawn++;
    r.kind = kind, r.colour = colour, r.entry = pe, r.pipeline = pl, r.tpl = tpl, r.cmd = cmd, r.pass = st_passes, r.prim = d.prim, r.topo = topo;
    r.serial = s.prog.serial, r.rt_serial = s.rt_serial, r.bind_gen = s.bind_gen, r.stamp = gpu_bind_stamp() == stamp ? stamp : ~0ull, r.updates = updates;
    r.camera = s.ubo[0][0].addr, r.camera_size = s.ubo[0][0].size, r.camera_updates = updates;
    r.at = at, r.last = &p, r.last_pass = prog.last_pass = st_passes;
    run_state_keep(s, r);
    return r.on = true;
}

/// A draw went the whole way, and what it left bound is known: whether the ones after it may go the short way
void draw_run_begin(VkCommandBuffer cmd, const NvnState& s, const DrawArgs& d, const Program& p, PipeEntry* entry, VkPipeline pipeline, VkPrimitiveTopology topo, const Targets& at,
                    const uint8_t types[8], bool complete) {
    if (!runs_mode()) return;
    DrawRun& r = run_of_thread();
    const bool second = r.last == &p && r.last_pass == st_passes;
    r.last = &p, r.last_pass = st_passes;
    const bool colour = at.n != 0;
    if (run_st.rest) return;
    RunProg& prog = run_prog(&p);
    run_st.whole[second ? kWholeSame : std::exchange(prog.last_pass, st_passes) == st_passes ? kWholeBack : kWholeFirst]++;
    if (!at.depth || d.prim == NVN_DRAW_PRIMITIVE_QUADS) return void(run_no(kRunUnfit));
    if (!runs_on(colour ? kRunColour : kRunDepth) || (!p.push && (!runs_on(kRunLarge)))) return void(run_no(kRunOff));
    if (runs_mode() >= 5 && !prog.kept.never) {   // (what the program's next first draw goes by: draw_run_start)
        if (const RunShape* const made = run_shape(p, prog); made && (made->tabled >= 0 || prog.table_old)) run_table_keep(s, p, prog);
    }
    if (!prog.kept.begin(second)) return void(second && run_no(prog.kept.never ? kRunNever : kRunSeldom));
    if (!run_shape(p, prog)) return void(run_no(kRunNever));
    const RunShape& shape = *prog.shape;
    const RunKind kind = run_kind(shape, colour);
    if (!runs_on(kind) || (shape.pointers && !runs_on(kRunFollow)) || runs_held_now()) return void(run_no(kRunOff));
    prog.kept.begun++;   // (one that comes to nothing below counts as a run of no draws)
    const CmdBound& cb = bound();
    const Pushed& pd = pushed()[0];
    const DescTemplate* const dt = desc_template_for(p);
    const VkDescriptorUpdateTemplate tpl = !dt ? VK_NULL_HANDLE : shape.large ? dt->set : dt->push[0];
    if (!cb.vb_valid || !cb.dyn_valid || cb.pipeline != pipeline || pd.cmd != cmd || pd.layout != p.layout || !tpl || dt->bytes != shape.bytes() ||
        pd.packed_n != shape.bytes())
        return void(run_no(kRunNotReady));
    std::memcpy(r.buf, shape.buf.data(), shape.n * sizeof(RunBuf));
    r.registered = registrations_generation(), r.destroyed = texture_destroy_generation(), r.samplers = sampler_registrations_generation(), r.epoch = texture_epoch();
    r.p = &p, r.shape = &shape, r.base = shape.search ? prog.base : &p;
    if (!r.base) return void(run_no(kRunNotReady));
    r.copied.begun();
    r.computed = shape.known;
    if (r.computed) run_reads_same(s, r, false);
    const TexMemoSeen seen = tex_memo_seen();
    for (uint32_t i = 0; i < shape.n; i++) {
        RunBuf& b = r.buf[i];
        if (b.what == RunBuf::kUniform) {
            if (b.index >= 3) b.addr = s.ubo[b.ns][b.index - 3].addr, b.size = s.ubo[b.ns][b.index - 3].size;
            else b.from = b.index ? s.tex_gen[b.ns] : s.ssbo_gen[b.ns];
            continue;
        }
        if (b.what == RunBuf::kStorage) continue;   // (from 0: its address, and with it the page table's answer, looked at by the first draw)
        if (b.bank >= 3) b.from = s.ubo[b.ns][b.bank - 3].addr, b.from_size = s.ubo[b.ns][b.bank - 3].size;
        if (b.count > 1) {
            run_table(s, p, b, r.table);
            for (uint32_t k = 0; k < b.count; k++) {
                if (!r.table[k] || (k && r.table[k] == r.table[k - 1])) continue;
                VkDescriptorImageInfo t;
                std::memcpy(&t, pd.packed + (b.slot + k) * 24, sizeof t);
                const TexMemo::Entry* const e = tex_memo_find(tex_memos(), r.table[k], b.index, seen);
                const bool nothing = !e && b.tex->is_depth && t.imageView == dummies.depth_view[(int)view_type(b.tex->type)];   // (a light without a shadow map)
                if (!nothing && (!e || e->view != t.imageView || e->sampler != t.sampler)) return void(run_no(kRunTexture));
            }
            continue;
        }
        const uint32_t handle = handle_of(s, *b.st, *b.tex, 0);
        b.size = handle;
        if (!handle || b.stands == RunBuf::kNothing) continue;   // (no texture there: the same nothing for as long as there is none)
        VkDescriptorImageInfo t;
        std::memcpy(&t, pd.packed + b.slot * 24, sizeof t);
        upload_defer_ok = !draw_is_character;
        const TexMemo::Entry* const e = tex_memo_find(tex_memos(), handle, b.index, seen);
        upload_defer_ok = false;
        if (!e && run_names_nothing(*b.tex, t)) continue;   // (kFixed: another handle ends the run, and so does a texture registered or gone)
        if (!e || e->view != t.imageView || e->sampler != t.sampler) return void(run_no(kRunTexture));   // (a stand-in for one still to come: each draw asks again)
        b.stands = run_texture_free(*e->tex) ? RunBuf::kAny : RunBuf::kFixed;
    }
    r.table_seen = ~0ull;
    if (shape.table && !memory_table_stands(nullptr, 0, r.table_seen)) return void(run_no(kRunTable));
    r.kept = &prog.kept, r.kind = kind, r.colour = colour, r.complete = complete;
    r.entry = entry, r.pipeline = pipeline, r.tpl = tpl, r.cmd = cmd, r.pass = st_passes, r.prim = d.prim, r.topo = topo;
    r.serial = s.prog.serial, r.rt_serial = s.rt_serial, r.bind_gen = s.bind_gen, r.stamp = gpu_bind_stamp(), r.updates = ub_generation();
    r.vb_stamp = cb.vertex_set.on ? cb.vertex_set.stamp : ~0ull;
    r.camera = s.ubo[0][0].addr, r.camera_size = s.ubo[0][0].size, r.camera_updates = r.updates;
    r.at = at;
    std::memcpy(r.types, types, sizeof r.types), std::memcpy(r.tex_gen, s.tex_gen, sizeof r.tex_gen), std::memcpy(r.vbuf, s.vbuf, sizeof r.vbuf);
    run_state_keep(s, r);
    r.on = true;
}

} // namespace

/// (RX_VK_RUNS=6) A draw of a program that reads the page table went the whole way: which of its variants that took
void run_search_note(const Program& base, const Program& took) {
    if (runs_mode() <= kRunSearch) return;
    if (&took == &base) return void(run_prog(&base).twin = nullptr);
    run_prog(&base).twin = &took, run_prog(&took).base = &base;
}
/// (RX_VK_RUNS_TIME) A draw of p went the whole way, for the reason draw_run_start gave. One it did not look at (Starts) keeps the reason of the last it did
void run_whole_note(const Program& p) {
    if (!run_st.whole_laps.wanted) return;
    auto& of = run_prog(&p).whole;
    of.n++;
    if (run_st.start_last == kStartSeldom) of.seldom++;
    else if (run_st.start_last != kStartNone || of.why == kStartNone) of.why = run_st.start_last;
    if (const uint64_t took = run_st.whole_laps.took()) of.timed++, of.ticks += took;
}
/// The programs whose draws the whole way take the longest, since the last time
void run_whole_report(double frames, double ns_a_tick) {
    struct Of { const RunProg* r; double ms; };
    static std::vector<Of> of;
    of.clear();
    double all = 0;
    run_prog_each([&](RunProg& r) {
        if (!r.whole.n) return;
        const double ms = r.whole.timed ? (double)r.whole.ticks / (double)r.whole.timed * ns_a_tick * (double)r.whole.n / frames / 1e6 : 0;
        of.push_back({&r, ms}), all += ms;
    });
    std::sort(of.begin(), of.end(), [](const Of& a, const Of& b) { return a.ms > b.ms; });
    logf("vk: draws the whole way by program: %zu programs, %.2f ms a frame (RX_VK_RUNS_TIME)", of.size(), all);
    for (size_t i = 0; i < of.size() && i < 24; i++) {
        const auto& w = of[i].r->whole;
        logf("vk: the whole way %2zu. %016llx%s: %.1f a frame, %.1f us each, %.2f ms: %s%s (%.1f of them not looked at)", i + 1, (unsigned long long)of[i].r->p->key,
             of[i].r->p->search_twin ? " searching" : "", (double)w.n / frames, w.timed ? (double)w.ticks / (double)w.timed * ns_a_tick / 1e3 : 0.0, of[i].ms, kRunStartWhyName[w.why],
             of[i].r->kept.never ? ", and none binds it" : "", (double)w.seldom / frames);
    }
    run_prog_each([](RunProg& r) { r.whole = {.why = r.whole.why}; });
}
/// A draw the whole way of a kind no run begins with (a stand-in of its program, or one that reads one of the pass's targets, or a mesh one)
void draw_run_not() {
    if (runs_mode() && !run_st.rest) run_st.whole[kWholeKind]++;
}
/// (vk_draw.h) A present is recorded: busy_ns, the renderer's time so far, for the trial's turns
void draw_runs_frame(int64_t busy_ns) {
    static const int trial = runs_mode() && env_on("RX_VK_RUNS_TRIAL") ? std::clamp(atoi(getenv("RX_VK_RUNS_TRIAL")), 1, 2) : 0;
    if (!trial) return;
    static int64_t busy_was = 0, time_was = 0, draws_was = 0, short_was = 0;
    const int64_t now = prof_now();
    if (time_was && trial == 1) run_st.trial.frame(busy_ns - busy_was, now - time_was, st_draws - draws_was, run_st.all - short_was);
    if (time_was && trial == 2) run_st.trials.frame(busy_ns - busy_was, now - time_was, st_draws - draws_was, run_st.all - short_was);
    busy_was = busy_ns, time_was = now, draws_was = st_draws, short_was = run_st.all;
    if (trial == 1) run_st.rest = !run_st.trial.on();
    else run_st.resting = run_st.trials.on() ? 0 : kRunTrialParts[run_st.trials.part()];
    motion_thread_now = part_on(kPartNotes), motion_still_now = part_on(kPartStill), present_async_now = part_on(kPartPresent);
}
/// With the frame statistics: how many went the short way, what the comparisons found, and why the others did not
void draw_runs_report(double frames) {
    if (!runs_mode()) return;
    int64_t compared = 0, equal = 0, differed = 0;
    for (const draw_runs::Proof& p : run_st.proof) compared += p.compared, equal += p.equal, differed += p.differed;
    logf("vk: draws the short way, a frame: %.0f with a depth target alone, %.0f with a colour target, %.0f of programs that follow pointers, %.0f of many descriptors, %.0f that began a run, %.0f of variants that search; %.0f times another "
         "texture, %.0f another state. Compared with the whole way so far: %lld, equal %lld, not %lld (RX_VK_RUNS)", run_st.drawn[0] / frames, run_st.drawn[1] / frames, run_st.drawn[2] / frames, run_st.drawn[3] / frames,
         run_st.drawn[kRunStart] / frames, run_st.drawn[kRunSearch] / frames,
         run_st.textures / frames, run_st.states / frames, (long long)compared, (long long)equal, (long long)differed);
    char line[500];
    int at = snprintf(line, sizeof line, "vk: a run of the short way ended, or none began, a frame:");
    for (int w = 0; w < kRunWhys; w++)
        if (run_st.why[w] && at < (int)sizeof line) at += snprintf(line + at, sizeof line - (size_t)at, " %s %.0f;", kRunWhyName[w], run_st.why[w] / frames);
    logf("%s", line);
    at = snprintf(line, sizeof line, "vk: draws the whole way while the short one was on, a frame:");
    for (int w = 0; w < kWholes; w++) at += snprintf(line + at, sizeof line - (size_t)at, " %s %.0f;", kRunWholeName[w], run_st.whole[w] / frames);
    logf("%s", line);
    std::fill(std::begin(run_st.whole), std::end(run_st.whole), 0);
    if (runs_mode() >= 5) {
        at = snprintf(line, sizeof line, "vk: a draw that follows none of its program began no run by itself, a frame:");
        for (int w = 0; w < kStartWhys; w++)
            if (run_st.start_why[w] && at < (int)sizeof line) at += snprintf(line + at, sizeof line - (size_t)at, " %s %.0f;", kRunStartWhyName[w], run_st.start_why[w] / frames);
        logf("%s", line);
        std::fill(std::begin(run_st.start_why), std::end(run_st.start_why), 0);
    }
    if (const MotionNotes* const q = motion_queue.load(std::memory_order_acquire)) {
        motion_notes_finish();   // (what is counted with a note is still then)
        static MotionNotes::Counts was{};
        const MotionNotes::Counts now = q->counts();
        logf("vk: what may move, for the upscaler, a frame: %.0f draws left to its thread, %.0f of them taken back by the renderer (the ring full %.1f times); of the rigid ones %.0f stood still, "
             "%.0f noted (RX_VK_MOTION_THREAD)", (double)(now.put - was.put) / frames, (double)(now.taken_back - was.taken_back) / frames, (double)(now.full - was.full) / frames,
             (double)motion_still.counts.still / frames, (double)motion_still.counts.noted / frames);
        was = now, motion_still.counts = {};
    }
    auto& laps = run_st.laps;
    static uint64_t ticks_was = 0;
    static int64_t ns_was = 0;
    const uint64_t ticks = HYRULE_RDTSC();
    const uint64_t clock = HYRULE_RDTSC() - ticks;
    const int64_t ns = prof_now();
    const auto say = [&](const char* what, const auto& of, const char* const* names, int sections) {
        if (!of.n || !ticks_was || ns <= ns_was) return;
        const double per = (double)(ns - ns_was) / (double)(ticks - ticks_was) / (double)of.n;   // (ns a tick, a draw)
        double all = 0;
        for (const uint64_t t : of.ticks) all += (double)t * per;
        char text[900];
        int n = snprintf(text, sizeof text, "vk: %s takes %.0f ns (%lld timed, one in 16; reading the clock %.0f of each part):", what, all, (long long)of.n, (double)clock * per * (double)of.n);
        for (int i = 0; i < sections && n < (int)sizeof text; i++) n += snprintf(text + n, sizeof text - (size_t)n, " %s %.0f;", names[i], (double)of.ticks[i] * per);
        logf("%s", text);
    };
    say("a draw the short way", laps, kRunLapName, kLaps);
    say("a draw the whole way", run_st.whole_laps, kWholeLapName, kWholeLaps);
    say("a draw the whole way that opens a pass", run_st.whole_opens, kWholeLapName, kWholeLaps);
    if (static double since = 0; run_st.whole_laps.wanted && ticks_was && ns > ns_was && (since += frames) >= 1000)
        run_whole_report(std::exchange(since, 0.0), (double)(ns - ns_was) / (double)(ticks - ticks_was));
    static const bool time_wanted = env_on("RX_VK_RUNS_TIME");
    ticks_was = ticks, ns_was = ns, laps = {}, laps.wanted = time_wanted, run_st.whole_laps = {}, run_st.whole_laps.wanted = time_wanted, run_st.whole_opens = {};
    std::fill(std::begin(run_st.drawn), std::end(run_st.drawn), 0), std::fill(std::begin(run_st.why), std::end(run_st.why), 0);
    run_st.textures = run_st.states = 0;
    run_st.trial.report([](const char* l) { logf("%s", l); });
    run_st.trials.report(kRunTrialName, [](const char* l) { logf("%s", l); });
}
