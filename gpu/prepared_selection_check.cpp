// Host-only coverage check using the production shader matcher and cache reader.
#define main offline_frontend_main
#include "offline_program_bank.cpp"
#undef main
#include "vk/prepared_driver_cache.h"
#include "vk/global_table_eligibility.h"
#include <charconv>
#include <optional>
#include <set>
#include <numeric>
#include <tuple>

namespace mkwvk {
void programs_load_wait(uint64_t) {}
int64_t prof_ns[PROF_COUNT]{};
}

namespace {
using namespace mkwvk;
using Answers = std::vector<Program::Answer>;
using Variants = std::vector<std::unique_ptr<Program>>;
constexpr uint64_t search_mask = 0x6770736561726368ull;
constexpr int texture_targets[]{
    NVN_TEXTURE_TARGET_1D, NVN_TEXTURE_TARGET_1D_ARRAY, NVN_TEXTURE_TARGET_2D,
    NVN_TEXTURE_TARGET_2D_ARRAY, NVN_TEXTURE_TARGET_3D, NVN_TEXTURE_TARGET_CUBEMAP,
    NVN_TEXTURE_TARGET_CUBEMAP_ARRAY, NVN_TEXTURE_TARGET_BUFFER, NVN_TEXTURE_TARGET_RECTANGLE,
};

const char* matching_policy() {
    const char* capture=getenv("RX_VK_CAPTURE");
    const bool strict=env_on("RX_VK_HANDLES_LIVE") || env_on("RX_VK_REGISTER_AT_ONCE") || (capture && atoi(capture)==0);
    return strict ? "ps5-strict-capture-off-v1" : "ps5-canonical-v1";
}

template<class T>
bool read_rows(const std::filesystem::path& path, const char* magic, std::vector<T>& rows) {
    std::ifstream input(path, std::ios::binary);
    char header[8]{};
    uint64_t count = 0;
    if (!input.read(header, sizeof header) || std::memcmp(header, magic, sizeof header) ||
        !input.read(reinterpret_cast<char*>(&count), sizeof count) || !count || count > 1000000)
        return false;
    rows.resize(count);
    return bool(input.read(reinterpret_cast<char*>(rows.data()), rows.size() * sizeof(T))) &&
           input.peek() == EOF && input.eof();
}

struct KnownRow {
    uint64_t key, variant;
    OfflineStateRequest request;
};
static_assert(sizeof(KnownRow) == sizeof(OfflineStateRequest) + 16);

bool mapping_order(const std::vector<OfflineStateRequest>& requests,const std::vector<KnownRow>& known,
                   std::vector<size_t>& index) {
    if (known.size()!=requests.size()) return false;
    std::vector<size_t> captured(requests.size()), mapped(known.size());
    std::iota(captured.begin(),captured.end(),0);
    std::iota(mapped.begin(),mapped.end(),0);
    const auto compare=[](const OfflineStateRequest& a,const OfflineStateRequest& b) {
        return std::memcmp(&a,&b,sizeof a);
    };
    std::stable_sort(captured.begin(),captured.end(),[&](size_t a,size_t b){return compare(requests[a],requests[b])<0;});
    std::stable_sort(mapped.begin(),mapped.end(),[&](size_t a,size_t b){return compare(known[a].request,known[b].request)<0;});
    index.resize(captured.size());
    for (size_t n=0;n<captured.size();++n) {
        if (compare(requests[captured[n]],known[mapped[n]].request)) return false;
        index[captured[n]]=mapped[n];
    }
    return true;
}

struct RunRoot {
    std::filesystem::path path;
    RunRoot() {
        std::string pattern = (std::filesystem::temp_directory_path() / "prepared-selection-XXXXXX").string();
        if (mkdtemp(pattern.data())) path = pattern;
    }
    ~RunRoot() {
        std::error_code error;
        if (!path.empty()) std::filesystem::remove_all(path, error);
    }
};

struct Report {
    bool programs_only=false;
    bool diagnostic=false;
    bool map_only=false;
    size_t states_expected=0, states_checked=0, seed_expected=0, seed_checked=0;
    size_t maps_expected=0, maps_checked=0, variants_expected=0, variants_checked=0;
    size_t capture_unresolved=0, capture_match_failures=0;
    size_t recipe_expected=0, recipe_checked=0, captured_expected=0, captured_checked=0;
    size_t records_checked=0, compute_checked=0, substituted_checked=0, driver_checked=0, search_checked=0, failed=0;
    size_t search_records_checked=0, compute_search_expected=0, compute_search_checked=0;

    void issue(const char* scope, size_t row, uint64_t key, uint64_t variant, const char* reason) const {
        fprintf(stderr, "{\"scope\":\"%s\",\"row\":%zu,\"key\":\"%016llx\",\"variant\":\"%016llx\",\"reason\":\"%s\"}\n",
                scope, row, (unsigned long long)key, (unsigned long long)variant, reason);
    }

    void error(const char* scope, size_t row, uint64_t key, uint64_t variant, const char* reason) {
        ++failed;
        issue(scope,row,key,variant,reason);
    }

