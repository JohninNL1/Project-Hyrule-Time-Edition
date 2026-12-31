"""The settings menu's Lighter shadows (host/ps5/light_shadows.c): with it on, the game reads its two shadow files with four numbers changed, the same
four as ps5/tools/perf_combo.py; off, or with a file that is not the one of version 1.1.1, it reads its own. No game data here: the files are made up."""
from pathlib import Path
import importlib.util, os, re, struct, subprocess, sys, tempfile
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
spec=importlib.util.spec_from_file_location('perf_combo',ROOT/'ps5/tools/perf_combo.py'); tool=importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
HEAD=r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/stat.h>
#define MAX_PATH 1024
typedef int LONG; typedef unsigned DWORD; typedef FILE *HANDLE;
#define INVALID_HANDLE_VALUE NULL
#define GENERIC_READ 1
#define FILE_SHARE_READ 1
#define OPEN_EXISTING 3
static HANDLE CreateFileA(const char *p, DWORD a, DWORD s, void *q, DWORD how, DWORD f, void *t) { (void)a, (void)s, (void)q, (void)how, (void)f, (void)t; return fopen(p, "rb"); }
static int ReadFile(HANDLE f, void *to, DWORD n, DWORD *got, void *o) { (void)o; *got = (DWORD)fread(to, 1, n, f); return 1; }
static int CloseHandle(HANDLE f) { return !fclose(f); }
static int CreateDirectoryA(const char *p, void *s) { (void)s; return !mkdir(p, 0755); }
static void Sleep(DWORD ms) { (void)ms; }
#define InterlockedCompareExchange(p, v, c) __sync_val_compare_and_swap(p, c, v)
#define InterlockedExchange(p, v) __sync_lock_test_and_set(p, v)
const char *hos_romfs_dir = "romfs";
static const char *hos_ps5_data_dir(void) { return "data"; }
static int asked;
int hos_ini_option(const char *key, int otherwise) { asked++; const char *e = getenv("T_INI"); return !strcmp(key, "lighter_shadows") && e ? atoi(e) : otherwise; }
static void hos_log(const char *f, ...) { va_list a; va_start(a, f); fprintf(stderr, "log "); vfprintf(stderr, f, a); fputc('\n', stderr); va_end(a); }
'''
MAIN=r'''
int main(int argc, char **argv) {
    for (int turn = 0; turn < 2; turn++)
        for (int i = 1; i < argc; i++) {
            char out[MAX_PATH] = "-";
            const int got = hos_light_shadows_romfs(argv[i], out, sizeof out);
            printf("%d %s\n", got, out);
        }
    assert(asked <= 1);
    return 0;
}
'''


def main():
    source=(ROOT/'host/ps5/light_shadows.c').read_text()
    table=re.findall(r'\{"(\w+)", (\d+), (0x[0-9a-f]+)u, (0x[0-9a-f]+)u\}',source); files=re.findall(r'\{"([\w/.]+\.bgyml)", (\d+),',source)
    edits=[e for _,_,es in tool.FILES for e in es]
    # the same files and the same numbers as the tool's (which refuses a file with another SHA-256; the places were read from the real two)
    assert [f for f,_ in files]==[rel for rel,_,_ in tool.FILES] and len(table)==len(edits)==4
    for (name,_,old,new),(want,kind,was,now) in zip(table,edits):
        assert name==want and int(old,16)==struct.unpack('<I',struct.pack(tool.FORMAT[kind],was))[0] and int(new,16)==struct.unpack('<I',struct.pack(tool.FORMAT[kind],now))[0],name
    with tempfile.TemporaryDirectory() as t:
        t=Path(t); (t/'t.c').write_text(HEAD+re.sub(r'#include [<"][^\n]*\n','',source)+MAIN)
        subprocess.run([os.environ.get('CC','cc'),'-std=gnu11','-O1','-Wall','-Wno-unused-function','-Wno-format-truncation','-D__PROSPERO__',t/'t.c','-o',t/'t'],check=True)
        game={}
        for i,(rel,size) in enumerate(files):
            data=bytearray((7*k+i)&255 for k in range(int(size)))
            for name,at,old,_ in table[2*i:2*i+2]: struct.pack_into('<I',data,int(at),int(old,16))
            game[rel]=bytes(data)
        def run(contents,ini=None,env=None,**more):
            with tempfile.TemporaryDirectory() as w:
                w=Path(w); (w/'data').mkdir()
                for (path,_,_),data in zip(tool.FILES,contents):
                    if data is None: continue
                    (w/'romfs'/path).parent.mkdir(parents=True,exist_ok=True); (w/'romfs'/path).write_bytes(data)
                e={k:v for k,v in os.environ.items() if k!='HOS_LIGHT_SHADOWS'}
                if ini is not None: e['T_INI']=ini
                if env is not None: e['HOS_LIGHT_SHADOWS']=env
                r=subprocess.run([t/'t',*[f.lower() for f,_ in files],'gsys/other.bgyml'],cwd=w,env=e,capture_output=True,text=True,check=True)
                rows=[l.split(' ',1) for l in r.stdout.splitlines()]; assert rows[:3]==rows[3:],rows
                before={p:p.read_bytes() for p in (w/'romfs').rglob('*') if p.is_file()}
                assert sorted(before.values())==sorted(c for c in contents if c is not None),'the game\'s own files are only read'
                return [(w/p).read_bytes() if got=='1' else None for got,p in rows[:3]],r.stderr
        own=list(game.values()); want=[]
        for i,data in enumerate(own):
            d=bytearray(data)
            for _,at,_,new in table[2*i:2*i+2]: struct.pack_into('<I',d,int(at),int(new,16))
            want.append(bytes(d))
        assert run(own)[0]==[None]*3 and run(own,'0')[0]==[None]*3 and run(own,'0')[1]==''       # off: nothing, not a word
        got,said=run(own,'1'); assert got==[*want,None] and said.count('log ')==1,said
        assert run(own,'1','0')[0]==[None]*3 and run(own,'0','1')[0]==[*want,None]                # (a line in the file is over the menu)
        # another file than the one the numbers were read from: the game's own, and it says so
        for bad in (own[0][:-1],own[0]+b'x',own[0].replace(struct.pack('<I',int(table[0][2],16)),b'\x04\0\0\0'),None):
            got,said=run([bad,own[1]],'1'); assert got==[None,want[1],None] and 'not the one' in said,(got,said)
    mods=(ROOT/'host/mods.c').read_text(); ask=mods[mods.index('int hos_mods_romfs(const char *rel'):]; ask=ask[:ask.index('\n}')]
    assert 'hos_light_shadows_romfs(key, out, cap)' in ask and ask.index('if (!e || e->is_dir)')<ask.index('|| hos_light_shadows_romfs(key, out, cap)')   # (a mod's own file wins)
    print('PASS: lighter shadows are four numbers of the game, changed as it reads them')


if __name__=='__main__': main()
