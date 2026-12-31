"""Output admission and the real present-owner wiring for native FSR1."""
from pathlib import Path
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]


def main():
    assert (ROOT/'gpu/vk/fsr1_output.h').exists(),'FSR1 is not connected to the output stage'
    code=r'''
#include <cassert>
#include <cstdio>
#include "fsr1_output.h"
int main(){using mkwvk::fsr1_output_wanted;
assert(fsr1_output_wanted(1920,1080,3840,2160,3,false,0,0,7));
assert(fsr1_output_wanted(1280,720,1920,1080,3,false,0,0,0));
assert(!fsr1_output_wanted(1920,1080,1920,1080,3,false,0,0,0));
assert(!fsr1_output_wanted(1920,1080,1280,720,3,false,0,0,0));
assert(!fsr1_output_wanted(1280,720,1920,1080,3,true,0,0,0));
assert(!fsr1_output_wanted(1280,720,1920,1080,3,false,2,0,0));
assert(!fsr1_output_wanted(1280,720,1920,1080,3,false,0,1,0));
assert(!fsr1_output_wanted(1280,720,1920,1080,2,false,0,0,0));
assert(!fsr1_output_wanted(0,720,1920,1080,3,false,0,0,0));
assert(!fsr1_output_wanted(1280,720,1920,1080,3,false,0,0,UINT32_MAX));
puts("PASS: FSR1 output admission: internal/output extents, same-size, SDR, owner slot and legacy paths");}
'''
    with tempfile.TemporaryDirectory() as d:
        c,exe=Path(d)/'policy.cpp',Path(d)/'policy';c.write_text(code)
        subprocess.run(['c++','-std=c++20','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
    frame=(ROOT/'gpu/vk/vk_framegen.cpp').read_text();replay=(ROOT/'gpu/vk/vk_replay.cpp').read_text()
    assert 'fsr1_scale(cmd, image, source' in frame
    assert 'fsr1::present(cmd,' in frame, 'Final SDR encoding must follow optional CRT'
    assert 'framegen_present_scaled(f.cmd, scaled, dst,' in replay, 'Final SDR encoding must reach the real presenter'
    assert 'native_pq, (uint32_t)log_slot,' in replay
    assert replay.index('vkWaitForFences(dev.device, 1, &f.done')<replay.index('native_pq, (uint32_t)log_slot,')
    assert 'fsr1::record(cmd, slot, phase, sharpness)' in frame
    assert 'if (slot != UINT32_MAX)' in frame, 'Offscreen captures must not mutate live FSR1 resources'


if __name__=='__main__':main()
