"""Compile the production connected-display policy against unordered Vulkan modes."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    bridge = (ROOT / 'host/ps5/hos_sdl_ps5.c').read_text()
    assert 'ps5_display_mode(' in bridge and 'mode_auto' in bridge, 'PS5 surface does not support auto output selection'
    fixture = r'''
#include <stdio.h>
#include "display_mode.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
static VkDisplayModePropertiesKHR mode(uint32_t w, uint32_t h, uint32_t hz) {
    VkDisplayModePropertiesKHR m = {0};
    m.parameters.visibleRegion.width = w; m.parameters.visibleRegion.height = h; m.parameters.refreshRate = hz;
    return m;
}
int main(void) {
    VkDisplayModePropertiesKHR m[] = {
        mode(3840,2160,30000), mode(1920,1080,60000), mode(3840,2160,120000),
        mode(1280,720,59940), mode(3840,2160,59940), mode(3840,2160,60000), mode(2560,1440,60000)};
    CHECK(ps5_display_mode(m,7,0,0) == 5);
    CHECK(ps5_display_mode(m,7,1280,720) == 3);
    CHECK(ps5_display_mode(m,7,2560,1440) == 6);
    CHECK(ps5_display_mode(m,7,999,999) == 5);
    CHECK(ps5_display_mode(m,2,0,0) == 1); // a usable 60Hz mode outranks 4K30
    CHECK(ps5_display_mode(m,3,0,0) == 2); // 4K120 usable when no4K60
    CHECK(ps5_display_mode(m,5,0,0) == 4); // 59.94 counts as60
    CHECK(ps5_display_mode(NULL,0,0,0) == -1);
    VkDisplayModePropertiesKHR invalid[] = {mode(0,1080,60000), mode(1920,0,60000), mode(1920,1080,0)};
    CHECK(ps5_display_mode(invalid,3,0,0) == -1);
    VkDisplayModePropertiesKHR unusual[] = {mode(7680,4320,60000), mode(3440,1440,60000),mode(1920,1080,59940)};
    CHECK(ps5_display_mode(unusual,3,0,0) == 2); // candidate supports up to4K16:9
    // Enumeration order cannot change the chosen physical parameters.
    for (int n=0;n<7;n++) for (int k=0;k<6;k++) {
        VkDisplayModePropertiesKHR swap=m[k];m[k]=m[k+1];m[k+1]=swap;
        int i=ps5_display_mode(m,7,0,0);
        CHECK(i>=0 && m[i].parameters.visibleRegion.width==3840 && m[i].parameters.refreshRate==60000);
    }
    puts("PASS: connected-device output selection: 4K/1080p/720p, refresh, explicit size and unordered modes");
    return 0;
}
'''
    with tempfile.TemporaryDirectory() as d:
        c, exe = Path(d)/'mode.c', Path(d)/'mode'
        c.write_text(fixture)
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror',
                        '-I'+str(ROOT/'host/ps5'),'-I'+str(ROOT/'deps/cpm/vulkanheaders/v1.4.345/include'),
                        str(c),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)


if __name__ == '__main__':
    main()
