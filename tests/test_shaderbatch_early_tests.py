"""The portable shader exporter honors the same fragment flag as live and bake_ds."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block
ROOT = Path(__file__).resolve().parents[1]
s = (ROOT / 'gpu/shaderbatch.cpp').read_text()
if 'rt.force_early_z = fragment_tests_early(stages[idx], tr.tr->program.info.stores_frag_depth);' not in s:
    raise SystemExit('FAIL: portable fragment export omits the requested early depth/stencil tests')
prelude = r'''
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
using u8 = uint8_t; using u16 = uint16_t; using u32 = uint32_t; using u64 = uint64_t;
constexpr u32 kControlSize = 216, kControlMagic = 0x98761234, HeaderSize = 80, kAmpereHeader = 128;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr,"FAIL %d: %s\n",__LINE__,#x); std::exit(1); } } while(0)
'''
cases = r'''
SeedStage parse(u32 stage, bool flag) {
    std::vector<u8> blob(16 + 20 + kControlSize + 256);
    std::memcpy(blob.data(), "HKSEED01", 8);
    const u32 one = 1, bytes = 256;
    std::memcpy(blob.data()+12, &one, 4);
    std::memcpy(blob.data()+24, &stage, 4);
    std::memcpy(blob.data()+28, &kControlSize, 4);
    std::memcpy(blob.data()+32, &bytes, 4);
    u8* ctl = blob.data()+36;
    std::memcpy(ctl, &kControlMagic, 4);
    for (u32 at : {0x38,0x40,0x44}) std::memcpy(ctl+at, &bytes, 4);
    std::memcpy(ctl+0x56, &stage, 2);
    ctl[0x5b] = flag;
    std::vector<SeedStage> stages;
    std::vector<std::vector<u32>> programs;
    std::string why;
    CHECK(parse_seed(blob, stages, programs, why));
    CHECK(stages.size()==1 && stages[0].valid);
    return stages[0];
}
int main() {
    const bool on = std::getenv("RX_VK_EARLY_FRAGMENT_TESTS")[0]!='0';
    CHECK(fragment_tests_early(parse(1,true),false)==on);
    CHECK(!fragment_tests_early(parse(1,true),true));
    CHECK(!fragment_tests_early(parse(1,false),false));
    CHECK(!fragment_tests_early(parse(0,true),false));
    CHECK(!fragment_tests_early(parse(5,true),false));
    std::puts("PASS: portable exporter parses and applies early tests with the same exclusions");
}
'''
parts = [block(s,'struct SeedStage {')+';', block(s,'bool control_end('), block(s,'bool parse_seed('),
         block(s,'bool early_fragment_tests_on('), block(s,'bool fragment_tests_early(')]
with tempfile.TemporaryDirectory() as d:
    cpp, exe = Path(d)/'early.cpp', Path(d)/'early'
    cpp.write_text(prelude+'\n'.join(parts)+cases)
    subprocess.run(['g++','-std=c++20','-O1','-Wall','-Wextra','-Werror',str(cpp),'-o',str(exe)],check=True)
    for mode in ('1','0'):
        subprocess.run([str(exe)],env={**os.environ,'RX_VK_EARLY_FRAGMENT_TESTS':mode},check=True)
