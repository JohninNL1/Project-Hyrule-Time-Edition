"""The lists of what play drew for the first time, and how the next start loads them ahead (gpu/vk/play_ahead.h, vk_programs.cpp
programs_play_ahead, vk_draw.cpp): on the PS5 a first draw read its shader and linked its pipeline on the thread that draws."""
from pathlib import Path
import re
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]
CODE=r'''
#include "gpu/vk/play_ahead.h"
#include <cassert>
#include <cstdio>
#include <cstring>
using namespace play_ahead;
struct Row { uint64_t key, more; };
static std::vector<Row> rows(const char* path, size_t head) {
    std::vector<Row> out; FILE* f = fopen(path, "rb"); if (!f) return out;
    fseek(f, (long)head, SEEK_SET); Row r; while (fread(&r, sizeof r, 1, f) == 1) out.push_back(r);
    fclose(f); return out;
}
int main(int, char** v) {
    const char* path = v[1];
    const uint64_t head[2] = {77, sizeof(Row)}, other[2] = {78, sizeof(Row)};
    Notes n(sizeof(Row), 5);
    Row a{1, 10}, b{2, 20}, c{3, 30};
    assert(n.add(1, &a) && n.add(2, &b) && !n.add(1, &a));            // each once
    std::vector<uint8_t> held = n.take();
    assert(held.size() == 2 * sizeof(Row) && n.take().empty());       // handed over once
    assert(append(path, head, sizeof head, sizeof(Row), held));       // a new file: its head first
    assert(rows(path, 16).size() == 2 && rows(path, 16)[1].more == 20);
    assert(n.add(3, &c)); held = n.take();
    assert(append(path, head, sizeof head, sizeof(Row), held));       // added to
    assert(rows(path, 16).size() == 3 && rows(path, 16)[0].key == 1 && rows(path, 16)[2].key == 3);
    FILE* f = fopen(path, "ab"); fwrite("half a", 1, 6, f); fclose(f);   // (the console switched off in a write)
    Row d{4, 40}; assert(n.add(4, &d)); held = n.take();
    assert(append(path, head, sizeof head, sizeof(Row), held));
    assert(rows(path, 16).size() == 4 && rows(path, 16)[3].key == 4 && rows(path, 16)[3].more == 40);   // over the half one
    Row e{5, 50}, g{6, 60};
    assert(n.add(5, &e) && !n.add(6, &g));                            // no more than the most
    Notes later(sizeof(Row), 5); later.known(1), later.known(2);
    assert(!later.add(1, &a) && later.add(3, &c));                    // what the file had is not written again
    held = later.take();
    assert(append(path, other, sizeof other, sizeof(Row), held));     // another build's: begun again
    assert(rows(path, 16).size() == 1 && rows(path, 16)[0].key == 3);
    assert(append(path, other, sizeof other, sizeof(Row), {}) && rows(path, 16).size() == 1);   // nothing to write: left alone
    assert(!append("/nowhere/at/all", head, sizeof head, sizeof(Row), held));
    // the feed: in turns, only once pictures are shown, and no further with little memory free
    Feed w(100);
    assert(w.next(0, 0, 4000) == 0 && w.next(59, 0, 4000) == 0);      // before the first pictures: the start is not slowed
    assert(w.next(60, 0, 4000) == Feed::kTurn);
    assert(w.next(61, 5, 4000) == 0);                                 // the turn before is not done
    assert(w.next(62, 0, 4000) == 100 - Feed::kTurn && w.done());
    Feed low(500);
    assert(low.next(60, 0, Feed::kRoomMb - 1) == 0 && low.done() && low.short_of_memory());
    // the start list (what the recorded tours met first): in turns, and only while the picture asks for little
    Feed s(100, true);
    assert(s.next(60, 0, 4000, false) == 0 && !s.done());             // a world on the screen: nothing, and not over
    assert(s.next(61, 0, 4000, true) == Feed::kTurn);                 // a title, a menu, a loading screen
    assert(s.next(62, 0, 4000, false) == 0 && s.next(63, 0, 4000, true) == 100 - Feed::kTurn && s.done());
    Feed tight(100, true);
    assert(tight.next(60, 0, Feed::kStartRoomMb - 1, true) == 0 && !tight.done());   // little memory now: later perhaps
    assert(Feed::kStartRoomMb > Feed::kRoomMb);
    assert(start_most(nullptr) == 4000 && start_most("0") == 0 && start_most("off") == 0 && start_most("2500") == 2500 && start_most("999999") == 20000);
    puts("PASS"); return 0;
}
'''
def list_file():
    """nx2/start_list.py: the tours' programs in the order met, the tours side by side, each once, only what the package has"""
    import lzma, struct, sys
    sys.path.insert(0,str(ROOT/'nx2'))
    import start_list
    def record(code,variant,kind=0):
        return (struct.pack('<5Q',code,code+1,0,0,variant)+bytes(504)+struct.pack('<II',kind,0))
    def tour(path,records): path.write_bytes(lzma.compress(b'HKSTATE2'+struct.pack('<I',552)+b''.join(records)))
    with tempfile.TemporaryDirectory() as t:
        t=Path(t); a,b=t/'a.bin.xz',t/'b.bin.xz'
        tour(a,[record(10,7),record(10,7),record(20,7),record(99,7),record(5,0,1)]); tour(b,[record(30,7),record(10,7),record(40,8)])
        known=[(1000+c,v,struct.pack('<5Q',c,c+1,0,0,v)) for c,v in ((10,7),(20,7),(30,7),(40,8))]
        (t/'known_states.bin').write_bytes(b'OBKNOWN1'+struct.pack('<Q',len(known))+b''.join(struct.pack('<QQ',k,v)+r+bytes(488) for k,v,r in known))
        (t/'programs.manifest').write_text('HYRULE_PROGRAM_BANK_2\ncache_stamp 00000000000000ab\n')
        rows,absent=start_list.programs(t,[a,b],10)
        assert rows==[(1010,7),(1030,7),(1020,7),(1040,8)],rows     # side by side, each once
        assert absent==1                                             # (what the package has not: said, and left out)
        assert start_list.programs(t,[a,b],2)[0]==rows[:2]
        out=t/'list.bin'; start_list.write(t,rows,out); data=out.read_bytes()
        assert struct.unpack_from('<3Q',data)==(start_list.MAGIC,0xab,16) and len(data)==24+16*4
        assert struct.unpack_from('<QQ',data,24+16)==(1030,7)
    return start_list
