"""The translator's fixes from upstream that no other test covers: the mesh fallback's task workgroups (Longshot #3950), a mesh stage's own
per-primitive header (#3913), the water's front ID and depth (#4366), a double's low word from a constant buffer (#3815)."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / 'gpu/vk'
EDEN = VK / 'eden/shader_recompiler'


def cut(text, start, end):
    """The one stretch from start up to end"""
    assert text.count(start) == 1, (text.count(start), start)
    at = text.index(start)
    return text[at:text.index(end, at)]


CAPACITY = r'''
#include <cstdint>
using u32 = uint32_t;
using u64 = uint64_t;
%s
// (the far trees from Death Mountain's summit: up to 2896 task workgroups of 32 threads, 800 payload words)
static_assert(MeshFallbackTaskGroups(32, 800) == 5242);
static_assert(MeshFallbackTaskGroups(32, 32) == 16384);
// (never fewer than the slots held before, and no division by nothing)
static_assert(MeshFallbackTaskGroups(32, 100000) == 2048 && MeshFallbackTaskGroups(0, 0) == 65535);
static_assert(MeshFallbackPayloadBytes(32, 800) == (65536ull + 5242ull * 800) * 4);
static_assert(MESH_FALLBACK_RECORD_WORDS >= 842772u * 22u);   // (the ranch's floor grass)
int main() { return 0; }
'''

F2I = r'''
#include <cstdint>
#include <cstdio>
#include <vector>
#include "common/common_types.h"
#include "common/bit_field.h"
struct NotImplementedException { template <typename... A> explicit NotImplementedException(const char*, A&&...) {} };
namespace IR {
struct Value { int kind = 0; u32 at = 0; };   // (1 a number, 2 a constant buffer's word)
using U32 = Value; using F64 = Value;
struct Emitter {
    std::vector<Value> pair;
    U32 Imm32(u32 v) { return {1, v}; }
    U32 GetCbuf(const U32& binding, const U32& offset) { return {binding.at == 1 ? 2 : 0, offset.at}; }
    Value CompositeConstruct(const Value& a, const Value& b) { pair = {a, b}; return {}; }
    F64 PackDouble2x32(const Value& v) { return v; }
};
}
struct TranslatorVisitor { IR::Emitter ir; };
%s
int main() {
    TranslatorVisitor v;
    UnpackCbuf(v, (u64{2} << 20) | (u64{1} << 34));   // (c1[8])
    const auto& p = v.ir.pair;
    return p.size() == 2 && p[0].kind == 2 && p[0].at == 8 && p[1].kind == 2 && p[1].at == 12 ? 0 : 1;
}
'''


def main():
    cxx = shutil.which('clang++') or shutil.which('g++')
    if not cxx:
        print('SKIP: no C++ compiler'); return
    shader = (VK / 'vk_shader.cpp').read_text()
    spirv = (EDEN / 'backend/spirv/emit_spirv.h').read_text()
    f2i = (EDEN / 'frontend/maxwell/translate/impl/floating_point_conversion_integer.cpp').read_text()
    capacity = cut(spirv, 'constexpr u32 MESH_FALLBACK_CAPACITY', '// (hyrule) the records buffer')
    records = re.search(r'constexpr u32 MESH_FALLBACK_RECORD_WORDS = .*;', spirv).group(0)
    includes = ['-I' + str(d) for d in (VK / 'eden', VK / 'compat', ROOT / 'gpu/compat', ROOT / 'gpu/third_party/suyu')]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / 'cut').mkdir()
        (tmp / 'cut/mesh_primitive_header_parse.inc').write_text(
            cut(shader, '    if (st == 6 || st == 7) {\n        uint32_t w58, w60;', '    if (graphics && len <= hdr + 16) {'))
        (tmp / 'cut/mesh_primitive_header_given.inc').write_text(
            cut(shader, '        Env menv{s, mesh, Shader::Stage::Mesh};', '        auto mesh_t = translate(menv'))
        (tmp / 'cut/water_volume_setup.inc').write_text(
            cut(shader, '                frt.previous_stage_stores = vs->program.info.stores;', '                frt.force_early_z ='))
        (tmp / 'capacity.cpp').write_text(CAPACITY % (capacity + records))
        (tmp / 'f2i.cpp').write_text(F2I % cut(f2i, 'IR::F64 UnpackCbuf(', '\nvoid TranslateF2I('))
        ir = sorted((EDEN / 'frontend/ir').glob('*.cpp'))
        for name, sources in {'capacity': [tmp / 'capacity.cpp'], 'f2i': [tmp / 'f2i.cpp'],
                              'mesh_primitive_header': [ROOT / 'tests/mesh_primitive_header.cpp'],
                              'water_volume': [ROOT / 'tests/water_volume.cpp', *ir]}.items():
            exe = tmp / name
            subprocess.run([cxx, '-std=c++23', '-O1', '-w', '-I' + str(tmp), *includes, *map(str, sources), '-o', str(exe)], check=True)
            subprocess.run([str(exe)], check=True)
            print('ok', name)
    print('PASS: translator fixes')


if __name__ == '__main__':
    main()
