"""The PS5's finished button pictures: made at the build for the controls the profiles have, and served only for those
(host/prompts_fixed.h, nx2/prompt_assets.py --fixed, ps5/build_linux.sh and win_build.py)."""
from pathlib import Path
import importlib.util, os, re, struct, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[1]
C=r'''
#include <assert.h>
#include <stdlib.h>
#include "host/prompts_fixed.h"
int main(int argc, char **argv) {
    char out[1024] = "", small[8];
    int bind[16];
    assert(argc == 3 + 16);
    for (int i = 0; i < 16; i++) bind[i] = atoi(argv[3 + i]);
    const int face = atoi(argv[2]);
    assert(prompts_fixed_textures(argv[1], "ps5", face, bind, 16, out, sizeof out) == 1);
    puts(out);
    assert(!prompts_fixed_textures(argv[1], "ps5", face, bind, 16, small, sizeof small));   /* (no room for the path) */
    assert(!prompts_fixed_textures(argv[1], "ps5", face + 1, bind, 16, out, sizeof out));
    assert(!prompts_fixed_textures(argv[1], "xbox", face, bind, 16, out, sizeof out));
    bind[0] ^= 1;   /* (other controls: the game's own pictures) */
    assert(!prompts_fixed_textures(argv[1], "ps5", face, bind, 16, out, sizeof out));
    return 0;
}
'''


def load(path):
    spec=importlib.util.spec_from_file_location(path.stem,path); m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def main():
    sys.path.insert(0,str(ROOT/'nx2')); p=load(ROOT/'nx2/prompt_assets.py')
    build=(ROOT/'ps5/win_build.py').read_text(); linux=(ROOT/'ps5/build_linux.sh').read_text(); face='ps5'; names=p.FIXED[face]; pads=[p.PADS.index(n) for n in names]; index=p.ALL_FACES.index(face)
    # the same numbers as the host's, and as the profiles' controls: the Switch's, with A on Cross and B on Circle
    api=(ROOT/'gpu/vk/vk_api.h').read_text(); pad=re.search(r'enum \{ (HOS_PAD_SOUTH.*?)\}',api,re.S).group(1).replace('\n',' ').split(',')
    pad=[x.strip()[8:].lower() for x in pad]; assert [pad[i] for i in pads]==names and len(pads)==len(p.SWITCH)==16
    assert names[:2]==['south','east'] and names[2:]==p.DEFAULT[2:] and p.DEFAULT[:2]==['east','south'],names
    for ini in (ROOT/'PREMADE-PROFILES').glob('*.ini'):
        o=dict(l.split('=',1) for l in ini.read_text().splitlines() if '=' in l)
        assert [int(o[k]) for k in ('pad_a','pad_b','pad_x','pad_y')]==pads[:4],ini.name
    hosts=re.search(r'faces\[HOS_PROMPT_N\] = \{(.*?)\}',(ROOT/'host/prompts.c').read_text()).group(1); assert re.findall(r'"(\w+)"',hosts)==p.ALL_FACES
    # the blocks written over the game's file: those of these controls and those for all, a later one over an earlier
    def entry(sw,pd,*runs): return struct.pack('<BBHI',sw,pd,0,len(runs))+b''.join(struct.pack('<II',o,len(b))+b for o,b in runs)
    game=bytes(range(64)); blob=b'HPTX'+struct.pack('<I',4)+entry(0xff,0,(0,b'aaaa')),entry(0,pads[0],(2,b'bb'),(60,b'cccc')),entry(0,pads[0]^1,(8,b'xxxx')),entry(11,pads[11],(3,b'd'))
    assert p.fixed_textures(game,b''.join(blob),pads)==b'aabd'+game[4:60]+b'cccc'
    with tempfile.TemporaryDirectory() as d:
        d=Path(d); (d/'t.c').write_text(C); (d/'prompts/ps5').mkdir(parents=True); (d/'prompts/ps5/Common.bntx.zs').write_bytes(b'x')
        (d/'prompts/ps5/fixed.bin').write_bytes(b'HPFX'+bytes([index]+pads))
        subprocess.run([os.environ.get('CC','cc'),'-std=gnu11','-Wall','-Werror','-I',ROOT,d/'t.c','-o',d/'t'],check=True)
        out=subprocess.run([d/'t',f'{d}/',str(index),*map(str,pads)],check=True,capture_output=True,text=True).stdout.strip()
        assert out==f'{d}/prompts/ps5/Common.bntx.zs'
    host=(ROOT/'host/prompts.c').read_text(); b=host[host.index('static int build_textures('):]
    assert b.index('prompts_fixed_textures(')<b.index('textures.bin"')<b.index('write_patched(')
    # (both builds: made again when the drawing changes, finished, and without what the console would write 244 MB from)
    assert 'ignore_patterns("Common.bntx", "textures.bin")' in build and '"--stamp"' in build and '"--fixed", "ps5"' in build
    assert '"$title/prompts/Common.bntx" "$title"/prompts/*/textures.bin' in linux and '--stamp' in linux and '--fixed ps5' in linux
    one=subprocess.run([sys.executable,'-I',ROOT/'nx2/prompt_assets.py','--stamp'],check=True,capture_output=True,text=True).stdout.strip()
    assert re.fullmatch('[0-9a-f]{16}',one) and one==p.stamp()
    assert 'astc-encoder-py==0.1.12' in (ROOT/'ps5/container/Dockerfile').read_text()
    print('PASS: the PS5 button pictures are finished at the build, for the profiles\' controls')


if __name__=='__main__':main()
