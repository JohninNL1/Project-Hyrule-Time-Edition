"""The PS5's Picture mode: each mode's switches are those of the profile tried on a console, none needs another prepared package, and
the menu shows only rows it has (host/ps5_picture_mode.h, host/ps5/picture_mode.c, gpu/vk/ps5_menu_rows.h)."""
from pathlib import Path
import os, re, runpy, subprocess, tempfile
ROOT=Path(__file__).resolve().parents[1]
PRINT=r'''
#include <stdio.h>
#include "host/ps5_picture_mode.h"
static void show(const char *n, const char *v) { printf("%s=%s\n", n, v); }
int main(void) {
    for (int i = 0; i < HOS_PICTURE_N; i++) {
        printf("mode=%d\nname=%s\nshare=%d\nmade=%d\nnative=%d\n", i, hos_picture_modes[i].name, hos_picture_modes[i].share, hos_picture_modes[i].made, hos_picture_modes[i].native);
        hos_picture_mode_switches(i, show);
    }
    return 0;
}
'''
# the Render resolution row's steps on this console
STEPS=r'''
#include <cassert>
#include <cstdio>
#include <cstring>
#include "gpu/vk/ps5_menu_rows.h"
#include "gpu/vk/upscaler_rows.h"
using namespace mkwvk;
int main() {
    int last = 0;
    for (int v : ps5_menu::kRender) { const int p = upscaler_rows::percent(v); assert(p > last); std::printf("%d ", last = p); }
    // Right is a larger 3D, Left a smaller, and both stop at the ends; a value that is no step (0, the game's own dynamic size) goes on from half
    int v = 4; v = ps5_menu::render_step(v, 1); assert(upscaler_rows::percent(v) == 58);
    for (int i = 0; i < 20; i++) v = ps5_menu::render_step(v, 1); assert(upscaler_rows::percent(v) == 100);
    for (int i = 0; i < 20; i++) v = ps5_menu::render_step(v, -1); assert(upscaler_rows::percent(v) == 33);
    assert(upscaler_rows::percent(ps5_menu::render_step(0, 1)) == 58 && ps5_menu::render_known(4) && !ps5_menu::render_known(0) && !ps5_menu::render_known(99) && !ps5_menu::render_known(-1));
    // what it says: the mode's own, sharper, softer
    const char *own = ps5_menu::render_hint(4, 4), *up = ps5_menu::render_hint(2, 4), *down = ps5_menu::render_hint(7, 4);
    assert(own && up && down && std::strcmp(own, up) && std::strcmp(up, down) && std::strcmp(own, down) && !std::strcmp(ps5_menu::render_hint(1, 1), own));
    return 0;
}
'''
# the start itself: the saved mode, else the title's own file, else 4K at 60, which only a title with the console's own upscaler has; read once, and over what the file set
START=r'''
#include <assert.h>
#include <stdarg.h>
#include "host/ps5/picture_mode.c"
static char saved[64];
static int chosen;
void hos_options_choose(int argc, char **argv) { (void)argv; assert(argc == 0); chosen++; }
const char *hos_options_file(void) { return saved; }
void test_log(const char *f, ...) { (void)f; }
static void save(const char *path, const char *text) { FILE *f = fopen(path, "w"); assert(f); fputs(text, f); fclose(f); }
int main(int argc, char **argv) {
    assert(argc == 3);
    strcpy(saved, "saved.ini");
    hos_ps5_picture_mode();
    assert(!chosen && !getenv("HOS_PICTURE_MODE_RUN"));   /* (a fixed profile: nothing) */
    setenv("HOS_PICTURE_MODE", "menu", 1), setenv("HOS_OUTPUT_RES", "640x360", 1);
    if (argv[1][0] != '-') save(saved, argv[1]);
    if (argv[2][0] != '-') save("hyrule_options.ini", argv[2]);
    hos_ps5_picture_mode();
    printf("%s %s\n", getenv("HOS_PICTURE_MODE_RUN"), getenv("HOS_OUTPUT_RES"));
    save(saved, "picture_mode=0\n");   /* (another one chosen in play) */
    hos_ps5_picture_mode();
    printf("%s %s\n", getenv("HOS_PICTURE_MODE_RUN"), getenv("HOS_OUTPUT_RES"));
    return 0;
}
'''


