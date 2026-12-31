"""The menu's button prompts on a PlayStation controller: the real drawing code (gpu/vk/vk_ui.h) with the real Dear ImGui, and Cross confirms."""
from pathlib import Path
import os, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[1]
FIXTURE=r'''
#include <cassert>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "vk_ui.h"
namespace i18n { const char* tr(const char* s) { return s; } }
namespace mkwvk::i18n { const char* tr(const char* s) { return s; } }
using namespace mkwvk;
static std::vector<unsigned char> paint(const ImDrawList* d, int w, int h) {   // (the draw list's triangles, the font's texture sampled)
    std::vector<float> f(w * h * 3, 0.1f);
    for (const ImDrawCmd& cmd : d->CmdBuffer) {
        ImTextureData* t = cmd.TexRef._TexData;
        for (unsigned i = 0; i + 2 < cmd.ElemCount; i += 3) {
            const ImDrawVert* v[3];
            for (int k = 0; k < 3; k++) v[k] = &d->VtxBuffer[cmd.VtxOffset + d->IdxBuffer[cmd.IdxOffset + i + k]];
            const ImVec2 a = v[0]->pos, b = v[1]->pos, c = v[2]->pos;
            const float area = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
            if (area == 0) continue;
            for (int y = std::max(0, (int)std::min({a.y, b.y, c.y})); y <= std::min(h - 1, (int)std::max({a.y, b.y, c.y})); y++)
                for (int x = std::max(0, (int)std::min({a.x, b.x, c.x})); x <= std::min(w - 1, (int)std::max({a.x, b.x, c.x})); x++) {
                    const float px = x + 0.5f, py = y + 0.5f;
                    const float q = ((c.x - b.x) * (py - b.y) - (c.y - b.y) * (px - b.x)) / area, r = ((a.x - c.x) * (py - c.y) - (a.y - c.y) * (px - c.x)) / area, s = 1 - q - r;
                    if (q < 0 || r < 0 || s < 0) continue;
                    const float k[3] = {q, r, s};
                    float u = 0, vv = 0, col[4] = {};
                    for (int n = 0; n < 3; n++) {
                        u += k[n] * v[n]->uv.x, vv += k[n] * v[n]->uv.y;
                        for (int j = 0; j < 4; j++) col[j] += k[n] * ((v[n]->col >> (8 * j)) & 255) / 255.0f;
                    }
                    const int tx = std::clamp((int)(u * t->Width), 0, t->Width - 1), ty = std::clamp((int)(vv * t->Height), 0, t->Height - 1);
                    const unsigned char* tex = (const unsigned char*)t->GetPixelsAt(tx, ty);
                    const float al = col[3] * (t->Format == ImTextureFormat_Alpha8 ? tex[0] : tex[3]) / 255.0f;
                    for (int j = 0; j < 3; j++) f[(y * w + x) * 3 + j] = f[(y * w + x) * 3 + j] * (1 - al) + col[j] * al;
                }
        }
    }
    std::vector<unsigned char> out(f.size());
    for (size_t i = 0; i < f.size(); i++) out[i] = (unsigned char)(std::clamp(f[i], 0.0f, 1.0f) * 255 + 0.5f);
    return out;
}
int main(int argc, char** argv) {
    int confirm, back;
    menu_keys::confirm_back(atoi(argv[1]), atoi(argv[2]), &confirm, &back);   // (the profiles' pad_a and pad_b)
    assert(confirm == menu_keys::kSouth && back == menu_keys::kEast);
    assert(menu_keys::symbol(menu_keys::dot(confirm)) == menu_keys::kCross && menu_keys::symbol(menu_keys::dot(back)) == menu_keys::kCircle);
    assert(menu_keys::symbol(menu_keys::dot(menu_keys::kNorth)) == menu_keys::kTriangle && menu_keys::symbol(menu_keys::dot(menu_keys::kWest)) == menu_keys::kSquare);
    ImGui::CreateContext();
    ImGuiIO& io = ImGui::GetIO();
    io.IniFilename = nullptr, io.BackendFlags |= ImGuiBackendFlags_RendererHasTextures;
    const int W = 1500, H = 300;
    io.DisplaySize = ImVec2(W, H);
    ImFont* font = io.Fonts->AddFontDefaultVector();
    std::vector<unsigned char> img, plain;
    for (int symbols = 1; symbols >= 0; symbols--) {
        for (int frame = 0; frame < 2; frame++) {   // (the first bakes the glyphs)
            ImGui::NewFrame();
            ui::Ctx c{ImGui::GetForegroundDrawList(), {font, font, font}, 2.2f, (float)W, (float)H, 0, true};
            c.confirm_dot = menu_keys::dot(confirm), c.back_dot = menu_keys::dot(back), c.symbols = symbols != 0;
            const ui::Prompt a[] = {{ui::kUpDown, "Move"}, {ui::kTabs, "Section"}, {ui::kConfirm, "Travel"}, {ui::kBack, "Back"}}, b[] = {{ui::kPaste, "Paste"}, {ui::kCompact, "Compact"}, {ui::kAddChar, "Add"}, {ui::kRemoveChar, "Remove"}};
            const float wide = ui::prompts(c, ImVec2(30, 40), a, 4, false);
            assert(ui::prompts(c, ImVec2(30, 40), a, 4, true) == wide && wide < W - 60);   // (measured as drawn)
            ui::prompts(c, ImVec2(30, 170), b, 4, true);
            ImGui::Render();
        }
        (symbols ? img : plain) = paint(ImGui::GetDrawData()->CmdLists[0], W, H);
    }
    assert(img != plain);
    if (argc > 3) {
        FILE* f = fopen(argv[3], "wb");
        fprintf(f, "P6 %d %d 255\n", W, H * 2), fwrite(img.data(), 1, img.size(), f), fwrite(plain.data(), 1, plain.size(), f), fclose(f);
    }
    puts("PASS: the PlayStation symbols in the menu's prompts, Cross confirms and Circle goes back");
}
'''


def main():
    pads=set()
    for ini in sorted((ROOT/'PREMADE-PROFILES').glob('*.ini')):
        o=dict(l.split('=',1) for l in ini.read_text().splitlines() if '=' in l)
        assert o['layout_preset']=='2' and o['button_prompts']=='4' and (o['pad_x'],o['pad_y'])==('3','2'),ini.name
        pads.add((o['pad_a'],o['pad_b']))
    assert pads=={('0','1')},pads   # A on Cross, B on Circle
    with tempfile.TemporaryDirectory() as d:
        src,exe,imgui=Path(d)/'f.cpp',Path(d)/'f',ROOT/'third_party/imgui'
        src.write_text(FIXTURE)
        deps=Path(os.environ.get('PS5_DEPS') or ROOT/'deps')/'cpm'
        headers=[p for n in ('vulkanheaders','vulkanmemoryallocator','spirv-headers') for p in sorted(deps.glob(n+'/*/include'))]
        flags=['-std=c++23','-O1','-w','-D_GNU_SOURCE','-DVK_NO_PROTOTYPES']+[f'-I{p}' for p in (ROOT/'host/posix',ROOT/'gpu/vk',ROOT/'gpu/vk/compat',ROOT/'gpu/compat',imgui,*headers)]
        subprocess.run([os.environ.get('CXX','c++'),*flags,src,*(imgui/n for n in ('imgui.cpp','imgui_draw.cpp','imgui_tables.cpp','imgui_widgets.cpp')),'-o',exe],check=True)
        subprocess.run([exe,*pads.pop(),*sys.argv[1:2]],check=True)


if __name__=='__main__':main()