def main():
    with tempfile.TemporaryDirectory() as t:
        t=Path(t); (t/'a.cpp').write_text(CODE)
        subprocess.run(['c++','-std=c++20','-Wall','-Wextra','-Werror','-iquote',str(ROOT),str(t/'a.cpp'),'-o',str(t/'a')],check=True)
        assert subprocess.run([str(t/'a'),str(t/'list.bin')],check=True,capture_output=True,text=True).stdout=='PASS\n'
    draw=(ROOT/'gpu/vk/vk_draw.cpp').read_text(); programs=(ROOT/'gpu/vk/vk_programs.cpp').read_text()
    # the thread that draws only puts a new one in memory, before anything with a file
    for name in ('bool pipeline_note(','void compute_variant_note('):
        body=draw[draw.index(name):]; body=body[:body.index('\n}\n')]
        assert body.index('play_ahead_on()')<min(body.index(x) for x in ('fopen','fwrite','notes_open_locked') if x in body),name
    ahead=programs[programs.index('void programs_play_ahead('):]; ahead=ahead[:ahead.index('\n}\n')]
    # what the package has not is never asked for: the driver's catalog ends the title over a program variant it lacks
    assert 'prepared_driver_has(' in ahead and ahead.index('prepared_driver_has(')<ahead.index('index_notes[')
    assert ahead.index('index_notes[')<ahead.index('job_queue.push_back')   # (the workers read the index with no lock)
    # the start list after play's own: asked of the package in the same way, and never holding the start screen's logo
    assert ahead.count('prepared_driver_has(')==3 and ahead.index('start_list_read(')<ahead.index('job_queue.push_back')
    assert ahead.index('had.pipes')<ahead.index('start_list_read(')
    magic=list_file().MAGIC
    assert '0x%016Xull'%magic in draw
    # (a compute program's variants without their code: their lists hold no more than they need, as every other program's)
    cache=(ROOT/'gpu/vk/vk_progcache.cpp').read_text(); light=cache[cache.index('prepared_compute_light(uint64_t key'):]; light=light[:light.index('\n}\n')]
    assert 'info_shrink(stage.info)' in light and light.index('get_info(r,stage.info)')<light.index('info_shrink(stage.info)')
    assert re.search(r'programs_play_begin\(\);[^\n]*\n\s*programs_play_ahead\(\);',draw)
    print('PASS: what play drew first is kept, and loaded ahead at the next start')
if __name__=='__main__':main()
