"""Exercise the real upload budget decision without a GPU or game data.

Arrays and large material surfaces must be present on their first draw. Small
single-layer ASTC textures may still be deferred to preserve the upload budget.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block
ROOT = Path(__file__).resolve().parents[1]
PRELUDE = r'''
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <mutex>
#include <unordered_map>
struct Texture {
    uint32_t width = 64, height = 64, layers = 1;
    bool astc = true, uploaded = false, gpu_written = false;
    int format = 0, nvn_format = 0;
    uint64_t gpu = 0, guest_size = 0;
};
bool upload_defer_ok = true, area_loads = false;
bool in_area_load() { return area_loads; }   // (gpu/vk/area_load.h: behind a load's black screen)
std::atomic<int64_t> frame_upload_ns{21000000}, st_deferred{0}, st_deferred_frame{0};
bool env_on(const char*) { return false; }
bool is_bc(int) { return false; }
uint64_t evicted_key(uint64_t a, uint32_t, uint32_t, int) { return a; }
std::mutex from_memory_mu;
std::unordered_map<uint64_t, uint64_t> evicted_from_memory;
void logf(const char*, ...) {}
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); return 1; } } while (0)
'''
CASES = r'''
int main() {
    const bool enabled = std::atoi(std::getenv("RX_VK_UPLOAD_BUDGET_MS")) != 0;
    Texture t;
    CHECK(upload_defer(t) == enabled);
    area_loads = true;
    CHECK(!upload_defer(t));
    area_loads = false;
    CHECK(upload_defer(t) == enabled);
    t.layers = 2;
    CHECK(!upload_defer(t));
    t.layers = 1; t.width = t.height = 2048;
    CHECK(!upload_defer(t));
    t.width = t.height = 64; t.uploaded = true;
    CHECK(!upload_defer(t));
    t.uploaded = false; t.gpu_written = true;
    CHECK(!upload_defer(t));
    t.gpu_written = false; t.astc = false;
    CHECK(!upload_defer(t));
    t.astc = true; frame_upload_ns = 0;
    CHECK(!upload_defer(t));
    std::puts("PASS: material arrays/large surfaces upload immediately; small textures retain the budget, but while an area loads");
}
'''
s = (ROOT / 'gpu/vk/vk_texture.cpp').read_text()
helper = block(s, 'bool upload_never_put_off(') if 'bool upload_never_put_off(' in s else ''
with tempfile.TemporaryDirectory() as d:
    cpp, exe = Path(d) / 'defer.cpp', Path(d) / 'defer'
    cpp.write_text(PRELUDE + helper + '\n' + block(s, 'bool upload_defer(') + CASES)
    subprocess.run(['g++', '-std=c++20', '-O1', str(cpp), '-o', str(exe)], check=True)
    for budget in ('20', '0'):
        subprocess.run([str(exe)], env={**os.environ, 'RX_VK_UPLOAD_BUDGET_MS': budget,
                                      'RX_VK_REMADE_BUDGET_MS': '0'}, check=True)
