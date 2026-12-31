"""CPU camera-cut history used by colour-only frame generation with temporal upscaling off."""
from pathlib import Path
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]


def main():
    assert (ROOT/'gpu/vk/framegen_camera.h').exists(),'Colour-only frame generation has no independent camera-cut history'
    code=r'''
#include <cassert>
#include <cstdio>
#include "framegen_camera.h"
int main(){mkwvk::FramegenCameraHistory h;
float p[16]={1,0,0,0,0,1,0,0,0,0,-1.002f,-.2002f,0,0,-1,0};
float j[2]={},cur[16];std::memcpy(cur,p,sizeof cur);
assert(h.update(cur,p,j,1,1920,1080,true));
assert(!h.update(cur,p,j,2,1920,1080,true));
cur[3]=-.01f;assert(!h.update(cur,p,j,3,1920,1080,true));
cur[3]=-100;assert(h.update(cur,p,j,4,1920,1080,true));
assert(!h.update(cur,p,j,5,1920,1080,true));
assert(h.update(cur,p,j,6,1280,720,true));
assert(h.update(cur,p,j,10,1280,720,true));
assert(h.update(cur,p,j,10,1280,720,true)); // repeated/stale camera cannot carry history
assert(h.update(nullptr,nullptr,nullptr,11,0,0,false)); // entering a non-scene resets once
assert(!h.update(nullptr,nullptr,nullptr,12,0,0,false));
assert(!h.update(nullptr,nullptr,nullptr,13,0,0,false));
assert(h.update(cur,p,j,14,1280,720,true));
float zero[16]={};assert(h.update(zero,p,j,15,1280,720,true));
puts("PASS: native FG camera history: cuts, resize/gap/stale, invalid matrix and scene/menu transitions");}
'''
    with tempfile.TemporaryDirectory() as d:
        c,exe=Path(d)/'camera.cpp',Path(d)/'camera';c.write_text(code)
        subprocess.run(['c++','-std=c++20','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    src=(ROOT/'gpu/vk/vk_temporal.cpp').read_text();fg=(ROOT/'gpu/vk/vk_framegen.cpp').read_text()
    assert 's.fg_cam = k;' in src and 'bool temporal_framegen_reset()' in src
    assert '!temporal_off() && !framegen_on()' in src
    assert 'const bool camera_reset = temporal_framegen_reset();' in fg and '!gap && !camera_reset' in fg


if __name__=='__main__':main()
