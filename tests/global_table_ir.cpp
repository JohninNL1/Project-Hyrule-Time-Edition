#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <map>
#include <optional>
#include <string>
#include <utility>
#include <vector>

#include <spirv/unified1/spirv.hpp>
#include "shader_recompiler/backend/spirv/emit_spirv.h"
#include "shader_recompiler/backend/spirv/mma_layout.h"
#include "shader_recompiler/exception.h"
#include "shader_recompiler/environment.h"
#include "shader_recompiler/frontend/ir/ir_emitter.h"
#include "shader_recompiler/ir_opt/passes.h"
#include "shader_recompiler/object_pool.h"

using namespace Shader;
using Shader::Backend::SPIRV::EmitSPIRV;
static std::filesystem::path output_dir{"work/global16-modules"};

struct TestEnvironment final : Environment {
    explicit TestEnvironment(Stage s = Stage::Compute) { stage = s; }
    u64 ReadInstruction(u32) override { return 0; }
    u32 ReadCbufValue(u32, u32) override { return 0; }
    TextureType ReadTextureType(u32) override { return TextureType::Color2D; }
    TexturePixelFormat ReadTexturePixelFormat(u32) override { return TexturePixelFormat::R8_UNORM; }
    bool IsTexturePixelFormatInteger(u32) override { return false; }
    u32 ReadViewportTransformState() override { return 0; }
    u32 TextureBoundBuffer() const override { return 0; }
    u32 LocalMemorySize() const override { return 0; }
    u32 SharedMemorySize() const override { return 0; }
    std::array<u32, 3> WorkgroupSize() const override { return {1, 1, 1}; }
    bool HasHLEMacroState() const override { return false; }
    std::optional<ReplaceConstant> GetReplaceConstBuffer(u32, u32) override {
        return std::nullopt;
    }
    void Dump(u64, u64) override {}
};

[[noreturn]] static void fail(const char* what) {
    std::fprintf(stderr, "FAIL: %s\n", what);
    std::exit(1);
}

struct Instruction {
    spv::Op op;
    std::vector<u32> words;
};

struct ModuleInfo {
    std::vector<Instruction> instructions;
    std::map<u32, u32> integer_widths;
    std::map<u32, bool> signed_integer_types;
    std::map<u32, u64> constants;
};

static ModuleInfo inspect(const std::vector<u32>& code) {
    if (code.size() < 5 || code[0] != spv::MagicNumber) fail("bad SPIR-V header");
    ModuleInfo result;
    for (size_t at = 5; at < code.size();) {
        const u32 count = code[at] >> 16;
        if (count == 0 || at + count > code.size()) fail("bad SPIR-V instruction length");
        const auto op = static_cast<spv::Op>(code[at] & 0xffffu);
        std::vector<u32> words(code.begin() + at + 1, code.begin() + at + count);
        if (op == spv::Op::OpTypeInt && words.size() >= 3) {
            result.integer_widths[words[0]] = words[1];
            result.signed_integer_types[words[0]] = words[2] != 0;
        } else if (op == spv::Op::OpConstant && words.size() >= 3) {
            const u32 type = words[0], id = words[1];
            const auto width_it = result.integer_widths.find(type);
            const u32 width = width_it == result.integer_widths.end() ? 0 : width_it->second;
            u64 value = words[2];
            if (width == 64 && words.size() >= 4) value |= static_cast<u64>(words[3]) << 32;
            result.constants[id] = value;
        } else if (op == spv::Op::OpConstantNull && words.size() >= 2) {
            result.constants[words[1]] = 0;
        }
        result.instructions.push_back({op, std::move(words)});
        at += count;
    }
    return result;
}

static std::vector<u32> save_module(const std::string& name, std::vector<u32> code) {
    std::filesystem::create_directories(output_dir);
    std::ofstream file(output_dir / (name + ".spv"), std::ios::binary);
    if (!file) fail("could not create emitted SPIR-V module");
    file.write(reinterpret_cast<const char*>(code.data()),
               static_cast<std::streamsize>(code.size() * sizeof(u32)));
    if (!file) fail("could not write emitted SPIR-V module");
    return code;
}

