"""The buttons that open the settings menu do not reach the game (host/pad_chord.h): L1 + R1 + the touchpad's click on the PS5."""
from pathlib import Path
import os, re, subprocess, tempfile
ROOT=Path(__file__).resolve().parents[1]
FIXTURE=r'''
#include <assert.h>
#include <stdio.h>
#include "gpu/vk/vk_api.h"
#include "host/pad_chord.h"
int main(void) {
    const uint64_t back = 1u << HOS_PAD_BACK, l = 1u << HOS_PAD_LSHOULDER, r = 1u << HOS_PAD_RSHOULDER, start = 1u << HOS_PAD_START, a = 1u << HOS_PAD_SOUTH;
    const uint64_t chord = HOS_MENU_CHORD;
    uint64_t kept = 0;
#ifdef __PROSPERO__
    assert(chord == (back | l | r));
    assert(pad_without_chord(l | r, chord, &kept) == (l | r));      /* (the two alone are the game's) */
    assert(pad_without_chord(back, chord, &kept) == back);          /* (the map button alone too) */
    assert(pad_without_chord(back | start, chord, &kept) == (back | start));
    assert(pad_without_chord(l | r | back | a, chord, &kept) == a); /* (the click that opens the menu: no map behind it) */
    assert(pad_without_chord(r | back, chord, &kept) == 0);         /* (L1 let go first: still not the map) */
    assert(pad_without_chord(back, chord, &kept) == 0);
    assert(pad_without_chord(0, chord, &kept) == 0 && !kept);
    assert(pad_without_chord(back, chord, &kept) == back);          /* (pressed again by itself: the map) */
#else
    assert(chord == (back | start) && pad_without_chord(l | r | back, chord, &kept) == (l | r | back));
    assert(pad_without_chord(back | start | a, chord, &kept) == a && pad_without_chord(start, chord, &kept) == 0);
    assert(pad_without_chord(0, chord, &kept) == 0 && pad_without_chord(start, chord, &kept) == start);
#endif
    puts("PASS: the menu\'s buttons are kept from the game");
    return 0;
}
'''


def main():
    hid,menu=(ROOT/p for p in ('host/nn_hid.c','gpu/vk/vk_menu.cpp'))
    assert 'raw = pad_without_chord(raw, HOS_MENU_CHORD, &chord_kept);' in hid.read_text()
    assert re.findall(r'\bchord = ([^;]+);',menu.read_text())==['HOS_MENU_CHORD']   # (one definition for both)
    with tempfile.TemporaryDirectory() as d:
        src,exe=Path(d)/'f.c',Path(d)/'f'; src.write_text(FIXTURE)
        for console in ([],['-D__PROSPERO__']):
            subprocess.run([os.environ.get('CC','cc'),'-std=gnu11','-Wall','-Werror',*console,'-I',ROOT,src,'-o',exe],check=True)
            subprocess.run([exe],check=True)


if __name__=='__main__':main()
