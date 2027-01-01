"""The settings menu's Button guide: the page as the console draws it (gpu/headset/button_guide.h) with the real Dear ImGui and the real pictures. Every
ring is on the controller, every text fits at every menu size, and the keys go where they say. An argument: a folder for pictures of its pages."""
from pathlib import Path
import os, platform, re, runpy, subprocess, sys, tempfile
ROOT = Path(__file__).resolve().parents[1]
SYMBOLS = runpy.run_path(str(ROOT / 'tests/test_menu_symbols.py'))['FIXTURE']
CODE = SYMBOLS[:SYMBOLS.index('int main(')].replace('(1 - al) + col[j] * al', '(1 - al) + col[j] * (t->Format == ImTextureFormat_Alpha8 ? 1 : tex[j] / 255.0f) * al').replace('#include "vk_ui.h"', '#include <cstring>\n#include <set>\n#include <string>\n#include "vk_ui.h"\n#include "startup_loading_asset.h"\n#include "../headset/button_guide.h"') + r'''
using namespace guide;
static loading_ui::Artwork art;
static int alpha_at(const Mark& m) { const int x = m.x * int(art.width) / 1000, y = (m.picture * kHeight) + m.y * kHeight / 1000; return art.rgba[(size_t(y) * art.width + x) * 4 + 3]; }
int main(int argc, char** argv) {
    assert(loading_ui::read_artwork(argv[1], art) && art.width == kWidth && art.height == kHeight * kPictures);
    std::set<std::string> said;
    for (const Controller& c : kControllers) {
        assert(c.n >= 3 && c.n <= kMostTopics);
        for (int t = 0; t < c.n; t++) {
            assert(c.topics[t].n >= 1 && c.topics[t].n <= kMostActions);
            for (int i = 0; i < c.topics[t].n; i++) {
                const Action& a = c.topics[t].actions[i];
                for (const char* text : {a.what, a.button, a.how}) for (const char* p = text; *p; p++) assert(*p >= 32 && *p < 127);   // (what the menu's letters are made for)
                assert(said.insert(std::string(c.name) + c.topics[t].name + a.what).second && a.how[strlen(a.how) - 1] == '.');
                for (const Mark& m : a.marks) {
                    if (!m.r) continue;
                    if (alpha_at(m) < 250) { printf("%s, %s: the ring %s is beside the controller\n", c.name, a.what, m.name); return 1; }
                    assert(m.picture == a.marks[0].picture && (m.picture < kSense) == (&c == &kControllers[0]));
                }
            }
        }
    }
    // the keys: round and round in a topic, and through the topics and the controllers; another topic starts at its first line
    State s; const int n = kControllers[0].topics[0].n;
    assert(!step(s, 0, 0, 0) && step(s, -1, 0, 0) && s.action == n - 1 && step(s, 1, 0, 0) && s.action == 0 && step(s, 1, 0, 0) && s.action == 1);
    assert(step(s, 0, 1, 0) && s.topic == 1 && s.action == 0); assert(step(s, 0, -1, 0) && step(s, 0, -1, 0) && s.topic == kControllers[0].n - 1);
    assert(step(s, 0, 0, 1) && s.controller == 1 && s.topic == 0 && s.action == 0 && step(s, 0, 0, 1) && s.controller == 0 && step(s, 0, 0, -1) && s.controller == 1);

    ImGui::CreateContext(); ImGuiIO& io = ImGui::GetIO(); io.IniFilename = nullptr, io.BackendFlags |= ImGuiBackendFlags_RendererHasTextures;
    ui::Fonts fonts{io.Fonts->AddFontFromFileTTF(argv[2], 18.0f), io.Fonts->AddFontFromFileTTF(argv[3], 18.0f), io.Fonts->AddFontFromFileTTF(argv[4], 18.0f)}; const char* folder = argc > 5 ? argv[5] : nullptr;
    ImTextureData picture; picture.Create(ImTextureFormat_RGBA32, int(art.width), int(art.height)); memcpy(picture.GetPixels(), art.rgba.data(), art.rgba.size());
    const auto page = [&](const State& at, int H, int size, bool with, bool draw) {   // (what did not fit, if anything)
        const int W = H * 16 / 9; io.DisplaySize = ImVec2(float(W), float(H)); std::string wrong; std::vector<unsigned char> img;
        for (int frame = 0; frame < (draw ? 2 : 1); frame++) {
            ImGui::NewFrame(); ui::Ctx c{ImGui::GetForegroundDrawList(), fonts, 1, float(W), float(H), 0, true}; c.confirm_dot = 3, c.back_dot = 1, c.symbols = true; c.s = ui::unit(float(H), size, &c.safe);
            if (draw) c.d->AddRectFilled(ImVec2(0, 0), ImVec2(float(W), float(H)), ui::rgba(8, 5, 2, ui::kDimAlpha));
            const float hh = std::max(58 * c.s, c.safe + 40 * c.s); ui::banner(c, hh); ui::text_mid_centre(c, fonts.heading, 24 * c.s, W * .5f, hh * .5f + c.s, ui::kBannerInk, "Button guide");
            wrong = guide::draw(c, hh, at, with ? &picture : nullptr); ImGui::Render();
        }
        if (draw) { img = paint(ImGui::GetDrawData()->CmdLists[0], W, H); char name[300]; snprintf(name, sizeof name, "%s/%d-%d-%d-size%d.ppm", folder, at.controller, at.topic, at.action, size); FILE* f = fopen(name, "wb"); fprintf(f, "P6 %d %d 255\n", W, H), fwrite(img.data(), 1, img.size(), f), fclose(f); }
        return wrong;
    };
    int pages = 0;
    for (int size = 1; size <= 3; size++) for (int H : {720, 1080, 2160}) for (int c = 0; c < 2; c++) for (int t = 0; t < kControllers[c].n; t++) for (int a = 0; a < kControllers[c].topics[t].n; a++) {
        const std::string wrong = page({c, t, a}, H, size, a & 1, false); pages++;
        if (!wrong.empty()) { printf("size %d at %d lines, %s, %s: does not fit: %s\n", size, H, kControllers[c].name, kControllers[c].topics[t].actions[a].what, wrong.c_str()); return 1; }
    }
    if (folder) for (const State& s : {State{0, 0, 2}, State{0, 1, 5}, State{0, 2, 2}, State{1, 0, 3}, State{1, 1, 0}, State{1, 2, 3}}) page(s, 1080, 2, true, true);
    if (folder) page({1, 1, 3}, 1080, 3, true, true), page({0, 0, 0}, 1080, 2, false, true);
    printf("PASS: the Button guide: %zu lines for two controllers, every ring on its button, %d pages without a text that does not fit\n", said.size(), pages);
}
'''
def between(text, start, end):
    i = text.index(start); return text[i:text.index(end, i) + len(end)]