def settings(path):
    return dict(l.strip().split('=',1) for l in path.read_text().splitlines() if '=' in l and not l.lstrip().startswith('#'))


def main():
    cc=os.environ.get('CC','cc'); profiles=ROOT/'PREMADE-PROFILES'
    with tempfile.TemporaryDirectory() as d:
        d=Path(d); (d/'p.c').write_text(PRINT)
        subprocess.run([cc,'-std=gnu11','-Wall','-Werror','-I',ROOT,d/'p.c','-o',d/'p'],check=True)
        modes=[dict(l.split('=',1) for l in ('mode='+b).splitlines()) for b in subprocess.run([d/'p'],check=True,capture_output=True,text=True).stdout.split('mode=')[1:]]
        # (host headers the console has: stand-ins, so that the real picture_mode.c is what runs)
        (d/'inc').mkdir(); (d/'inc/windows.h').write_text('#pragma once\ntypedef unsigned DWORD;\n#define MAX_PATH 260\n')
        text=START.replace('#include "host/ps5/picture_mode.c"',re.sub(r'#include "\.\./(hos|hos_paths|options_path)\.h"\n','',(ROOT/'host/ps5/picture_mode.c').read_text())
            .replace('#include "../ps5_console_policy.h"\n','#include "host/ps5_console_policy.h"\nstatic int test_model(void) { const char *e = getenv("TEST_MODEL"); return !e || !*e || !strcmp(e, "base") ? 1 : !strcmp(e, "pro") ? 2 : 0; }\nint hos_ps5_console_model(void) { return test_model(); }\n')
            .replace('#include "../ps5_vr_picture.h"\n','#include "host/ps5_vr_picture.h"\nstatic int test_usb(void) { const char *e = getenv("TEST_USB"); return e ? atoi(e) : 0; }\nstatic int (*volatile hos_headset_connected)(void) = test_usb;\n')
            .replace('extern int hos_headset_connected(void) __attribute__((weak));\n','')
            .replace('#include "../ps5_picture_mode.h"','#include "host/ps5_picture_mode.h"\nvoid hos_options_choose(int, char **); const char *hos_options_file(void); void test_log(const char *, ...);\n#define hos_log test_log\n'
                     'static DWORD hos_game_path_a(char *b, DWORD n) { return (DWORD)snprintf(b, n, "./eboot.bin"); }'))
        (d/'s.c').write_text(text)
        subprocess.run([cc,'-std=gnu11','-D_GNU_SOURCE','-Wall','-Werror','-Wno-format-truncation','-I',ROOT,'-I',d/'inc',d/'s.c','-o',d/'s'],check=True)
        for saved,own,qssr,off,want in (('vsync=1\npicture_mode=2\n','picture_mode=3\n',1,0,'2 2560x1440'),('-','picture_mode=1\n',1,0,'1 2560x1440'),
                               ('-','-',1,0,'5 3840x2160'),('picture_mode=9\n','-',1,0,'5 3840x2160'),('picture_mode=4\n','-',1,0,'4 3840x2160'),('picture_mode=3\n','picture_mode=4\n',1,0,'3 3840x2160'),
                               # (without the console's upscaler, or with it left out, 60 at 4K is out of reach: the 30)
                               ('-','-',0,0,'3 3840x2160'),('picture_mode=4\n','-',0,0,'3 3840x2160'),('-','picture_mode=4\n',0,0,'3 3840x2160'),('picture_mode=4\n','-',1,1,'3 3840x2160'),
                               ('picture_mode=0\n','-',0,0,'0 1920x1080'),
                               ('picture_mode=5\n','-',1,0,'5 3840x2160'),('picture_mode=5\n','-',0,0,'3 3840x2160'),('picture_mode=5\n','-',1,1,'3 3840x2160')):
            with tempfile.TemporaryDirectory() as w:
                if qssr: (Path(w)/'psml').mkdir(); (Path(w)/'psml/libScePsmlMfsr2b.prx').write_bytes(b'x')
                env={k:v for k,v in os.environ.items() if k!='RX_VK_QSSR'}
                out=subprocess.run([d/'s',saved,own],check=True,capture_output=True,text=True,cwd=w,env=dict(env,RX_VK_QSSR='0') if off else env).stdout.split('\n')
                assert out[0]==out[1]==want,(saved,own,qssr,off,out)
        # PS5 Pro uses system PSSR without the QSSR module and ignores RX_VK_QSSR; an unknown console has no native route
        for model,off,saved,want in (('pro',0,'-','5 3840x2160'),('pro',1,'-','5 3840x2160'),('pro',0,'picture_mode=4\n','4 3840x2160')):
            with tempfile.TemporaryDirectory() as w:
                env=dict({k:v for k,v in os.environ.items() if k!='RX_VK_QSSR'},TEST_MODEL=model)
                if off: env['RX_VK_QSSR']='0'
                out=subprocess.run([d/'s',saved,'-'],check=True,capture_output=True,text=True,cwd=w,env=env).stdout.split('\n')
                assert out[0]==out[1]==want,(model,off,saved,out)
        with tempfile.TemporaryDirectory() as w:
            env=dict({k:v for k,v in os.environ.items() if k!='RX_VK_QSSR'},TEST_MODEL='unknown')
            out=subprocess.run([d/'s','picture_mode=4\n','-'],check=True,capture_output=True,text=True,cwd=w,env=env).stdout.split('\n')
            assert out[0]==out[1]=='3 3840x2160',out
        # the VR picture: its size is the game's whole picture when a headset is connected at the start (or that cannot be known and it was chosen); the TV's else
        for saved,usb,want in (('-','1','5 3840x2160'),('vr_picture=0\n','1','5 2560x1440'),('vr_picture=1\n','1','5 2560x1440'),('vr_picture=2\n','1','5 3840x2160'),
                               ('picture_mode=0\nvr_picture=3\n','1','0 3840x2160'),('vr_picture=0\n','0','5 3840x2160'),('vr_picture=1\n','-1','5 2560x1440'),
                               ('picture_mode=0\n','-1','0 1920x1080'),('picture_mode=0\n','0','0 1920x1080'),('vr_picture=7\n','1','5 3840x2160')):
            with tempfile.TemporaryDirectory() as w:
                (Path(w)/'psml').mkdir(); (Path(w)/'psml/libScePsmlMfsr2b.prx').write_bytes(b'x')
                env=dict({k:v for k,v in os.environ.items() if k!='RX_VK_QSSR'},TEST_USB=usb)
                out=subprocess.run([d/'s',saved,'-'],check=True,capture_output=True,text=True,cwd=w,env=env).stdout.split('\n')
                assert out[0]==out[1]==want,('vr',saved,usb,out)
        assert [m['name'] for m in modes]==['1080p 60 fps upscaled','1440p 30 fps native','1440p 60 fps framegen','4K 30 fps upscaled','4K 60 fps upscaled','4K 60 fps framegen']
        vram=re.search(r'\{"RX_VK_VRAM_MB", "(\d+)"\}',(ROOT/'host/hos_main.c').read_text()).group(1)
        base=settings(profiles/'PS5.txt'); opts=settings(profiles/'PS5.ini'); info=('mode','name','share','made','native')
        switches=[{k:v for k,v in m.items() if k not in info} for m in modes]
        assert base['HOS_PICTURE_MODE']==base['HOS_DYNRES']==base['HOS_RES_SCALE']=='menu' and base['HOS_OPTIONS_PROFILE']=='ps5'
        assert not set(base)&set().union(*switches),'the file sets nothing the mode decides'
        # a picture smaller than the display is fitted by Catmull-Rom, never by FSR1 (the user, 2026-12-31): its output is linear light in 8 bits, which
        # leaves 14 of the 64 darkest levels. For the run, over what an earlier version saved (upscaling=3)
        assert all(s['RX_VK_UPSCALE']=='1' for s in switches),'no Picture mode uses FSR1'
        # the three modes there was a profile for: the same switches and shares as that profile, which a console has run
        for i,name in ((0,'1080P-FSR4-60'),(3,'4K-FSR4-30'),(2,'1440P-FSR4-FG60')):
            old=settings(profiles/f'{name}.txt'); now={**base,**switches[i]}; now.pop('RX_VK_UPSCALE')
            old.setdefault('RX_VK_VRAM_MB',vram)   # (what the console's defaults give a profile that does not name it)
            assert {k:v for k,v in now.items() if k not in ('HOS_PICTURE_MODE','HOS_OPTIONS_PROFILE')}=={k:v for k,v in old.items() if k!='HOS_OPTIONS_PROFILE'},name
            assert modes[i]['share']==settings(profiles/f'{name}.ini')['resolution'],name
        assert all('HOS_FPS_MAX' not in switches[i] and switches[i]['HOS_PERF_30']=='0' for i in (0,4)) and all(s['HOS_FPS_MAX']=='30' and s['HOS_PERF_30']=='1' for s in switches[1:4])
        # 4K with made frames: the game at 40, a frame made for each refresh it leaves (the row's Auto), drawn at 1080p. Its other switches are 4K 60's
        assert switches[5]=={**switches[4],'HOS_FPS_MAX':'40','RX_VK_FRAMEGEN':'1'} and modes[5]['made']=='2' and modes[5]['share']==modes[4]['share']=='4' and [m['made'] for m in modes[:5]]==['0','0','1','0','0']
        assert [s['RX_VK_FRAMEGEN'] for s in switches]==['0','0','1','0','0','1'] and [m['native'] for m in modes]==['0','1','0','0','0','0']
        # 4K at 60 is 4K at 30's picture at 1080p 60's pace: nothing in it that neither has
        pace=('HOS_PERF_30','HOS_FPS_MAX','RX_VK_RECORDER_SPIN_US','RX_VK_DISPATCH_WAIT','RX_VK_BARRIER_LEAN')
        picture=lambda s: {k:v for k,v in s.items() if k not in pace}
        assert picture(switches[4])==picture(switches[3]) and modes[4]['share']==modes[3]['share'] and all(switches[4].get(k)==switches[0].get(k) for k in pace)
        assert all(('RX_VK_DRS' in s)==(m['native']=='1') for s,m in zip(switches,modes))   # (never with made frames, nor at 4K)
        (d/'r.cpp').write_text(STEPS)
        subprocess.run([os.environ.get('CXX','c++'),'-std=c++20','-Wall','-iquote',ROOT,d/'r.cpp','-o',d/'r'],check=True)
        assert subprocess.run([d/'r'],check=True,capture_output=True,text=True).stdout.split()==['33','42','50','58','67','75','83','92','100']
        # one prepared package for every mode
        package=runpy.run_path(str(ROOT/'ps5/prepared_cache.py'));driver=runpy.run_path(str(ROOT/'ps5/driver_profile.py')); identities=set()
        for i,s in enumerate([{},*switches,None]):
            path=profiles/'4K-FSR4-30.txt' if s is None else d/f'{i}.txt'
            if s is not None: path.write_text((profiles/'PS5.txt').read_text()+''.join(f'{k}={v}\n' for k,v in s.items()))
            identities.add(repr((package['source_identity'](path)['translation_options'],driver['from_profile'](path))))
        assert len(identities)==1,'all modes must select the same prepared shader package'
    # the settings of a first start
    assert opts['picture_mode']=='5' and 'upscaled_by' not in opts and opts['layout_preset']=='2' and opts['pad_a']=='0' and opts['pad_b']=='1' and opts['button_prompts']=='4'
    assert opts['vsync']=='1' and opts['upscaling']=='1' and opts['hdr']=='0' and opts['frame_pacing']=='1' and opts['game_speed']=='1'
    # the menu: every row named is one of its rows, and nothing of a PC, nor what the mode decides, is
    menu=(ROOT/'gpu/vk/vk_menu.cpp').read_text(); table=menu[menu.index('\nRow rows[] = {'):]; table=table[:table.index('\n};')]
    rows=re.findall(r'\{TAB_\w+, "([^"]+)"',table); shown=re.findall(r'^\s*\{"([^"]+)"|\}, \{"([^"]+)"',(ROOT/'gpu/vk/ps5_menu_rows.h').read_text(),re.M)
    shown=[a or b for a,b in shown]
    assert len(shown)==len(set(shown))>=40 and not set(shown)-set(rows),set(shown)-set(rows)
    for gone in ('Quality preset','Output resolution','Upscaler','Sharpness','Detail','Anisotropic filtering','Shadow resolution','Frame generation','Game frame rate cap','V-Sync','HDR','GPU device','Fullscreen',
                 'Mouse camera','Mute in background','Output device','Controls','Layout preset','Button prompts','Menu shortcut','Discord status','Developer','Robust buffers','Restart'):
        assert gone in rows and gone not in shown,gone
    # who fills the picture in is no question any more: the console's own upscaler where the title has it (the user, 2026-12-30), no row, and a saved upscaled_by= of the test build is nothing
    # Generic rows plus separate model-specific controls.
    graphics=re.findall(r'\{TAB_GRAPHICS, "([^"]+)"',table)
    assert [r for r in graphics if r in shown]==shown[:4]==['Picture mode','Render resolution','Lighter shadows','Shorter draw distance'],[r for r in graphics if r in shown]
    assert '{TAB_GRAPHICS, "QSSR sharpening", &native_sharpness, 0, 60, 10, tx_percent' in table
    assert '{TAB_GRAPHICS, "Adaptive 4K", &adaptive_4k, 0, 1, 1, tx_onoff' in table
    assert 'int native_sharpness = 20;' in menu and 'int adaptive_4k = 0;' in menu
    assert 'whole_height() == 2160 && !vr_worn()' in menu and 'v != &adaptive_4k || adaptive_available()' in menu
    # on a PS5 Pro the 4K modes have the PSSR scale in place of the Render resolution: a row let through beside that list, which the prepared shaders are bound to
    assert graphics.index('PSSR scale')==graphics.index('Render resolution')+1 and 'PSSR scale' not in shown
    assert 'rows[k].value != &pssr_scale' in menu[menu.index('void ps5_rows_find() {'):][:900]
    show=menu[menu.index('bool row_shown(int i) {'):]; show=show[:show.index('\n}')]
    assert '(v != &opts.resolution || !pssr_scales()) && (v != &pssr_scale || pssr_scales())' in show
    assert 'Upscaled by' not in rows+shown and 'upscaled_by' not in menu+(ROOT/'gpu/vk/vk_menu.h').read_text()+(ROOT/'gpu/vk/vk_qssr_ps5.cpp').read_text()
    # 60 at 4K only where the console's upscaler is: the row ends before it elsewhere
    find=menu[menu.index('void ps5_rows_find() {'):]; find=find[:find.index('\n}')]
    assert re.search(r'if \(picture_run >= 0 && !qssr_here\(\)\)\s*for \(Row& r : rows\) if \(r\.value == &opts\.picture_mode\) r\.hi = HOS_PICTURE_4K30;',find),find
    header=(ROOT/'host/ps5_picture_mode.h').read_text(); hints=re.findall(r'^    \{"([^"]+)", "([^"]+)"',header,re.M); assert len(hints)==6
    for name,hint in hints: assert 'FSR 4' not in hint and 'QSSR' not in hint,'a mode says what it looks like, not who upscales'
    for text in re.findall(r'"((?:[^"\\]|\\.)*)"',(ROOT/'gpu/vk/ps5_menu_rows.h').read_text()): assert not re.search(r'\b(Enter|Esc|Windows|window|mouse|keyboard|PC)\b',text),text
    # and no upscaler is named on it: the size alone
    for text in re.findall(r'"((?:[^"\\]|\\.)*)"',(ROOT/'gpu/vk/ps5_menu_rows.h').read_text()): assert not re.search(r'FSR|QSSR|DLSS|AMD',text),text
    say=menu[menu.index('const char* tx_resolution(int v) {'):]; say=say[:say.index('\n}')]
    assert say.index('if (picture_mode_run() >= 0)')<say.index('ur::full_scale') if 'ur::full_scale' in say else say.index('if (picture_mode_run() >= 0)')<say.index('DLAA')
    # the size is the row's, whole twelfths and all of them, for every mode; each mode keeps its own, and starts on the header's
    assert 'ps5_row(i) &&' in menu and 'picture_native' not in menu
    assert re.search(r'int render_value\(\) \{\s*if \(vr_worn\(\)\) return vr_share\(\);\s*if \(pssr_scales\(\)\) return pssr_value\(pssr_scale\);\s*return picture_mode_run\(\) >= 0 \? opts\.resolution : ur::snap_render\(upscaler\(\), opts\.resolution\);',menu)
    for name in ('int resolution_scale() {','int resolution_ceiling() {'):
        body=menu[menu.index(name):]; assert 'ur::percent(render_value())' in body[:body.index('\n}')],name
    assert re.search(r'env_override\(&opts\.resolution, mode_share\(m, render_shares\[picture_mode_run\(\)\] \? render_shares\[picture_mode_run\(\)\] : m\.share\)\)',menu)
    assert 'fprintf(f, "render_share_%d=%d\\n", i, render_shares[i])' in menu and menu.count('"render_share_"')>=2   # (written, read back, and not kept twice)
    assert re.search(r'render_shares\[picture_mode_run\(\)\] = \*r\.value == hos_picture_modes\[picture_mode_run\(\)\]\.share \? 0 : \*r\.value;',menu)
    # the two that lighten the game are the start's, so they say so; both off until the player asks
    assert re.search(r'\{TAB_GRAPHICS, "Lighter shadows", &opts\.lighter_shadows, 0, 1, 1, tx_onoff,(?:[^{}]|\n)*?, nullptr, true, true\}',table)
    assert re.search(r'\{TAB_GRAPHICS, "Shorter draw distance", &opts\.shorter_distance, 0, 1, 1, tx_onoff,(?:[^{}]|\n)*?, nullptr, true, true\}',table)
    assert re.search(r'int lighter_shadows = 0, shorter_distance = 0;',(ROOT/'gpu/vk/vk_menu.h').read_text())
    host=(ROOT/'host/hos_main.c').read_text(); load=host[host.index('static void load_hyrule_env(void) {'):]
    assert load.index('load_hyrule_env_file();')<load.index('hos_ps5_picture_mode();')<load.index('ps5_env_defaults();')
    # Minus is the touchpad on this console, in the game's pictures too
    faces=(ROOT/'nx2/prompt_faces.py').read_text(); assert 'back="/playstation5_touchpad_press"' in faces and 'playstation5_button_create' not in faces
    assert re.search(r'env_override\(&opts\.framegen, m\.made == 2 \? 1 : m\.made \? 2 : 0\), env_override\(&opts\.framegen_by, m\.made == 2 \? 1 : m\.made \? 2 : 0\);',menu)
    print('PASS: six picture modes, one prepared package, %d menu rows on the PS5'%len(shown))


if __name__=='__main__':main()