// (mma_layout.h graphics_table_loads, RX_VK_GP_TABLE) a stage's global loads through the guest page table: 0 searches the bound
// storage buffer, 1 reads the table alone (no search left in the load helpers), 2 keeps the search and records a load the two read
// otherwise in the miss buffer (c0+0xff0). In every stage that takes it, each OpSelectionMerge right before its branch: the check's
// condition once came between them and RADV crashed compiling those modules. CI validates every module written
static void check_table_loads(Stage stage, int mode, const char* name) {
    ObjectPool<IR::Inst> inst_pool;
    IR::Block block{inst_pool};
    IR::Program program;
    program.stage = stage;
    const bool mesh = stage == Stage::Mesh || stage == Stage::Task;
    if (mesh) {
        program.output_vertices = 3;
        program.mesh.max_vertices = 3;
        program.mesh.max_primitives = 1;
        program.mesh.payload_words = 1;
    }
    program.workgroup_size = {1, 1, 1};
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    IR::AbstractSyntaxNode node{};
    node.type = IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    program.syntax_list.push_back(node);
    program.syntax_list.push_back({.type = IR::AbstractSyntaxNode::Type::Return});
    IR::IREmitter ir{block};
    (void)ir.LoadGlobal32(ir.Imm64(u64{0x0000001000001000}));
    (void)ir.LoadGlobal128(ir.Imm64(u64{0x0000001000001010}));
    ir.Epilogue();
    TestEnvironment env{stage};
    Optimization::CollectShaderInfoPass(env, program);
    program.info.constant_buffer_descriptors.push_back({0, 1});
    program.info.storage_buffers_descriptors.push_back({0, 0x40, 1, false});
    if (mode == 2 && !mesh) program.info.storage_buffers_descriptors.push_back({0, 0xff0, 1, true});   // (translate_program.cpp's)
    program.info.used_constant_buffer_types |= IR::Type::U32 | IR::Type::U32x2;
    Profile profile{};
    profile.supported_spirv = 0x00010600;
    profile.support_int64 = true;
    profile.unified_descriptor_binding = true;
    profile.support_descriptor_aliasing = true;
    profile.min_ssbo_alignment = 16;
    RuntimeInfo runtime_info{};
    runtime_info.mesh_fallback = mesh;
    Backend::Bindings bindings{};
    setenv("RX_VK_GP_LAYOUT", "ps5", 1);
    setenv("RX_VK_GP_TABLE", std::to_string(mode).c_str(), 1);
    Shader::Backend::SPIRV::configure_offline_table();
    const auto module = inspect(save_module(name, EmitSPIRV(profile, runtime_info, program, bindings)));
    

    // (the load helpers: the functions the entry point calls, by what each holds)
    std::map<u32, std::pair<bool, bool>> holds;   // (function: a buffer search (OpArrayLength), a table read (OpConvertUToPtr))
    std::vector<u32> called;
    bool record = false;
    u32 current = 0, entry = 0;
    std::map<u32,std::vector<u32>> children;
    for (size_t i = 0; i < module.instructions.size(); i++) {
        const auto& inst = module.instructions[i];
        if (inst.op == spv::Op::OpEntryPoint) entry = inst.words[1];
        if (inst.op == spv::Op::OpFunction) current = inst.words[1];
        if (inst.op == spv::Op::OpFunctionEnd) current = 0;
        if (inst.op == spv::Op::OpArrayLength && current) holds[current].first = true;
        if (inst.op == spv::Op::OpConvertUToPtr && current) holds[current].second = true;
        if (inst.op == spv::Op::OpAtomicIAdd && current) record = true;
        if (inst.op == spv::Op::OpFunctionCall) {
            children[current].push_back(inst.words[2]);
            if (current == entry) called.push_back(inst.words[2]);
        }
        if (inst.op == spv::Op::OpSelectionMerge &&
            (i + 1 >= module.instructions.size() || (module.instructions[i + 1].op != spv::Op::OpBranchConditional &&
                                                     module.instructions[i + 1].op != spv::Op::OpSwitch)))
            fail("an OpSelectionMerge is not right before its branch");
    }
    if (called.size() != 2) fail("the two global loads are not two helper calls");
    for (const u32 f : called) {
        const auto [search, table] = holds[f];
        if (mode == 1 && (search || !table)) fail("RX_VK_GP_TABLE=1: a load helper still searches, or does not read the table");
        if (mode != 1 && !search && (children[f].empty() || !holds[children[f][0]].first)) fail("a load helper no longer searches the bound storage buffer");
        if (mode == 2 && !table) fail("RX_VK_GP_TABLE=2: a load helper does not read the table to compare");
    }
    if (mode) {
        for (u64 base : {0x400000000ull, 0xf00000000ull, 0x10000000000ull}) {
            bool found = false;
            for (const auto& [id, value] : module.constants) found |= value == base;
            if (!found) fail("host-prepared shader omitted PS5 physical or virtual window");
        }
    }
    if (mode == 2 && !mesh && !record) fail("RX_VK_GP_TABLE=2: no load that differs is recorded");
    std::printf("PASS: %s\n", name);
}