def menu():
    text = (ROOT / 'gpu/vk/vk_menu.cpp').read_text(); table = between(text, '\nRow rows[] = {', '\n};')
    controls = re.findall(r'\{TAB_CONTROLS, "([^"]+)"', table); assert controls[0] == 'Button guide'
    # the first line of the Controls tab, let through beside the PS5's list of rows (a header the prepared shaders are bound to), and only while the buttons are the ones it tells of
    assert '!is_guide_row(rows[k])' in between(text, 'void ps5_rows_find() {', '\n}\n') and '(!is_guide_row(rows[i]) || guide_here())' in between(text, 'bool row_shown(int i) {', '\n}\n')
    assert 'opts.pad_layout == 2' in between(text, 'bool guide_here() {', '\n}\n')
    tick = between(text, '\nvoid menu_tick() {', '\n}\n'); opens = tick.index('press[7] && is_guide_row(r)'); assert opens < tick.index('press[7] && !r.value && can_bind()')
    keys = tick[tick.index('open_now.load() && page == kGuidePage'):]; assert keys.index('if (press[5]) page = 0') < keys.index('guide::step(guide_at, press[2] - press[1], press[4] - press[3], tab_right - tab_left)')
    assert 'else if (page == kGuidePage) draw_guide(k);' in between(text, '\nvoid draw_menu(ui::Ctx& c) {', '\n}\n')
    # its pictures: read on a thread of their own and shown once the graphics chip has them
    ui = (ROOT / 'gpu/vk/vk_imgui.cpp').read_text(); get = between(ui, '\nImTextureData* controller_pictures() {', '\n}\n')
    assert 'std::thread(' in get and '"loading/controllers.rgba"' in get and 'Status == ImTextureStatus_OK ?' in get and 'ImTextureData* controller_pictures();' in (ROOT / 'gpu/headset/button_guide.h').read_text()
    # the build's own line, done as it stands there: after the logo's, and what it makes is the whole picture
    build = (ROOT / 'ps5/build.py').read_text(); line = re.search(r'\n +(loading_assets\["stage_artwork"\]\([^\n]*"controllers\.png"[^\n]*)', build); assert line and build.index('"logo.rgba"') < line.start()
    with tempfile.TemporaryDirectory() as app:
        exec(line[1], {'os': os, 'ROOT': str(ROOT), 'app': app, 'loading_assets': runpy.run_path(str(ROOT / 'ps5/loading_assets.py'))})
        assert (Path(app) / 'loading/controllers.rgba').stat().st_size == 16 + 1600 * 960 * 4 * 4
    # Create is the console's own button, for its menu of pictures and films: nothing we tell a player to press is on it
    for told in ('gpu/headset/button_guide.h', 'docs/headset.md', 'docs/menu-settings.md', 'README.md'):
        for line in (ROOT / told).read_text().splitlines(): assert not re.search(r'"Create|\*\*Create\*\*|Create \+|\+ Create', line), (told, line[:160])
    credits = (ROOT / 'docs/credits.md').read_text(); assert 'AHarmlessPotato' in credits and 'creativecommons.org/licenses/by/4.0' in credits   # (its licence asks for the name)