    int finish() const {
        const bool complete = !diagnostic && !failed && seed_expected && seed_checked == seed_expected &&
            compute_search_checked == compute_search_expected &&
            (map_only ? maps_expected && maps_checked==maps_expected && variants_expected && variants_checked==variants_expected
                      : states_expected && states_checked==states_expected);
        const char* scope=map_only?(programs_only?"map-programs":"map"):(programs_only?"programs":"all");
        printf("{\"schema\":2,\"scope\":\"%s\",\"cache_stamp\":\"%016llx\",\"translator_stamp\":\"%016llx\","
               "\"matching_policy\":\"%s\",\"states_expected\":%zu,\"states_checked\":%zu,"
               "\"maps_expected\":%zu,\"maps_checked\":%zu,\"variants_expected\":%zu,\"variants_checked\":%zu,"
               "\"capture_unresolved\":%zu,\"capture_match_failures\":%zu,"
               "\"recipe_expected\":%zu,\"recipe_checked\":%zu,\"captured_expected\":%zu,\"captured_checked\":%zu,"
               "\"seed_expected\":%zu,\"seed_checked\":%zu,\"records_checked\":%zu,"
               "\"compute_checked\":%zu,\"substituted_checked\":%zu,\"driver_checked\":%zu,\"search_checked\":%zu,"
               "\"search_records_checked\":%zu,\"compute_search_expected\":%zu,\"compute_search_checked\":%zu,"
               "\"failed\":%zu,\"complete\":%s}\n",
               diagnostic?"diagnostic":scope, (unsigned long long)program_cache_stamp(), (unsigned long long)HYRULE_SHADER_STAMP,
               matching_policy(), states_expected, states_checked, maps_expected, maps_checked, variants_expected, variants_checked,
               capture_unresolved,capture_match_failures,recipe_expected, recipe_checked, captured_expected, captured_checked,
               seed_expected, seed_checked, records_checked, compute_checked, substituted_checked, driver_checked, search_checked,
               search_records_checked, compute_search_expected, compute_search_checked, failed, complete?"true":"false");
        return complete || (diagnostic && !failed) ? 0 : 7;
    }
};

Answers captured_answers(const OfflineStateRequest& request) {
    Answers answers;
    for (size_t n = 0; n < request.nanswers; ++n) {
        const uint32_t word = request.answers[n];
        answers.push_back({uint16_t(word >> 28), uint16_t(word >> 12 & 65535),
                           uint8_t(word & 255), bool(word >> 8 & 1)});
    }
    return answers;
}

struct ReplayWords {
    uint32_t next=0x1001;
    int rotation=0;
    bool mixed=false;
    std::map<uint64_t,uint64_t> pointers;
    uint32_t value() {
        const uint32_t id=next++;
        return std::rotl(mixed?id*0x9e3779b9u:id,rotation);
    }
};

uint32_t bank2_offset(uint32_t offset) {
    // Both texture ranges in driver_bank_word read the same NVN texture slots.
    if (!(offset & 7) && offset>=0x20 && offset<0x120) return 0x168+offset-0x20;
    return offset;
}

nvn_p_bind_buf* c0_storage(NvnState& state,int stage,uint32_t offset) {
    constexpr uint32_t tables[]{0x110,0x510,0x410,0x210,0x310,0,0x670,0x770};
    if (stage<0 || stage>=kNvnStages) return nullptr;
    uint32_t count=16;
    const uint32_t table=stage==5 ? compute_ssbo_table(state,&count,nullptr) : tables[stage];
    if (!table || offset<table || offset-table>=16*std::min(count,16u)) return nullptr;
    auto& storage=state.ssbo[stage][(offset-table)/16];
    if (!storage.addr) {
        storage.addr=0x20000000000ull+((uint64_t(stage)*16+(offset-table)/16)<<32)+0x10000;
        storage.size=UINT32_MAX;
    }
    return &storage;
}

uint64_t ubo_address(NvnState& state,int stage,uint32_t bank) {
    auto& buffer=state.ubo[stage][bank-3];
    buffer.addr=0x100000000ull*(1+uint64_t(stage)*16+bank-3);
    buffer.size=0;
    return buffer.addr;
}

void ensure_word(NvnState& state, int stage, uint32_t bank, uint32_t offset, ReplayWords& tokens) {
    if (stage < 0 || stage >= kNvnStages || offset & 3) return;
    const auto assign = [&](auto& slot) { if (!slot) slot=tokens.value(); };
    if (bank==0) {
        if (c0_storage(state,stage,offset) || stage!=5) return;
        uint32_t count=0,end=0,tex=0,img=0;
        const uint32_t ssbo=compute_ssbo_table(state,&count,&end);
        if (seed_cs_control && offset<ssbo) {
            const uint32_t ubo=ssbo-16*seed_cs_control[0xb1];
            if (offset>=ubo && (offset-ubo)/16<16) ubo_address(state,stage,3+(offset-ubo)/16);
            return;
        }
        cs_slot_counts(state,&tex,&img);
        const uint32_t texture=ssbo+16*count,image=texture+8*tex;
        if (!(offset&7) && offset>=texture && offset<end) {
            if (offset<image) assign(state.tex[stage][std::min((offset-texture)/8,127u)]);
            else assign(state.img[stage][std::min((offset-image)/8,31u)]);
        }
    }
    else if (bank == 2 && !(offset & 7) && offset < 0xa00) {
        offset=bank2_offset(offset);
        if (offset >= 0x568 && offset < 0x568+8*128) assign(state.samp[stage][(offset-0x568)/8]);
        else if (offset >= 0x168 && offset < 0x168+8*128) assign(state.tex[stage][(offset-0x168)/8]);
        else if (offset >= 0x120 && offset < 0x120+8*9) assign(state.img[stage][(offset-0x120)/8]);
    } else if (bank >= 3 && bank < 19) {
        const uint64_t address=ubo_address(state,stage,bank)+offset;
        if (!offline_replay::uniform_words.contains(address)) offline_replay::uniform_words.emplace(address,tokens.value());
    }
}

uint32_t ensure_storage_word(NvnState& state,const Stage& stage,uint32_t binding,uint32_t offset,ReplayWords& tokens) {
    if (binding>=stage.info.storage_buffers_descriptors.size() || stage.nvn_stage<0 || stage.nvn_stage>=kNvnStages) return 0;
    const auto& d=stage.info.storage_buffers_descriptors[binding];
    if (d.cbuf_index==0 && !(d.cbuf_offset&15)) c0_storage(state,stage.nvn_stage,d.cbuf_offset);
    if (d.cbuf_index>=3 && d.cbuf_index<19 && !(d.cbuf_offset&3) && d.cbuf_offset<=UINT32_MAX-4) {
        const uint64_t cell=ubo_address(state,stage.nvn_stage,d.cbuf_index)+d.cbuf_offset;
        // The layout names a pointer pair in a bound UBO. Give the pair a disjoint synthetic address.
        const uint64_t address=tokens.pointers.try_emplace(cell,0x4000000000000000ull+(uint64_t(tokens.pointers.size())<<32)).first->second;
        auto& words=offline_replay::uniform_words;
        words[cell]=uint32_t(address);words[cell+4]=uint32_t(address>>32);
    }
    const uint64_t base=stage_storage_base(state,stage,binding);
    if (!base || base>UINT64_MAX-offset) return 0;
    const uint64_t address=base+offset;
    auto& words=offline_replay::uniform_words;
    auto [it,inserted]=words.try_emplace(address,0);
    if (inserted) it->second=tokens.value();
    return stage_storage_word(base,offset);
}

void ensure_handle_words(NvnState& state,const Stage& stage,uint32_t program,ReplayWords& tokens) {
    if (program >= stage.info.handle_programs.size()) return;
    // Run the real interpreter to discover input words, including dynamic constant offsets.
    Shader::EvaluateHandleProgram(stage.info.handle_programs[program],
        [&](uint32_t bank,uint32_t offset) {
            ensure_word(state,stage.nvn_stage,bank,offset,tokens);
            return stage_cbuf_word(state,stage,bank,offset);
        }, [&](uint32_t binding,uint32_t offset) { return ensure_storage_word(state,stage,binding,offset,tokens); });
}

using HandleTypes = std::map<uint32_t,uint32_t>;
using HandleExpression = std::vector<uint32_t>;
struct BindingType { uint32_t allowed, texture_slot; };
using BindingTypes = std::map<HandleExpression,BindingType>;
constexpr uint32_t all_types=(1u<<18)-1;

template<class Descriptor>
HandleExpression handle_expression(const Stage& stage,const Descriptor& d) {
    using Shader::HandleOp;
    const auto op=[](HandleOp v){return uint32_t(v);};
    const auto offset=[](uint32_t bank,uint32_t at){return bank==2?bank2_offset(at):at;};
    HandleExpression expression{uint32_t(stage.nvn_stage)};
    if (d.count!=1) return {};
    if (d.handle_program==~0u) {
        using Word=std::array<uint32_t,3>;
        Word a{d.cbuf_index,offset(d.cbuf_index,d.cbuf_offset),0};
        Word b{};
        bool secondary=false;
        if constexpr (std::is_same_v<Descriptor,Shader::TextureDescriptor>) {
            secondary=d.has_secondary;
            if (secondary || d.shift_single_word) a[2]=d.shift_left;
            if (secondary) {
                b={d.secondary_cbuf_index,offset(d.secondary_cbuf_index,d.secondary_cbuf_offset),d.secondary_shift_left};
                if (b<a) std::swap(a,b);
            }
        }
        const auto append=[&](const Word& word) {
            expression.insert(expression.end(),{op(HandleOp::Cbuf),word[0],word[1]});
            if (word[2]) expression.insert(expression.end(),{op(HandleOp::Immediate),word[2],op(HandleOp::Shl)});
        };
        append(a);
        if (secondary) { append(b);expression.push_back(op(HandleOp::Or)); }
        return expression;
    }
    if (d.handle_program>=stage.info.handle_programs.size()) return {};
    const auto& words=stage.info.handle_programs[d.handle_program];
    for (size_t i=0;i<words.size();) {
        const auto code=HandleOp(words[i++]);
        if (uint32_t(code)>op(HandleOp::Index)) return {};
        expression.push_back(op(code));
        if (code==HandleOp::Cbuf) {
            if (words.size()-i<2) return {};
            expression.insert(expression.end(),{words[i],offset(words[i],words[i+1])});i+=2;
        } else if (code==HandleOp::Storage) {
            if (i==words.size() || words[i]>=stage.info.storage_buffers_descriptors.size()) return {};
            const auto& d=stage.info.storage_buffers_descriptors[words[i++]];
            expression.insert(expression.end(),{d.cbuf_index,offset(d.cbuf_index,d.cbuf_offset)});
        } else if (code==HandleOp::Immediate || code==HandleOp::CbufDynamic || code==HandleOp::Tee || code==HandleOp::Load) {
            if (i==words.size()) return {};
            expression.push_back(words[i++]);
        }
    }
    return expression;
}

HandleExpression handle_expression(const Program& program,const Program::Answer& a) {
    const auto& stage=program.stages[a.stage];
    return a.image?handle_expression(stage,stage.info.image_descriptors[a.desc]):
                   handle_expression(stage,stage.info.texture_descriptors[a.desc]);
}

uint8_t raw_type(unsigned slot, bool image) {
    return uint8_t((image ? 0u : slot % 9) | (slot >= 9 ? 128u : 0u));
}

uint32_t allowed_types(const Program& reference, const Program::Answer& a) {
    uint32_t result=0;
    for (unsigned slot=0;slot<18;++slot)
        if (canonical_answer(reference,a,raw_type(slot,a.image))==canonical_answer(reference,a,a.type))
            result|=1u<<slot;
    return result;
}

bool replay_bindings(NvnState& state,const Program& reference,const Answers& here,BindingTypes* evidence,int rotation,
                     bool mixed,bool require_bound) {
    offline_replay::clear();
    ReplayWords tokens;tokens.rotation=rotation;tokens.mixed=mixed;
    for (const auto& a : here) {
        const auto& stage = reference.stages[a.stage];
        if (a.image) {
            const auto& d = stage.info.image_descriptors[a.desc];
            if (d.handle_program == ~0u) ensure_word(state,stage.nvn_stage,d.cbuf_index,d.cbuf_offset,tokens);
            else ensure_handle_words(state,stage,d.handle_program,tokens);
        } else {
            const auto& d = stage.info.texture_descriptors[a.desc];
            if (d.handle_program == ~0u) {
                ensure_word(state,stage.nvn_stage,d.cbuf_index,d.cbuf_offset,tokens);
                if (d.has_secondary)
                    ensure_word(state,stage.nvn_stage,d.secondary_cbuf_index,d.secondary_cbuf_offset,tokens);
            } else ensure_handle_words(state,stage,d.handle_program,tokens);
        }
    }

    HandleTypes textures;
    BindingTypes bindings;
    for (const auto& a : here) {
        const uint8_t dimension = a.type & 127;
        if (a.image ? dimension != 0 : dimension >= std::size(texture_targets)) return false;
        const auto& stage = reference.stages[a.stage];
        const uint32_t handle = a.image ? descriptor_handle(state,stage,stage.info.image_descriptors[a.desc])
                                       : descriptor_handle(state,stage,stage.info.texture_descriptors[a.desc]);
        // An answer equal to the shader declaration can be generated with the slot unbound.
        if (!handle) {
            if (require_bound || a.type != declared_answer(reference,a.stage,a.desc,a.image)) return false;
            continue;
        }
        const auto expression=handle_expression(reference,a);
        if (expression.empty()) return false;
        const uint32_t allowed=allowed_types(reference,a);
        const uint32_t slot=handle & 0xfffff;
        auto& captured=bindings.try_emplace(expression,BindingType{all_types,slot}).first->second;
        auto& types=textures.try_emplace(slot,all_types).first->second;
        if (captured.texture_slot!=slot) return false;
        types &= allowed;
        captured.allowed &= allowed;
        if (!types || !captured.allowed) return false;
    }
    for (const auto& [id,types] : textures) {
        const unsigned slot=std::countr_zero(types);
        nvn_tex tex{};
        tex.serial=id;tex.d.width=tex.d.height=4;tex.d.depth=1;
        tex.d.target=texture_targets[slot%9];
        tex.d.format=slot>=9 ? NVN_FORMAT_R32UI : NVN_FORMAT_R32F;
        register_texture_copy(int(id),tex,nullptr);
        offline_replay::registered.push_back(id);
    }
    for (const auto& a : here) {
        const uint32_t handle = answer_handle(state,reference,a);
        if (handle && canonical_answer(reference,a,answer_of(handle,a.image))!=canonical_answer(reference,a,a.type)) return false;
    }
    if (evidence) *evidence=std::move(bindings);
    return true;
}

bool bind_strict(NvnState& state,const Program& reference,const Answers& portable,BindingTypes* evidence=nullptr) {
    const auto here=answers_here(reference,portable);
    if (!answers_fit(reference,here)) return false;
    const auto original=std::make_unique<NvnState>(state);
    // Distinct handles may occupy different bit fields of their source words.
    // Each attempt retains shared word identity and must satisfy the real evaluator.
    for (bool mixed : {false,true}) for (int rotation : {0,16,8,24}) {
        state=*original;
        if (replay_bindings(state,reference,here,evidence,rotation,mixed,true)) return true;
    }
    state=*original;
    return replay_bindings(state,reference,here,evidence,0,false,false);
}

const Program* select(const NvnState& state, const Variants& variants, bool compute, bool mesh, bool fallback) {
    for (const auto& p : variants) {
        if (p->compute != compute || p->mesh != mesh || p->fallback != fallback) continue;
        if (p->failed) return nullptr;
        if (!p->search_twin && still_valid(state,*p)) return p.get();
    }
    return nullptr;
}

const Program* search_twin(const Program& original,const Variants& variants) {
    for (const auto& p : variants)
        if (!p->failed && p->search_twin && p->variant == (original.variant ^ search_mask) &&
            p->fallback == original.fallback && p->mesh == original.mesh && p->compute == original.compute)
            return p.get();
    return nullptr;
}

// The runtime requests a twin by eligibility (global_table_eligibility.h). Graphics programs are held to
// the stricter preparation contract: every one carries its twin.
bool needs_search_twin(const Program& p) {
    return Shader::Backend::SPIRV::graphics_table_loads && !p.substituted_network && (!p.compute || search_twin_reachable(p));
}

// The PS5 consumer (vk_shader.cpp program_search_twin) takes the ready, unfailed search record whose
// variant is the base's XOR kSearchTwinMask; Vulkan then needs its prepared driver record.
bool same_coordinates(const Answers& a,const Answers& b);

template<class Driver>
const char* compute_search_error(const Program& base,const Variants& variants,const Driver& driver) {
    const auto* twin=search_twin(base,variants);
    if (!twin) return "reachable compute program has no search twin";
    if (twin->variant!=(base.variant^kSearchTwinMask) || !twin->compute || twin->stages.size()!=1 ||
        twin->stages[0].vk_stage!=VK_SHADER_STAGE_COMPUTE_BIT || twin->questions!=base.questions ||
        !same_coordinates(twin->answers,base.answers))
        return "compute search twin differs from its base's answers or stage";
    if (!driver(*twin)) return "compute search twin driver cache record unavailable";
    return nullptr;
}

const Program* find_variant(const Variants& variants,uint64_t variant) {
    for (const auto& p : variants)
        if (!p->failed && !p->search_twin && p->variant==variant) return p.get();
    return nullptr;
}

const Program* find_plain(uint64_t key,Variants& variants) {
    // Use the real preparation lookup without loading the bank a second time.
    auto [slot,inserted]=programs.try_emplace(key);
    slot->second.swap(variants);
    const auto* plain=program_find_plain(key);
    slot->second.swap(variants);
    if (inserted) programs.erase(slot);
    return plain;
}

void dump_bindings(size_t row,const char* scope,const Program& program,const Answers& portable) {
    const auto here=answers_here(program,portable);
    if (!answers_fit(program,here)) {
        fprintf(stderr,"binding %zu %s: captured coordinates do not fit layout\n",row,scope);
        return;
    }
    for (const auto& a : here) {
        const auto expression=handle_expression(program,a);
        const auto& stage=program.stages[a.stage];
        const auto handle=a.image?stage.info.image_descriptors[a.desc].handle_program:stage.info.texture_descriptors[a.desc].handle_program;
        fprintf(stderr,"binding %zu %s stage=%u desc=%u image=%u type=%02x %s expr=",row,scope,a.stage,a.desc,a.image,a.type,
                handle==~0u?"direct":"computed");
        for (auto word:expression) fprintf(stderr," %x",word);
        fputc('\n',stderr);
    }
}

const char* verify_bindings(const NvnState& state,const BindingTypes& types,const Program& picked) {
    for (const auto& a : picked.answers) {
        const uint32_t handle=answer_handle(state,picked,a);
        const auto evidence=types.find(handle_expression(picked,a));
        if (!handle || evidence==types.end() || evidence->second.texture_slot!=(handle&0xfffff))
            return "selected descriptor binding is absent from the capture evidence";
        if (evidence->second.allowed & ~allowed_types(picked,a)) return "captured binding does not determine a compatible selected variant";
    }
    return nullptr;
}

struct SeedCheck { size_t row; uint64_t key; bool compute, mesh, fallback; };

uint64_t request_key(const OfflineStateRequest& request) {
    const int stages[]{request.mesh?7:0,1,6};
    Code headers[4];
    const Code* slots[4]{};
    for (size_t n=0;n<4;++n) {
        if (!request.code[n]) continue;
        const auto found=seed.index.find(request.code[n]);
        if (found==seed.index.end()) return 0;
        const auto& stage=seed.stages[found->second];
        auto& code=headers[n];
        if (n==3) {
            code=stage_of_seed(stage);
            if (!request.mesh || !code.ok || !code.header_only) return 0;
        } else {
            if ((int(stage.stage)&7)!=stages[n] || (n==2 && !request.mesh)) return 0;
            code.key=stage.key;
            std::memcpy(code.sph,stage.sph,sizeof code.sph);
        }
        slots[n]=&code;
    }
    if (!slots[0]) return 0;
    return request.mesh ? mesh_key(slots[2],*slots[0],slots[1],slots[3],request.color_types)
                        : graphics_key(*slots[0],slots[1],request.vattr,request.color_types);
}

bool seed_check(size_t row, int inputs, SeedCheck& result) {
    const SeedStage* stages[8]{};
    for (const uint32_t k : seed.programs[row]) {
        if (!seed.stages[k].end) return false;
        stages[seed.stages[k].stage & 7] = &seed.stages[k];
    }
    if (!stages[5] && !stages[7] && !stages[0]) return false;
    result={row,0,bool(stages[5]),false,false};
    uint32_t attributes[16]{};
    if (inputs) {
        if (stages[5] || stages[7]) return true;
        const auto& hdr = *reinterpret_cast<const Shader::ProgramHeader*>(stages[0]->sph);
        const auto reads = [&](size_t attr) {
            const auto used = hdr.vtg.InputGeneric(attr);
            return used[0] || used[1] || used[2] || used[3];
        };
        if (!reads(6) || (inputs == 2 && !reads(7))) return true;
        nvn_va_st attribute{};
        attribute.fmt=NVN_FORMAT_RGBA8UI;
        std::memcpy(&attributes[6],&attribute,4);
        if (inputs == 2) attributes[7]=attributes[6];
    }
    Code headers[8];
    for (size_t n=0;n<8;++n) if (stages[n]) {
        headers[n].key=stages[n]->key;
        std::memcpy(headers[n].sph,stages[n]->sph,sizeof headers[n].sph);
    }
    const auto* fragment=stages[1] ? &headers[1] : nullptr;
    const uint8_t colors[8]{};
    result.fallback=stages[7] && dev.uses_mesh_fallback(stages[6]!=nullptr);
    result.mesh=stages[7] && !result.fallback;
    result.key=stages[5] ? headers[5].key : stages[7] ? mesh_key(stages[6]?&headers[6]:nullptr,headers[7],fragment,nullptr,colors)
                                                       : graphics_key(headers[0],fragment,attributes,colors);
    return result.key != 0;
}

struct Evidence {
    const Program* reference=nullptr;
    const Program* alternative=nullptr;
    Answers answers;
};

bool same_coordinates(const Answers& a,const Answers& b) {
    return a.size()==b.size() && std::equal(a.begin(),a.end(),b.begin(),[](const auto& x,const auto& y) {
        return x.stage==y.stage && x.desc==y.desc && x.image==y.image;
    });
}

std::string compiled_record(const DiskRecord& record) {
    std::vector<uint8_t> stored(record.size),plain;
    if (_fseeki64(disk_in,record.at,SEEK_SET) || fread(stored.data(),1,stored.size(),disk_in)!=stored.size()) return {};
    const uint8_t* payload=nullptr;
    size_t size=0;
    if (!program_cache_payload(stored.data(),stored.size(),record.kind,plain,&payload,&size)) return {};
    Reader r{payload,payload+size};
    const auto flags=r.get<uint32_t>();
    const auto count=r.count(sizeof(Program::Answer));
    if (r.bad) return {};
    r.p+=count*sizeof(Program::Answer);
    asset_hash::Sha256 hash;
    hash.update(&flags,sizeof flags);
    hash.update(r.p,size_t(r.end-r.p));
    return hash.finish();
}

bool same_role(const Program& a,const Program& b) {
    return a.compute==b.compute && a.mesh==b.mesh && a.fallback==b.fallback;
}

std::vector<uint32_t> answer_domain(const Program& program) {
    std::vector<uint32_t> result;
    for (const auto& a:program.answers) result.push_back(allowed_types(program,a));
    return result;
}

using DomainIndex=std::map<std::vector<uint32_t>,const Program*>;

DomainIndex disjoint_domain_index(const Variants& variants) {
    // The large compute banks enumerate disjoint type combinations over one layout.
    // Prove that property before excluding candidates without calling the matcher.
    DomainIndex index;
    const Program* first=nullptr;
    std::vector<HandleExpression> layout;
    std::vector<std::vector<uint32_t>> masks;
    for (const auto& p:variants) {
        if (p->search_twin) continue;
        if (p->failed) return {};
        if (!first) {
            first=p.get();
            for (const auto& a:p->answers) layout.push_back(handle_expression(*p,a));
            masks.resize(layout.size());
        }
        if (!same_role(*first,*p) || p->answers.size()!=layout.size()) return {};
        if (p->stages.size()!=first->stages.size() ||
            !std::equal(p->stages.begin(),p->stages.end(),first->stages.begin(),[](const auto& a,const auto& b) {
                return a.nvn_stage==b.nvn_stage && a.vk_stage==b.vk_stage && a.c1==b.c1;
            })) return {};
        auto domain=answer_domain(*p);
        for (size_t n=0;n<layout.size();++n) {
            if (!domain[n] || layout[n].empty() || layout[n]!=handle_expression(*p,p->answers[n])) return {};
            auto& seen=masks[n];
            if (std::find(seen.begin(),seen.end(),domain[n])!=seen.end()) continue;
            if (std::any_of(seen.begin(),seen.end(),[&](uint32_t m){return (m&domain[n])!=0;})) return {};
            seen.push_back(domain[n]);
        }
        index.try_emplace(std::move(domain),p.get());
    }
    return index;
}

bool could_match_domain(const Program& candidate,const BindingTypes& types) {
    for (const auto& a:candidate.answers) {
        const auto evidence=types.find(handle_expression(candidate,a));
        if (evidence!=types.end() && !(evidence->second.allowed&allowed_types(candidate,a))) return false;
    }
    return true;
}

bool metadata_matches(const Program& light,const Program& full) {
    if (light.variant!=full.variant || light.questions!=full.questions || light.stages.size()!=1 ||
        full.stages.size()!=1 || !same_coordinates(light.answers,full.answers) ||
        !std::equal(light.answers.begin(),light.answers.end(),full.answers.begin(),
                    [](const auto& a,const auto& b){return a.type==b.type;})) return false;
    const auto& l=light.stages.front();const auto& f=full.stages.front();
    if (l.module || l.nvn_stage!=f.nvn_stage || l.vk_stage!=f.vk_stage || l.c1!=f.c1) return false;
    std::vector<uint8_t> a,b;
    info_wire::write(a,l.info);info_wire::write(b,f.info);
    return a==b;
}

bool recover(const OfflineStateRequest& request,const offline_reference::Plan& plan,
             const Program& mapped,const Variants& variants,const Answers* donor,Evidence& evidence) {
    const auto& ref=*plan.program;
    evidence.reference=&ref;
    if (request.nanswers) evidence.answers=captured_answers(request);
    else if (!request.variant || request.variant == plan.natural) evidence.answers=plan.portable;
    else if (donor) evidence.answers=*donor;
    else {
        for (const auto& p : variants) {
            if (p->failed || p->search_twin) continue;
            const auto portable=answers_portable(*p);
            if (answers_hash_of(portable)==request.variant ||
                offline_replay::preimage(*p,portable,request.variant,evidence.answers)) {
                if (answers_hash_of(portable)==request.variant) evidence.answers=portable;
                evidence.reference=p.get();
                return true;
            }
        }
        if (offline_replay::preimage(ref,plan.portable,request.variant,evidence.answers) ||
            offline_replay::fixed_dimension_preimage(ref,plan.portable,request.variant,evidence.answers) ||
            offline_replay::tied_preimage(ref,request.variant,evidence.answers)) return true;
        for (const auto& p : variants) {
            if (p->failed || p->search_twin) continue;
            const auto portable=answers_portable(*p);
            if (offline_replay::fixed_dimension_preimage(*p,portable,request.variant,evidence.answers) ||
                offline_replay::tied_preimage(*p,request.variant,evidence.answers)) {
                evidence.reference=p.get();
                return true;
            }
            if (offline_replay::legacy_preimage(ref,*p,plan.portable,request.variant,evidence.answers)) return true;
        }
        return false;
    }
    if (request.variant && answers_hash_of(evidence.answers)!=request.variant) return false;
    const bool reference_shape=same_coordinates(plan.portable,evidence.answers);
    const bool mapped_shape=same_coordinates(answers_portable(mapped),evidence.answers);
    if (mapped_shape && reference_shape) evidence.alternative=&ref;
    if (mapped_shape) evidence.reference=&mapped;
    else if (!reference_shape) return false;
    return true;
}

void configure() {
    setenv("RX_VK_GP_LAYOUT","ps5",1);
    setenv("RX_VK_PROGRAM_CACHE_ZSTD","1",1);
    setenv("RX_VK_GPL","1",1);
}

int self_test(bool strict) {
    if (strict) setenv("RX_VK_CAPTURE","0",1);
    else {
        unsetenv("RX_VK_CAPTURE");unsetenv("RX_VK_HANDLES_LIVE");unsetenv("RX_VK_REGISTER_AT_ONCE");
    }
    const auto make = [](Program& p,int fallback_stages,uint8_t first,uint8_t second) {
        p.fallback=fallback_stages!=0;
        for (int n=0;n<fallback_stages;++n)
            p.stages.emplace_back().vk_stage=VK_SHADER_STAGE_COMPUTE_BIT;
        if (p.fallback)
            p.stages.emplace_back().vk_stage=VK_SHADER_STAGE_VERTEX_BIT;
        auto& fs=p.stages.emplace_back();
        fs.nvn_stage=1;fs.vk_stage=VK_SHADER_STAGE_FRAGMENT_BIT;
        for (uint32_t offset : {0x168u+7*8,0x168u+11*8}) {
            Shader::TextureDescriptor d{};
            d.count=1;d.type_fixed=true;d.type=Shader::TextureType::ColorArray2D;
            d.handle_program=~0u;d.cbuf_index=2;d.cbuf_offset=offset;
            fs.info.texture_descriptors.push_back(d);
        }
        const auto portable=uint16_t(fallback_stages);
        p.answers=answers_here(p,{{portable,0,first,false},{portable,1,second,false}});
        p.variant=answers_hash(p);
    };
    for (int stage_count : {0,1,2}) {
        for (uint8_t kind : {2,4,5,7,8,0x82}) {
            Variants variants;
            variants.push_back(std::make_unique<Program>());
            auto& original=*variants.back();
            make(original,stage_count,3,2);
            auto replacement=std::make_unique<Program>();
            make(*replacement,stage_count,kind,2);
            const auto portable=answers_portable(*replacement);
            auto state=std::make_unique<NvnState>();
            if (!bind_strict(*state,*replacement,portable) || portable[0].stage!=stage_count ||
                replacement->answers[0].stage!=stage_count+int(stage_count!=0)) return 3;
            const bool compatible=!strict && kind<7;
            if (bool(select(*state,variants,false,false,stage_count!=0))!=compatible) return 4;
            const auto* repaired=replacement.get();
            variants.push_back(std::move(replacement));
            const auto* chosen=select(*state,variants,false,false,stage_count!=0);
            if (chosen!=(compatible?&original:repaired) || search_twin(*chosen,variants) ||
                find_variant(variants,chosen->variant ^ search_mask)) return 5;
            const auto domain=disjoint_domain_index(variants);
            if (domain.empty() || domain.at(answer_domain(*repaired))!=chosen) return 11;
            auto twin=std::make_unique<Program>();
            make(*twin,stage_count,chosen->answers[0].type,2);
            twin->search_twin=true;twin->variant=answers_hash(*twin);
            const auto* search=twin.get();variants.push_back(std::move(twin));
            if (search_twin(*chosen,variants)!=search) return 6;
        }
    }
    // Both branches require the interpreter to obtain a nonzero handle from the
    // actual bank/SSBO as well as obeying its mask and shift.
    for (unsigned source : {0,1,2}) {
        using Shader::HandleOp;
        const auto op=[](HandleOp v){return uint32_t(v);};
        Program computed;
        auto& stage=computed.stages.emplace_back();
        stage.nvn_stage=1;stage.vk_stage=VK_SHADER_STAGE_FRAGMENT_BIT;
        stage.info.storage_buffers_descriptors.push_back({source==2?3u:0u,source==2?0x40u:0x510u,1,false});
        std::vector<uint32_t> ops=source ? std::vector<uint32_t>{op(HandleOp::Immediate),0x20,op(HandleOp::Storage),0}
            : std::vector<uint32_t>{op(HandleOp::Cbuf),2,0x168};
        ops.insert(ops.end(),{op(HandleOp::Immediate),0xff0000,op(HandleOp::And),
                              op(HandleOp::Immediate),16,op(HandleOp::Shr)});
        stage.info.handle_programs.push_back(std::move(ops));
        Shader::TextureDescriptor descriptor{};
        descriptor.type=Shader::TextureType::Color2D;descriptor.count=1;descriptor.handle_program=0;
        stage.info.texture_descriptors.push_back(descriptor);
        computed.answers={{0,0,5,false}};
        auto bindings=std::make_unique<NvnState>();
        BindingTypes observed;
        if (!bind_strict(*bindings,computed,computed.answers,&observed)) return 8;
        const uint32_t handle=descriptor_handle(*bindings,stage,stage.info.texture_descriptors[0]);
        if (answer_of(handle,false)!=5 || verify_bindings(*bindings,observed,computed)) return 8;
        stage.info.handle_programs[0]={op(HandleOp::Immediate),handle};
        if (!still_valid(*bindings,computed) || !verify_bindings(*bindings,observed,computed)) return 9;
    }
    Variants recipe_variants;
    auto non_plain=std::make_unique<Program>();make(*non_plain,0,0x82,2);
    auto declared=std::make_unique<Program>();make(*declared,0,3,3);
    non_plain->ready=true;declared->ready=true;
    const auto* expected=declared.get();
    recipe_variants.push_back(std::move(non_plain));recipe_variants.push_back(std::move(declared));
    if (find_plain(17,recipe_variants)!=expected || programs.contains(17)) return 10;
    Program compute;
    compute.compute=true;
    auto& cs=compute.stages.emplace_back();cs.nvn_stage=5;cs.vk_stage=VK_SHADER_STAGE_COMPUTE_BIT;
    Shader::TextureDescriptor texture{};
    texture.count=1;texture.handle_program=~0u;texture.cbuf_index=0;texture.cbuf_offset=0x20;
    cs.info.texture_descriptors.push_back(texture);
    compute.answers={{0,0,0x82,false}};
    uint8_t control[0xc0]{};control[0xb2]=1;control[0xb3]=1;
    seed_cs_control=control;
    auto compute_state=std::make_unique<NvnState>();BindingTypes domain;
    const bool bound=bind_strict(*compute_state,compute,compute.answers,&domain);
    const bool matches=bound && still_valid(*compute_state,compute) && !verify_bindings(*compute_state,domain,compute);
    seed_cs_control=nullptr;
    if (!matches) return 12;
    // The full check requires the captured request multiset, including duplicates.
    OfflineStateRequest a{},b{};a.code[0]=1;b.code[0]=2;
    std::vector<size_t> order;
    if (!mapping_order({a,b,a},{{3,4,b},{1,2,a},{1,2,a}},order) || order!=std::vector<size_t>{1,0,2} ||
        mapping_order({a,b,a},{{3,4,b},{1,2,a},{1,2,b}},order)) return 7;
    puts(strict?"strict prepared selection self-test passed":"canonical prepared selection self-test passed");
    return 0;
}

// The b112 hardware exit: a stage-5 program reading global memory without render-area data, shipped
// with only its base variant. The table path can request its twin, so the gate must refuse it.
int self_test_compute_search() {
    auto& mode=Shader::Backend::SPIRV::graphics_table_loads;
    const int saved_mode=mode;
    struct Restore { int& m; int v; ~Restore(){m=v;} } restore{mode,saved_mode};
    mode=1;
    const auto make=[](bool global,bool render_area,bool search,std::optional<uint8_t> answer) {
        auto p=std::make_unique<Program>();
        p->key=0x5b9ba94d1c822e80ull;p->compute=true;p->search_twin=search;
        auto& cs=p->stages.emplace_back();
        cs.nvn_stage=5;cs.vk_stage=VK_SHADER_STAGE_COMPUTE_BIT;
        cs.info.uses_global_memory=global;cs.info.uses_render_area=render_area;
        if (answer) {
            Shader::TextureDescriptor d{};d.count=1;d.handle_program=~0u;
            cs.info.texture_descriptors.push_back(d);
            p->answers={{0,0,*answer,false}};p->questions={*answer};
        }
        p->variant=answers_hash(*p);p->ready=true;
        return p;
    };
    std::set<std::pair<uint64_t,uint64_t>> drivers;
    const auto driver=[&](const Program& p){return drivers.contains({p.key,p.variant});};
    const auto has=[](const char* error,std::string_view text){return error && std::string_view(error).find(text)!=std::string_view::npos;};
    for (const bool answered : {false,true}) {
        const std::optional<uint8_t> answer=answered?std::optional<uint8_t>(2):std::nullopt;
        Variants variants;
        variants.push_back(make(true,false,false,answer));
        const Program& base=*variants.back();
        drivers.insert({base.key,base.variant});
        if (!answered && (base.variant!=0 || (base.variant^kSearchTwinMask)!=0x6770736561726368ull)) return 20;
        if (!search_twin_reachable(base) || !needs_search_twin(base)) return 21;
        // Base only, as shipped in b112: rejected.
        if (!has(compute_search_error(base,variants,driver),"no search twin")) return 22;
        // Duplicate base bytes under the twin ID, without the search flag: still no twin.
        auto alias=make(true,false,false,answer);alias->variant^=kSearchTwinMask;variants.push_back(std::move(alias));
        if (!has(compute_search_error(base,variants,driver),"no search twin")) return 23;
        variants.pop_back();
        // A failed twin is not one the console consumer would take.
        auto failed=make(true,false,true,answer);failed->failed=true;variants.push_back(std::move(failed));
        if (!has(compute_search_error(base,variants,driver),"no search twin")) return 24;
        variants.pop_back();
        // A genuine twin without its driver record: rejected.
        variants.push_back(make(true,false,true,answer));
        const Program& twin=*variants.back();
        if (twin.variant!=(base.variant^kSearchTwinMask) || search_twin(base,variants)!=&twin) return 25;
        if (!has(compute_search_error(base,variants,driver),"driver")) return 26;
        // Its metadata must name the search flag: a light record without it is a different variant.
        Program light;light.key=twin.key;light.compute=true;light.search_twin=true;light.answers=twin.answers;
        light.questions=twin.questions;light.stages.push_back(twin.stages[0]);light.variant=answers_hash(light);
        if (!metadata_matches(light,twin)) return 27;
        light.search_twin=false;light.variant=answers_hash(light);
        if (metadata_matches(light,twin)) return 28;
        // With its driver record: accepted.
        drivers.insert({twin.key,twin.variant});
        if (const char* error=compute_search_error(base,variants,driver)) { fprintf(stderr,"%s\n",error);return 29; }
        if (search_twin_reachable(twin)) return 30;
    }
    // Not reachable: no global memory, render-area data, the table off, a network substitution.
    if (search_twin_reachable(*make(false,false,false,std::nullopt)) ||
        search_twin_reachable(*make(true,true,false,std::nullopt))) return 31;
    auto substituted=make(true,false,false,std::nullopt);substituted->substituted_network=true;
    if (search_twin_reachable(*substituted) || needs_search_twin(*substituted)) return 32;
    mode=0;
    if (search_twin_reachable(*make(true,false,false,std::nullopt))) return 33;
    puts("compute search prepared selection self-test passed");
    return 0;
}

} // namespace

