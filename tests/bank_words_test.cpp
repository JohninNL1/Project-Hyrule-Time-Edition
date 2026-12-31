// gpu/vk/bank_words.h against rules like vk_bank.cpp driver_bank_word's, and gpu/vk/handle_eval.h against the translator's own
// EvaluateHandleProgram, cut out of shader_info.h by tests/test_bank_words.py into handle_program_original.h
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <random>
#include <vector>
#include <utility>

#include "handle_program_original.h"
#include "bank_words.h"
#include "handle_eval.h"
#define CHECK(x) ((x) ? void() : (std::printf("%s:%d: %s\n", __FILE__, __LINE__, #x), std::exit(1)))

namespace {
struct Buf { uint64_t addr; uint64_t size; };
struct State {
    uint64_t serial;
    uint64_t tex[8][128], samp[8][128], img[8][32];
    Buf ubo[8][16], ssbo[8][16];
    uint32_t grid[3];
    uint32_t push_n;
    uint8_t push[256];
};
int asks = 0;
uint32_t rule(const State& s, int bank, int stage, uint32_t off) {   // (driver_bank_word's shape: copies, a layout by program, constants)
    asks++;
    if (bank == 2) {
        if (off & 7) return 0;
        if (off >= 0x568 && off < 0x568 + 8 * 128) return (uint32_t)s.samp[stage][(off - 0x568) / 8];
        if (off >= 0x168) return off < 0x168 + 8 * 128 ? (uint32_t)s.tex[stage][(off - 0x168) / 8] : 0;
        return 0;
    }
    const auto entry = [&](const Buf& b, uint32_t in) { return in == 0 ? (uint32_t)b.addr : in == 4 ? (uint32_t)(b.addr >> 32) : in == 8 ? (uint32_t)b.size : 0; };
    if (stage == 5) {
        const uint32_t push = (uint32_t)(s.serial % 5) * 16, ubo_at = 0x10 + push, ssbo_at = ubo_at + (uint32_t)(s.serial % 3) * 16;
        if (off < 0x10) return off < 12 ? s.grid[off / 4] : 0;
        if (off < ubo_at) {
            uint32_t v = 0;
            if (off - 0x10 + 4 <= s.push_n) std::memcpy(&v, s.push + (off - 0x10), 4);
            return v;
        }
        if (off < ssbo_at) return entry(s.ubo[5][(off - ubo_at) / 16], (off - ubo_at) % 16);
        return (off - ssbo_at) / 16 < 16 ? entry(s.ssbo[5][(off - ssbo_at) / 16], (off - ssbo_at) % 16) : 0;
    }
    if (off >= 0x110 && off < 0x210) return entry(s.ssbo[stage][(off - 0x110) / 16], (off - 0x110) % 16);
    return off == 0x610 ? 0x44fff000u : 0;
}
struct Ask { uint32_t operator()(const State& s, int bank, int stage, uint32_t off) const { return rule(s, bank, stage, off); } };
struct Fix { void operator()(State& probe, const State& s) const { probe.serial = s.serial, probe.push_n = 0; } };

void bank() {
    std::mt19937_64 rng(1);
    auto s = std::make_unique<State>();
    auto map = std::make_unique<bank_words::Map<State, Ask, Fix>>();
    int64_t read = 0;
    for (int round = 0; round < 400; round++) {
        uint32_t* const w = reinterpret_cast<uint32_t*>(s.get());
        for (size_t i = 0; i < sizeof(State) / 4; i++) w[i] = rng() % 4 ? (uint32_t)rng() : 0;   // (zeros too: a word equal to what is absent)
        s->serial = rng() % 700, s->push_n = (uint32_t)(rng() % 65) * 4;
        for (int k = 0; k < 2000; k++) {
            const int bank = rng() & 1 ? 2 : 0, stage = (int)(rng() % 8);
            const uint32_t off = (uint32_t)(rng() % (bank ? 0x280 : 0x220)) * 4;
            const int at = map->place(*s, bank, stage, off, s->serial, bank == 0 && stage == 5);
            CHECK(at != 0);
            if (at > 0) CHECK(map->word(*s, at) == rule(*s, bank, stage, off)), read++;
        }
    }
    CHECK(read > 100000 && map->wrong == 0);
}

constexpr uint32_t kOps = (uint32_t)Shader::HandleOp::Index + 1;
int takes(Shader::HandleOp op) {   // (the values an operation pops)
    using Op = Shader::HandleOp;
    switch (op) {
    case Op::Immediate: case Op::Cbuf: case Op::Load: case Op::Index: return 0;
    case Op::CbufDynamic: case Op::Storage: case Op::Neg: case Op::Not: case Op::LNot: case Op::Tee: return 1;
    case Op::Select: return 3;
    default: return 2;
    }
}
void programs() {
    std::mt19937 rng(2);
    const auto cbuf = [](uint32_t index, uint32_t off) -> uint32_t { return index * 0x9E3779B1u ^ off * 0x85EBCA6Bu; };
    const auto storage = [](uint32_t binding, uint32_t off) -> uint32_t { return binding * 0xC2B2AE35u + off; };
    int answered = 0, told = 0;
    for (int n = 0; n < 400000; n++) {
        std::vector<uint32_t> code;
        const bool valid = n % 4 != 0;
        int depth = 0;
        const int length = 1 + (int)(rng() % (n % 50 ? 24 : 200));
        for (int i = 0; i < length; i++) {
            uint32_t op = rng() % (kOps + (valid ? 0u : 3u));   // (past the last: malformed)
            if (valid && depth < takes(Shader::HandleOp(op))) op = (uint32_t)Shader::HandleOp::Immediate;
            code.push_back(op);
            switch (Shader::HandleOp(op)) {
            case Shader::HandleOp::Immediate: code.push_back(rng() % 3 ? rng() % 40 : rng()), depth++; break;
            case Shader::HandleOp::Cbuf: code.push_back(rng() % 8), code.push_back(rng() % 64 * 4), depth++; break;
            case Shader::HandleOp::CbufDynamic:
            case Shader::HandleOp::Storage: code.push_back(rng() % 8); break;
            case Shader::HandleOp::Tee: code.push_back(rng() % 270); break;
            case Shader::HandleOp::Load: code.push_back(rng() % 270), depth++; break;
            case Shader::HandleOp::Index: depth++; break;
            default: depth -= takes(Shader::HandleOp(op)) - 1;
            }
        }
        if (valid)
            for (; depth > 1; depth--) code.push_back((uint32_t)Shader::HandleOp::Xor);
        const uint32_t element = rng() % 64;
        const std::optional<uint32_t> want = Shader::EvaluateHandleProgram(code, cbuf, storage, element);
        uint32_t got = 1;
        CHECK(handle_eval::eval(code.data(), code.size(), cbuf, storage, element, got) == want.has_value());
        CHECK(got == want.value_or(0u) && handle_eval::run(code.data(), code.size(), cbuf, storage, element) == want.value_or(0u));
        answered += want.has_value();
        // (the short way, vk_draw_runs.h: a handle is not worked out again while every word this names is as it was. So a word that is read and not
        // named would leave a draw with another one's texture)
        std::vector<std::pair<uint32_t, uint32_t>> words;
        uint32_t buffers = 0;
        const bool known = handle_eval::inputs(code.data(), code.size(), [&](uint32_t index, uint32_t off) { words.push_back({index, off}); }, [&](uint32_t binding) { buffers |= 1u << binding % 32; });
        bool named = true;
        handle_eval::run(code.data(), code.size(),
                         [&](uint32_t index, uint32_t off) { named &= std::find(words.begin(), words.end(), std::pair(index, off)) != words.end(); return cbuf(index, off); },
                         [&](uint32_t binding, uint32_t off) { named &= (buffers >> binding % 32 & 1) != 0; return storage(binding, off); }, element);
        CHECK(!known || named);
        told += known;
    }
    CHECK(answered > 100000 && told > 50000);
}
}   // namespace

int main() {
    bank();
    programs();
    std::puts("ok");
}