def main():
    if not os.environ.get('GUIDE_PAGES_ONLY'): menu()
    fonts = [ROOT / 'third_party/fonts/libertinus' / n for n in ('LibertinusSans-Regular.ttf', 'LibertinusSans-Bold.ttf', 'LibertinusSerif-Semibold.ttf')]
    with tempfile.TemporaryDirectory() as d:
        d = Path(d); art = d / 'controllers.rgba'; runpy.run_path(str(ROOT / 'ps5/loading_assets.py'))['stage_artwork'](ROOT / 'assets/controllers.png', art)
        src, exe, imgui = d / 'f.cpp', d / 'f', ROOT / 'third_party/imgui'; src.write_text(CODE)
        deps = Path(os.environ.get('PS5_DEPS') or ROOT / 'deps') / 'cpm'
        headers = [p for n in ('vulkanheaders', 'vulkanmemoryallocator', 'spirv-headers') for p in sorted(deps.glob(n + '/*/include'))]
        flags = ['-std=c++23', '-O1', '-w', '-D_GNU_SOURCE', '-DVK_NO_PROTOTYPES', '-D_Static_assert=static_assert', *([] if platform.machine() in ('x86_64', 'AMD64') else ['-D__builtin_ia32_pause()=0'])] + [f'-I{p}' for p in (ROOT / 'host/posix', ROOT / 'gpu/vk', ROOT / 'gpu/vk/compat', ROOT / 'gpu/compat', imgui, *headers)]
        subprocess.run([os.environ.get('CXX', 'c++'), *flags, src, *(imgui / n for n in ('imgui.cpp', 'imgui_draw.cpp', 'imgui_tables.cpp', 'imgui_widgets.cpp')), '-o', exe], check=True)
        r = subprocess.run([exe, art, *fonts, *sys.argv[1:2]], capture_output=True, text=True); print((r.stdout + r.stderr[-600:]).strip()); sys.exit(r.returncode and 1)
if __name__ == '__main__': main()
