"""Verify capture defaults independently of shader answer selection."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / 'gpu/vk'
CAPTURE = 'RX_VK_CAPTURE'
HANDLES_LIVE = 'RX_VK_HANDLES_LIVE'
REGISTER_AT_ONCE = 'RX_VK_REGISTER_AT_ONCE'


FIXTURE_HEADERS = r'''
#include <cstdio>
#include "capture_policy.h"
#include "hyrule_env.h"
#include "shader_recompiler/shader_info.h"
#include "threaded_rendering.h"

namespace mkwvk {
void logf(const char*, ...) {}
bool menu_threaded_rendering();
void menu_init() {}
unsigned usable_cpus() { return 16; }
bool pools_mirrored() { return true; }
struct { int threaded_rendering = threaded::AUTO; } opts;
struct Stage { Shader::Info info; };
struct Program {
    struct Answer { uint16_t stage, desc; uint8_t type; bool image; };
    std::vector<Stage> stages;
};
'''


FIXTURE_MAIN = r'''
} // namespace mkwvk

int main(int argc, char** argv) {
    using namespace mkwvk;
    if (argc != 4) return 2;
    const bool expected_capture = std::atoi(argv[1]);
    const bool strict = std::atoi(argv[2]);
    const bool manual = std::atoi(argv[3]) == 1, row_off = std::atoi(argv[3]) == 2;
    if (manual) opts.threaded_rendering = threaded::ON;
    if (row_off) opts.threaded_rendering = threaded::OFF;
    const bool capture = capture_on();
    const bool threaded = menu_threaded_rendering();
    if (capture != expected_capture || threaded != ((expected_capture || manual) && !row_off)) {
        std::fprintf(stderr, "capture=%d, threaded=%d\n", capture, threaded);
        return 3;
    }

    Program program;
    auto& info = program.stages.emplace_back().info;
    Shader::TextureDescriptor texture{};
    texture.type = Shader::TextureType::ColorArray2D;
    texture.type_fixed = true;
    info.texture_descriptors.push_back(texture);
    texture.type_fixed = false;
    info.texture_descriptors.push_back(texture);
    texture.type_fixed = true;
    texture.is_depth = true;
    info.texture_descriptors.push_back(texture);

    Shader::ImageDescriptor image{};
    image.is_integer = true;
    image.format = Shader::ImageFormat::R32_UINT;
    info.image_descriptors.push_back(image);
    image.format = Shader::ImageFormat::R16_SINT;
    info.image_descriptors.push_back(image);

    struct Sample { bool image; uint16_t desc; uint8_t bound, canonical; };
    const Sample samples[] = {
        {false, 0, 2, 3}, {false, 0, 0x82, 0x83},   // fixed shape, integer bit retained
        {false, 0, 7, 7}, {false, 0, 8, 8},         // buffer and rectangle remain distinct
        {false, 1, 2, 2},                           // an instruction that asks about shape
        {false, 2, 0x82, 3},                        // float depth comparison
        {true, 0, 0, 0x80}, {true, 1, 0, 0},       // fixed UInt image, signed image
    };
    for (const auto& test : samples) {
        const auto actual = canonical_answer(program, {0, test.desc, 0, test.image}, test.bound);
        const auto wanted = strict ? test.bound : test.canonical;
        if (actual != wanted) {
            std::fprintf(stderr, "image=%d, descriptor=%u, bound=%u, actual=%u, expected=%u\n",
                         test.image, test.desc, test.bound, actual, wanted);
            return 4;
        }
    }
}
'''


RULES = r'''
#include <cstdio>
#include <random>
#include "capture_policy.h"
using namespace mkwvk::capture_policy;
#define CHECK(x) do { if (!(x)) { std::printf("%d: %s\n", __LINE__, #x); return 1; } } while (0)
int main() {
    constexpr uint64_t mb = 1 << 20, r = 768 * mb, b = 256 * mb;
    CHECK(kept_level(2000 * mb, r, b, 768 * mb) == 768 * mb && kept_level(1535 * mb, r, b, 768 * mb) == 256 * mb);
    CHECK(kept_level(1023 * mb, r, b, 256 * mb) == 128 * mb && kept_level(100 * mb, r, b, 768 * mb) == 32 * mb);
    CHECK(kept_level(1540 * mb, r, b, 256 * mb) == 256 * mb && kept_level(1664 * mb, r, b, 256 * mb) == 768 * mb);   // (up 128 MB later)
    CHECK(kept_level(1700 * mb, r, b, 32 * mb) == 768 * mb && kept_level(1100 * mb, r, b, 32 * mb) == 128 * mb);
    std::mt19937 rng(5);
    for (int round = 0; round < 20000; round++) {   // (both against a page at a time)
        constexpr int pages = 64;
        const auto ranges = [&](auto& v, bool whole) {
            uint64_t at = rng() % 4;
            while (at < pages) {
                const uint64_t end = std::min<uint64_t>(pages, at + 1 + rng() % 6);
                uint64_t lo = at * 4096, hi = end * 4096;
                if (!whole) lo += rng() % 4096, hi -= rng() % 4096;   // (a capture's range need not be whole pages)
                if (lo < hi) v.push_back({lo, hi});
                at = end + rng() % 5 + !whole;
            }
        };
        std::vector<std::array<uint64_t, 2>> all, out;
        std::vector<std::pair<uint64_t, uint64_t>> taken;
        ranges(all, true), ranges(taken, false);
        ranges_less(all, taken, out);
        for (size_t i = 0; i < out.size(); i++)
            CHECK(out[i][0] < out[i][1] && !(out[i][0] & 4095) && !(out[i][1] & 4095) && (!i || out[i - 1][1] <= out[i][0]));
        for (uint64_t p = 0; p < pages; p++) {
            const uint64_t lo = p * 4096, hi = lo + 4096;
            const auto meets = [&](const auto& v) { for (const auto& [x, y] : v) if (x < hi && lo < y) return true; return false; };
            CHECK(meets(out) == (meets(all) && !meets(taken)));
        }
    }
}
'''


class CapturePolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        directory = Path(temp.name)
        source = directory / 'capture.cpp'
        source.write_text(FIXTURE_HEADERS + '\n'.join((
            block((VK / 'vk_memory.cpp').read_text(), 'bool capture_on() {'),
            block((VK / 'vk_menu.cpp').read_text(), 'bool menu_threaded_rendering() {'),
            block((VK / 'vk_shader.cpp').read_text(), 'uint8_t canonical_answer('),
        )) + FIXTURE_MAIN)
        cls.executables = {}
        include_dirs = (VK, VK / 'compat', VK / 'eden', ROOT / 'gpu/compat')
        flags = ['-std=c++20', '-Wall', '-Wextra', '-Werror', *('-I' + str(d) for d in include_dirs)]
        for ps5 in (False, True):
            exe = directory / ('ps5' if ps5 else 'pc')
            definitions = ['-D__PROSPERO__'] if ps5 else []
            subprocess.run(['clang++', *flags, *definitions, str(source), '-o', str(exe)], check=True)
            cls.executables[ps5] = exe

    def check_policy(self, ps5, value, capture, strict, manual=False, diagnostic=None, turbo=None, replay=None):
        unset = (CAPTURE, HANDLES_LIVE, REGISTER_AT_ONCE, 'RX_VK_TURBO', 'RX_VK_ASYNC', 'RX_VK_LOW_SPEC', 'RX_VK_DUMP', 'RX_VK_BENCH')
        env = {name: value for name, value in os.environ.items() if name not in unset}
        if value is not None:
            env[CAPTURE] = value
        if diagnostic:
            env[diagnostic] = '1'
        if turbo is not None:
            env['RX_VK_TURBO'] = turbo
        if replay is not None:
            env['RX_VK_ASYNC'] = replay
        result = subprocess.run([str(self.executables[ps5]), str(int(capture)), str(int(strict)), str(int(manual))],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_platform_defaults_keep_canonical_answer_matching(self):
        self.check_policy(ps5=False, value=None, capture=True, strict=False)
        self.check_policy(ps5=True, value=None, capture=False, strict=False)

    def test_explicit_capture_values_and_diagnostic_modes(self):
        for ps5 in (False, True):
            for value, capture in (('0', False), ('1', True), ('2', True), ('off', False), ('-1', True), ('', False)):
                with self.subTest(ps5=ps5, value=value):
                    self.check_policy(ps5, value, capture, strict=not capture)
            for diagnostic in (HANDLES_LIVE, REGISTER_AT_ONCE):
                with self.subTest(ps5=ps5, diagnostic=diagnostic):
                    self.check_policy(ps5, None, capture=not ps5, strict=True, diagnostic=diagnostic)

    def test_manual_threaded_mode_stays_on_with_capture_off(self):
        self.check_policy(ps5=True, value=None, capture=False, strict=False, manual=True)
        self.check_policy(ps5=False, value='0', capture=False, strict=True, manual=True)

    def test_turbo_turns_capture_and_thread_on_and_keeps_canonical_matching(self):
        self.check_policy(ps5=True, value=None, capture=True, strict=False, turbo='1')
        for off in ('0', 'off', ''):
            self.check_policy(ps5=True, value=None, capture=False, strict=False, turbo=off)
        self.check_policy(ps5=True, value=None, capture=False, strict=False, turbo='1', replay='0')
        self.check_policy(ps5=True, value='0', capture=False, strict=True, turbo='1')
        # (the row at Off: nothing to capture for; and a mode Auto never runs in)
        self.check_policy(ps5=True, value=None, capture=False, strict=False, turbo='1', manual=2)
        self.check_policy(ps5=True, value=None, capture=False, strict=False, turbo='1', diagnostic='RX_VK_LOW_SPEC')

    def test_host_sets_nothing_without_turbo(self):
        host = (ROOT / 'host/hos_main.c').read_text()
        part = block(host, 'static void turbo_env_defaults(void) {')
        self.assertLess(part.index('return;'), part.index('setenv('))
        self.assertIn('!t || env_value_off(t)', part)
        self.assertNotIn(', 1);', part.replace('"1", 0);', ''))   # (a value of the player's is never written over)
        loader = block(host, 'static void load_hyrule_env(void) {')
        self.assertLess(loader.index('load_hyrule_env_file();'), loader.index('turbo_env_defaults();'))
        self.assertLess(loader.index('turbo_env_defaults();'), loader.index('ps5_env_defaults();\n    {'))

    def test_kept_captures_and_collected_ranges(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, exe = Path(tmp) / 'rules.cpp', Path(tmp) / 'rules'
            source.write_text(RULES)
            subprocess.run(['clang++', '-std=c++20', '-O1', '-Wall', '-Wextra', '-Werror', '-I' + str(VK), '-I' + str(VK / 'compat'),
                            str(source), '-o', str(exe)], check=True)
            result = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_host_loads_user_options_without_supplying_capture_override(self):
        host = (ROOT / 'host/hos_main.c').read_text()
        self.assertIsNone(re.search(r'\{\s*"RX_VK_CAPTURE"\s*,|setenv\(\s*"RX_VK_CAPTURE"', host))
        loader = block(host, 'static void load_hyrule_env(void) {')
        self.assertLess(loader.index('load_hyrule_env_file();'), loader.index('ps5_env_defaults();'))


if __name__ == '__main__':
    unittest.main()