// A compute kernel for the host Vulkan execution check: global loads, followed by stores
// whose SSBO is found by the unmodified bound-buffer search at c0+0x40.
static void emit_execution_kernel(int mode, bool probe = false) {
    ObjectPool<IR::Inst> pool;
    IR::Block block{pool};
    IR::Program program;
    program.stage = Stage::Compute;
    program.workgroup_size = {1,1,1};
    ObjectPool<IR::Block> padding{probe ? 4001u : 1u};
    if (probe) {
        // Keep the emitted body small while exercising the first formerly overlapping
        // probe index (3968) and the maximum probe index (4000).
        for (u32 i=0; i<3968; ++i) program.blocks.push_back(padding.Create(pool));
    }
    program.blocks.push_back(&block);
    program.post_order_blocks.push_back(&block);
    IR::AbstractSyntaxNode node{};
    node.type = IR::AbstractSyntaxNode::Type::Block;
    node.data.block = &block;
    program.syntax_list.push_back(node);
    if (probe) {
        for (u32 i=3969; i<4000; ++i) program.blocks.push_back(padding.Create(pool));
        auto* last = padding.Create(pool);
        program.blocks.push_back(last);
        program.post_order_blocks.insert(program.post_order_blocks.begin(),last);
        node.data.block = last;
        program.syntax_list.push_back(node);
        IR::IREmitter finish{*last};
        finish.Epilogue();
    }
    program.syntax_list.push_back({.type=IR::AbstractSyntaxNode::Type::Return});
    IR::IREmitter ir{block};
    constexpr u64 output = 0x410000000ull, virtual_base = 1ull<<40;
    ir.WriteGlobal128(ir.Imm64(output), ir.LoadGlobal128(ir.Imm64(virtual_base+4092)));
    ir.WriteGlobal128(ir.Imm64(output+16), ir.LoadGlobal128(ir.Imm64(virtual_base+4096)));
    ir.WriteGlobal32(ir.Imm64(output+32), ir.LoadGlobal32(ir.Imm64(virtual_base-4)));
    ir.WriteGlobal32(ir.Imm64(output+36), ir.LoadGlobalU16(ir.Imm64(virtual_base+4094)));
    (void)ir.GlobalAtomicIAdd(ir.Imm64(output+40),ir.Imm32(1));
    for (u32 bound = 0; bound < 2; ++bound) {
        const u64 guest = virtual_base + bound * 65536;
        const u64 out = output + 48 + bound * 48;
        ir.WriteGlobal128(ir.Imm64(out), ir.LoadGlobal128(ir.Imm64(guest + 4)));
        ir.WriteGlobal128(ir.Imm64(out+16), ir.LoadGlobal128(ir.Imm64(guest + 4092)));
        ir.WriteGlobal64(ir.Imm64(out+32), ir.LoadGlobal64(ir.Imm64(guest + 4)));
        ir.WriteGlobal64(ir.Imm64(out+40), ir.LoadGlobal64(ir.Imm64(guest + 4092)));
    }
    ir.WriteGlobal32(ir.Imm64(output+144), ir.LoadGlobal32(ir.Imm64(virtual_base+65536)));
    ir.Epilogue();
    setenv("RX_VK_GP_LAYOUT","ps5",1);
    setenv("RX_VK_GP_TABLE",std::to_string(mode).c_str(),1);
    Shader::Backend::SPIRV::configure_offline_table();
    TestEnvironment env;
    Optimization::CollectShaderInfoPass(env, program);
    program.info.constant_buffer_descriptors.push_back({0,1});
    program.info.storage_buffers_descriptors.clear();
    program.info.storage_buffers_descriptors.push_back({0,0x40,1,true});
    program.info.storage_buffers_descriptors.push_back({0,0x50,1,false});
    if (mode == 2) program.info.storage_buffers_descriptors.push_back({0,0xff0,1,true});
    program.info.used_constant_buffer_types |= IR::Type::U32 | IR::Type::U32x2;
    Profile profile{};
    profile.supported_spirv=0x00010600;
    profile.support_int64=true;
    profile.unified_descriptor_binding=true;
    profile.support_descriptor_aliasing=true;
    profile.min_ssbo_alignment=256;
    RuntimeInfo runtime{};
    Backend::Bindings bindings{};
    setenv("RX_VK_GP_LAYOUT","ps5",1);
    setenv("RX_VK_GP_TABLE",std::to_string(mode).c_str(),1);
    Shader::Backend::SPIRV::configure_offline_table();
    save_module("execution"+std::to_string(mode)+(probe ? "-probe" : ""),EmitSPIRV(profile,runtime,program,bindings));
}
int main(int argc, char** argv) {
    if (argc != 2 && argc != 3) return 2;
    output_dir = argv[1];
    setenv("RX_VK_MISS_LOG","1",1);
    if (argc == 3) {
        setenv("RX_VK_BLOCK_PROBE","1",1);
        emit_execution_kernel(2, true);
        return 0;
    }
    for (int mode=0;mode<3;++mode) emit_execution_kernel(mode);
    for (Stage stage : {Stage::VertexB, Stage::Fragment, Stage::Compute, Stage::Task, Stage::Mesh})
        for (int mode = 0; mode <= 2; mode++)
            if (mode != 2 || (stage != Stage::Task && stage != Stage::Mesh)) check_table_loads(stage, mode, (std::to_string(int(stage)) + "-" + std::to_string(mode)).c_str());
}
