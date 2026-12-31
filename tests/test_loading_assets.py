"""Private artwork staging must fail closed, preserve intrinsic aspect, and publish atomically."""
from pathlib import Path
import runpy, struct, tempfile, zlib, subprocess
ROOT=Path(__file__).resolve().parents[1]
def png(w,h,rgba):
    def chunk(t,b):return struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b))
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(b'\x00'+rgba[y*w*4:(y+1)*w*4] for y in range(h))))+chunk(b'IEND',b'')
def main():
    module=ROOT/'ps5/loading_assets.py'
    assert module.exists(), 'PS5 package has no private loading artwork stage'
    stage=runpy.run_path(str(module))['stage_artwork']
    with tempfile.TemporaryDirectory() as d:
        d=Path(d); source=d/'logo.png'; output=d/'app/loading/logo.rgba'
        try:stage(source,output)
        except (ValueError,FileNotFoundError):pass
        else:raise AssertionError('missing owner artwork was accepted')
        rgba=bytes([255,0,0,255,0,255,0,128]); source.write_bytes(png(2,1,rgba));stage(source,output)
        assert output.read_bytes()==b'LDRGBA01'+struct.pack('<II',2,1)+rgba
        source.write_bytes(b'broken')
        try:stage(source,output)
        except ValueError:pass
        else:raise AssertionError('invalid owner artwork was accepted')
        assert output.read_bytes()==b'LDRGBA01'+struct.pack('<II',2,1)+rgba
        # (the title's logo is for the start-up screen; over the loading screens in the game there is only a spinner)
        menu=(ROOT/'gpu/vk/vk_menu.cpp').read_text(); start,cover=menu.split('if (loading_ui::state.visible()) {',1)[1].split('    if (cover)',1)
        assert 'ui::loading_artwork(&aw, &ah)' in start and 'loading_ui::draw_start(' in start
        cover=cover.split('#endif',1)[0]; assert 'loading_ui::draw_spinner(' in cover and 'artwork' not in cover
        fixture=d/'asset.cpp'; fixture.write_text(r'''
#include "startup_loading_asset.h"
#include <cassert>
int main(int argc,char** argv) {
 assert(argc==3); mkwvk::loading_ui::Artwork a;
 assert(mkwvk::loading_ui::read_artwork(argv[1],a));
 assert(a.width==2 && a.height==1 && a.rgba[7]==128);
 assert(!mkwvk::loading_ui::read_artwork(argv[2],a));
 assert(a.width==2 && a.rgba.size()==8);
}''')
        bad=d/'bad.rgba';bad.write_bytes(output.read_bytes()[:-1]); exe=d/'asset'
        subprocess.run(['c++','-std=c++17','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),str(fixture),'-o',str(exe)],check=True)
        subprocess.run([str(exe),str(output),str(bad)],check=True)
    print('PASS: private artwork staging and native decode preserve dimensions/pixels and reject missing/truncated inputs')
if __name__=='__main__':main()