int main(int argc,char** argv) {
    configure();
    if (argc==2 && std::string_view(argv[1])=="--self-test") return self_test(true);
    if (argc==2 && std::string_view(argv[1])=="--self-test-canonical") return self_test(false);
    if (argc==2 && std::string_view(argv[1])=="--self-test-compute-search") return self_test_compute_search();
    const auto usage=[] {
        fprintf(stderr,"usage: prepared_selection_check PREPARED_DIR SEED_DIR REQUESTS PLANS ROWS [--program-only] [--map-only] [--state-provenance PATH] [--diagnose-row N]...\n");
        return 2;
    };
    if (argc<6) return usage();
    bool programs_only=false;
    bool map_only=false;
    std::filesystem::path provenance;
    std::unordered_set<size_t> diagnostic_rows;
    for (int n=6;n<argc;++n) {
        const std::string_view option(argv[n]);
        if (option=="--program-only" && !programs_only) programs_only=true;
        else if (option=="--map-only" && !map_only) map_only=true;
        else if (option=="--state-provenance" && provenance.empty() && n+1<argc) provenance=argv[++n];
        else if (option=="--diagnose-row" && n+1<argc) {
            const std::string_view value(argv[++n]);size_t row=0;
            const auto result=std::from_chars(value.data(),value.data()+value.size(),row);
            if (result.ec!=std::errc{} || result.ptr!=value.data()+value.size()) return usage();
            diagnostic_rows.insert(row);
        } else return usage();
    }
    char identity[]="--identity", executable[]="prepared-selection";
    char* init[]={executable,identity};
    if (offline_frontend_main(2,init)) return 3;

    const auto directory=std::filesystem::absolute(argv[1]);
    const auto seed_file=std::filesystem::absolute(argv[2])/"hyrule_shaders.bin";
    Report report;
    report.programs_only=programs_only;
    report.map_only=map_only;
    report.diagnostic=!diagnostic_rows.empty();
    const auto fail = [&](const char* reason){
        report.error("inputs",0,0,0,reason);
        return report.finish();
    };
    RunRoot folder;
    if (folder.path.empty()) return fail("cannot stage host validation paths");
    std::error_code ec;
    std::filesystem::create_directory_symlink(directory,folder.path/"prepared",ec);
    if (ec) return fail("cannot stage prepared directory");
    std::filesystem::create_symlink(seed_file,folder.path/"hyrule_shaders.bin",ec);
    if (ec) return fail("cannot stage owner seed");
    output_root=folder.path.string();
    std::string why;
    if (!prepared_program_bank_admit(&why)) {
        fprintf(stderr,"%s\n",why.c_str());
        return fail("program admission failed");
    }
    prepared_driver::Identity id;
    id.stamp=program_cache_stamp();id.vendor=HYRULE_DRIVER_VENDOR;id.device=HYRULE_DRIVER_DEVICE;
    // (the console driver's identity, ps5/driver/manifest.json's "pipeline_cache": nx2/build_prepared_selection_check.py passes it)
    static_assert(sizeof HYRULE_DRIVER_UUID==33,"the pipeline cache UUID is 32 hexadecimal digits");
    for (size_t i=0;i<id.uuid.size();++i)
        id.uuid[i]=uint8_t(std::stoul(std::string(HYRULE_DRIVER_UUID+i*2,2),nullptr,16));
    id.recipe=HYRULE_DRIVER_RECIPE;
    prepared_driver::Catalog drivers;
    if (!programs_only && !drivers.admit(directory.string(),id,why)) {
        fprintf(stderr,"%s\n",why.c_str());
        return fail("driver admission failed");
    }
    // Pipelines per driver record (the catalog admitted above). A search twin is used in place of its base at
    // every state the base meets: its record must hold every pipeline of the base's, its known states included.
    std::map<std::pair<uint64_t,uint64_t>,uint64_t> driver_pipelines;
    if (!programs_only) {
        std::ifstream index(directory/"hyrule_driver.pack.idx",std::ios::binary);
        uint64_t head[3]{};index.read((char*)head,sizeof head);
        for (uint64_t n=0;index && n<head[2];++n) {
            uint64_t row[5]{};index.read((char*)row,sizeof row);
            if (index) driver_pipelines[{row[0],row[1]}]=row[4];
        }
        if (driver_pipelines.size()!=drivers.count()) return fail("driver catalog pipelines could not be read");
    }

    std::vector<OfflineStateRequest> requests;
    std::vector<KnownRow> known;
    std::vector<offline_reference::Plan> plans;
    std::vector<uint64_t> rows;
    std::vector<size_t> known_order;
    std::vector<uint8_t> source_tags;
    if (!read_rows(argv[3],"OBSTATE1",requests) || !read_rows(directory/"known_states.bin","OBKNOWN1",known) ||
        !offline_reference::load(argv[4],argv[5],plans,rows) || rows.size()!=requests.size() ||
        !mapping_order(requests,known,known_order))
        return fail("captured and reference inventories differ");
    if (provenance.empty()) source_tags.resize(requests.size());
    else if (!read_rows(provenance,"OBPROV01",source_tags) || source_tags.size()!=requests.size() ||
             std::any_of(source_tags.begin(),source_tags.end(),[](uint8_t tag){return tag>1;}))
        return fail("invalid state provenance inventory");
    for (size_t row:diagnostic_rows) if (row>=requests.size()) return fail("diagnostic row exceeds the captured inventory");
    report.states_expected=report.diagnostic?diagnostic_rows.size():requests.size();
    if (map_only) report.maps_expected=report.states_expected;
    report.seed_expected=seed_open();
    if (!report.seed_expected) return fail("owner seed could not be enumerated");

    std::unordered_map<uint64_t,std::vector<size_t>> state_by_key;
    std::map<std::pair<uint64_t,uint64_t>,Answers> donors;
    for (size_t row=0;row<requests.size();++row) {
        const auto& request=requests[row];
        const auto key=request_key(request);
        const bool included=!report.diagnostic || diagnostic_rows.contains(row);
        const bool recipe=source_tags[row]==1;
        if (included) ++(recipe?report.recipe_expected:report.captured_expected);
        if (request.nanswers>24 || request.nquestions>32 || request.mesh>1 || request.nvattr>16 ||
            !key || plans[rows[row]].program->key!=key || known[known_order[row]].key!=key) {
            if (included) report.error("state",row,key,request.variant,"known mapping differs from captured request");
            continue;
        }
        if (included) state_by_key[key].push_back(row);
        if (request.nanswers) {
            auto values=captured_answers(request);
            if (answers_hash_of(values)==request.variant) donors.emplace(std::make_pair(key,request.variant),std::move(values));
        }
    }

    std::unordered_map<uint64_t,std::vector<SeedCheck>> seeds_by_key;
    std::vector<size_t> seed_remaining(report.seed_expected);
    std::vector<bool> seed_failed(report.seed_expected);
    for (size_t row=0;!report.diagnostic && row<report.seed_expected;++row) for (int inputs=0;inputs<3;++inputs) {
        SeedCheck check{};
        if (!seed_check(row,inputs,check)) {
            report.error("seed",row,0,0,"cannot determine seed program key");
            seed_failed[row]=true;
            break;
        }
        if (check.key) {
            ++seed_remaining[row];
            seeds_by_key[check.key].push_back(check);
        }
    }
    std::vector<std::pair<int64_t,uint64_t>> ordered;
    for (const auto& [key,records] : disk_records)
        if (!report.diagnostic || state_by_key.contains(key)) ordered.emplace_back(records.front().at,key);
    std::sort(ordered.begin(),ordered.end());
    std::vector<uint8_t> driver_bytes;
    size_t visited=0;
    for (const auto& [offset,key] : ordered) {
        if (++visited%1000==0) fprintf(stderr,"Selection keys %zu/%zu, states %zu/%zu, maps %zu/%zu, failures %zu\n",
                                     visited,ordered.size(),report.states_checked,report.states_expected,
                                     report.maps_checked,report.maps_expected,report.failed);
        Variants variants;
        const auto& records=disk_records.at(key);
        std::unordered_set<uint64_t> seen_variants;
        std::unordered_set<uint64_t> checked_drivers;
        std::map<std::pair<uint64_t,uint64_t>,bool> compared_drivers;
        std::unordered_map<uint64_t,const DiskRecord*> locations;
        std::unordered_map<uint64_t,std::string> compiled;
        const auto check_driver = [&](const Program& p) {
            if (programs_only) return true;
            if (checked_drivers.contains(p.variant)) return true;
            const char* reason=nullptr;
            if (!drivers.read(p.key,p.variant,driver_bytes,&reason)) return false;
            checked_drivers.insert(p.variant);
            ++report.driver_checked;
            return true;
        };
        const auto same_driver = [&](const Program& mapped,const Program& chosen) {
            if (programs_only) return true;
            if (mapped.variant==chosen.variant) return true;
            const auto identities=std::minmax(mapped.variant,chosen.variant);
            auto [entry,fresh]=compared_drivers.try_emplace({identities.first,identities.second},false);
            if (fresh) {
                std::vector<uint8_t> mapped_bytes;
                entry->second=drivers.read(mapped.key,mapped.variant,mapped_bytes) &&
                              drivers.read(chosen.key,chosen.variant,driver_bytes) && mapped_bytes==driver_bytes;
            }
            return entry->second;
        };
        const auto same_compiled = [&](const Program& a,const Program& b) {
            if (&a==&b) return true;
            if (!same_role(a,b) || !same_coordinates(a.answers,b.answers)) return false;
            const auto signature=[&](uint64_t id) -> const std::string& {
                auto [it,inserted]=compiled.try_emplace(id);
                if (inserted) it->second=compiled_record(*locations.at(id));
                return it->second;
            };
            const auto& original=signature(a.variant);
            return !original.empty() && original==signature(b.variant) && same_driver(a,b);
        };
        for (const auto& record : records) {
            Variants full;
            program_cache_read(disk_in,nullptr,key,{record},full);
            if (full.size()!=1) {
                report.error("program",0,key,0,"program record could not be loaded");
                continue;
            }
            ++report.records_checked;
            auto& p=*full.front();
            if (map_only) locations.try_emplace(p.variant,&record);
            if (!seen_variants.insert(p.variant).second)
                report.error("program",0,key,p.variant,"duplicate program variant in bank");
            if (!p.substituted_network && !check_driver(p))
                report.error("driver",0,key,p.variant,"driver cache record unavailable");
            if (p.compute && !p.substituted_network) {
                const auto before=module_id;
                auto light=program_cache_read_light(disk_in,nullptr,key,record);
                if (!light || !metadata_matches(*light,p) || !program_cache_complete_unshared(*light,disk_in) ||
                    module_id!=before+1 || !check_driver(p))
                    report.error("compute",0,key,p.variant,"metadata completion or driver record failed");
                else ++report.compute_checked;
            }
            variants.push_back(std::move(full.front()));
        }
        for (const auto& p:variants) if (p->search_twin) {
            const auto* base=find_variant(variants,p->variant^search_mask);
            if (!base || search_twin(*base,variants)!=p.get())
                report.error("program",0,key,p->variant,"search record has no matching base variant");
            else {
                ++report.search_records_checked;
                const auto twin_pipelines=driver_pipelines.find({key,p->variant}),base_pipelines=driver_pipelines.find({key,base->variant});
                if (!programs_only && twin_pipelines!=driver_pipelines.end() && base_pipelines!=driver_pipelines.end() &&
                    twin_pipelines->second!=base_pipelines->second)
                    report.error("driver",0,key,p->variant,"search twin driver record lacks pipelines of its base (known states)");
            }
        }
        // Every compute base the runtime table path can reach needs its own prepared twin: which dispatch's
        // buffers the page table will refuse is unknown before play (vk_draw.cpp global_table_program).
        for (const auto& p:variants) if (p->compute && search_twin_reachable(*p)) {
            ++report.compute_search_expected;
            if (const char* error=compute_search_error(*p,variants,check_driver))
                report.error("compute-search",0,key,p->variant,error);
            else ++report.compute_search_checked;
        }
        const auto check_selection = [&](const Program* chosen) -> const char* {
            if (!chosen) return "runtime matcher did not select a program variant";
            if (!check_driver(*chosen)) return "selected driver cache record unavailable";
            if (needs_search_twin(*chosen)) {
                const auto* twin=search_twin(*chosen,variants);
                if (!twin) return "selected program has no search twin";
                if (!check_driver(*twin)) return "search twin driver cache record unavailable";
                ++report.search_checked;
            }
            return nullptr;
        };
        std::unordered_map<uint64_t,const char*> validated;
        if (map_only) {
            report.variants_expected+=std::count_if(records.begin(),records.end(),[](const auto& record){return !(record.kind & (32|64));});
            const auto domains=variants.size()>=256?disjoint_domain_index(variants):DomainIndex{};
            const auto base_stage=seed.index.find(key);
            const auto* control=base_stage==seed.index.end()?nullptr:&seed.stages[base_stage->second];
            for (const auto& p:variants) {
                if (p->search_twin || p->substituted_network) continue;
                if (p->compute && control && (control->stage&7)==5)
                    seed_cs_control=seed.blob.data()+control->control;
                const char* error=nullptr;
                auto state=std::make_unique<NvnState>();state->nvattr=16;
                BindingTypes types;
                if (!bind_strict(*state,*p,answers_portable(*p),&types) || verify_bindings(*state,types,*p)) {
                    error="could not model this current variant's physical binding domain";
                } else {
                    const Program* chosen=domains.empty()?select(*state,variants,p->compute,p->mesh,p->fallback):
                                         domains.at(answer_domain(*p));
                    if (!chosen || !still_valid(*state,*chosen) || verify_bindings(*state,types,*chosen))
                        error="runtime matcher did not cover this current variant's binding domain";
                    else if (!same_compiled(*p,*chosen))
                        error="current variant is shadowed by a different compiled program or driver cache";
                    else {
                        if (domains.empty()) for (const auto& before:variants) {
                            if (before.get()==chosen) break;
                            if (!before->search_twin && !before->failed && same_role(*p,*before) &&
                                could_match_domain(*before,types) && !same_compiled(*p,*before)) {
                                error="an earlier non-equivalent program overlaps the current binding domain";
                                break;
                            }
                        }
                        if (!error) error=check_selection(chosen);
                    }
                }
                seed_cs_control=nullptr;
                validated.emplace(p->variant,error);
                if (error) report.error("variant",0,key,p->variant,error);
                else ++report.variants_checked;
            }
        }
        if (auto work=state_by_key.find(key); work!=state_by_key.end()) {
            const Program* plain=nullptr;
            bool looked_up_plain=false;
            for (size_t row : work->second) {
                const auto& request=requests[row];
                const auto& plan=plans[rows[row]];
                const bool recipe=source_tags[row]==1;
                const auto found=donors.find({key,request.variant});
                const Answers* donor=found==donors.end()?nullptr:&found->second;
                const bool fallback=request.mesh && dev.uses_mesh_fallback(request.code[2]!=0);
                const bool mesh=request.mesh&&!fallback;
                const Program* mapped=find_variant(variants,known[known_order[row]].variant);
                const char* error=nullptr;
                bool hard_capture=false;
                Evidence evidence;
                if (!mapped || mapped->compute || mapped->mesh!=mesh || mapped->fallback!=fallback)
                    error="mapped local program variant absent or differs in program kind";
                else if (!check_driver(*mapped))
                    error="mapped local driver cache record unavailable";
                else if (map_only && (!validated.contains(mapped->variant) || validated.at(mapped->variant)))
                    error="mapped local variant did not pass its current binding-domain audit";
                else if (recipe) {
                    if (!looked_up_plain) {plain=find_plain(key,variants);looked_up_plain=true;}
                    if (request.variant || request.nanswers || request.nquestions || mapped!=plain)
                        error="plain recipe does not name the preparation lookup's declared variant";
                    else error=check_selection(plain);
                }
                else if (!request.nanswers && !request.variant && !plan.portable.empty())
                    error="capture omitted binding answers for a program that queries textures";
                else if (!recover(request,plan,*mapped,variants,donor,evidence))
                    error="captured binding answers could not be reconstructed";
                else {
                    const auto match = [&](const Program& reference,const Program*& chosen) -> const char* {
                        auto state=std::make_unique<NvnState>();
                        state->nvattr=request.nvattr;
                        std::memcpy(state->vattr,request.vattr,sizeof state->vattr);
                        BindingTypes types;
                        if (!bind_strict(*state,reference,evidence.answers,&types))
                            return "captured descriptor handles could not be reconstructed";
                        chosen=select(*state,variants,false,mesh,fallback);
                        if (!chosen) {
                            hard_capture=request.nanswers && &reference==mapped &&
                                std::all_of(evidence.answers.begin(),evidence.answers.end(),[&](const auto& raw) {
                                    const auto here=answers_here(reference,{raw});
                                    return answer_handle(*state,reference,here[0]) && types.contains(handle_expression(reference,here[0]));
                                });
                            return "runtime matcher did not select a program variant";
                        }
                        return verify_bindings(*state,types,*chosen);
                    };
                    const Program* chosen=nullptr;
                    error=match(*evidence.reference,chosen);
                    if (!error && evidence.alternative) {
                        const Program* alternative=nullptr;
                        if (const char* unresolved=match(*evidence.alternative,alternative)) {
                            hard_capture=false;
                            error="alternative descriptor layout is unresolved";
                            if (report.diagnostic) fprintf(stderr,"binding %zu alternative: %s\n",row,unresolved);
                        } else if (alternative!=chosen)
                            error="historical and current descriptor layouts select different variants";
                    }
                    if (!error && !(map_only?same_compiled(*mapped,*chosen):same_driver(*mapped,*chosen))) {
                        error="selected driver record differs from the cold-proven mapping";
                        hard_capture=true;
                    }
                    if (!error) error=check_selection(chosen);
                }
                if (report.diagnostic) {
                    for (const auto& a:captured_answers(request))
                        fprintf(stderr,"binding %zu captured stage=%u desc=%u image=%u type=%02x\n",row,a.stage,a.desc,a.image,a.type);
                    if (mapped) dump_bindings(row,"current",*mapped,answers_portable(*mapped));
                    if (evidence.reference) dump_bindings(row,"evidence",*evidence.reference,evidence.answers);
                    else dump_bindings(row,"reference",*plan.program,plan.portable);
                    if (evidence.alternative) dump_bindings(row,"alternative",*evidence.alternative,evidence.answers);
                }
                const bool current_map_ok=map_only && mapped && !mapped->compute && mapped->mesh==mesh && mapped->fallback==fallback &&
                    validated.contains(mapped->variant) &&
                    !validated.at(mapped->variant) && (!recipe || !error);
                if (current_map_ok) ++report.maps_checked;
                if (error && current_map_ok && !hard_capture) {
                    ++report.capture_unresolved;
                    report.issue("legacy",row,key,request.variant,error);
                } else if (error) {
                    if (hard_capture) ++report.capture_match_failures;
                    report.error(recipe?"recipe":"state",row,key,request.variant,error);
                }
                else { ++report.states_checked;++(recipe?report.recipe_checked:report.captured_checked); }
            }
            state_by_key.erase(work);
        }
        if (auto work=seeds_by_key.find(key); work!=seeds_by_key.end()) {
            const auto state=std::make_unique<NvnState>();
            bool substitution_checked=false, substitution_valid=false;
            for (const auto& entry : work->second) {
                const auto* chosen=select(*state,variants,entry.compute,entry.mesh,entry.fallback);
                const bool omitted=entry.compute && variants.size()==1 && variants.front()->failed &&
                                   variants.front()->substituted_network && variants.front()->stages.empty();
                if (omitted && !substitution_checked) {
                    // A marker alone cannot prove this is an intentionally omitted network.
                    const auto before=st_left_out.load();
                    size_t emitted=0;
                    const auto result=seed_compute(entry.row,1,[&](Program&) { ++emitted; });
                    substitution_valid=result.failed && !emitted && st_left_out.load()==before+1;
                    substitution_checked=true;
                    if (substitution_valid) ++report.substituted_checked;
                }
                const char* error=omitted ? (substitution_valid ? nullptr : "seed did not reproduce the runtime network omission") :
                    check_selection(chosen);
                if (error) {
                    seed_failed[entry.row]=true;
                    report.error("seed",entry.row,key,chosen?chosen->variant:0,error);
                }
                if (--seed_remaining[entry.row]==0 && !seed_failed[entry.row]) ++report.seed_checked;
            }
            seeds_by_key.erase(work);
        }
    }
    for (const auto& [key,refs] : state_by_key)
        for (size_t row : refs) report.error("state",row,key,requests[row].variant,"program key absent");
    for (const auto& [key,entries] : seeds_by_key)
        for (const auto& entry : entries) report.error("seed",entry.row,key,0,"seed program key absent");
    if (!programs_only && !report.diagnostic && report.driver_checked!=drivers.count())
        report.error("driver",0,0,0,"driver catalog contains unchecked records");
    seed_close();
    return report.finish();
}
