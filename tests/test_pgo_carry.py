"""ps5/tools/pgo_carry.py gives a changed text the counts of the same places in the old one. No game text here: two made-up functions in the
translator's form (guest labels, one shared small function), and counts worked out by hand."""
from pathlib import Path
import contextlib
import importlib.util
import io
import os
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('pgo_carry', ROOT / 'ps5/tools/pgo_carry.py')
tool = importlib.util.module_from_spec(spec)
sys.modules['pgo_carry'] = tool   # (its worker processes look it up by name)
spec.loader.exec_module(tool)

HEAD = '''typedef unsigned long long u64;
typedef struct Ctx { u64 x[32]; unsigned n, z; u64 pages; } Ctx;
#define MARK(a) (((c->pages >> ((a) & 63)) & 1) ? (void)(c->x[20] = (a)) : (void)0)
#ifdef __LLVM_INSTR_PROFILE_GENERATE   /* (as nx2/rtgen.py does: a counting build leaves the small functions out) */
__attribute__((no_profile_instrument_function))
#endif
static __inline__ __attribute__((always_inline)) void store(Ctx *c, u64 a, u64 v) { *(u64 *)a = v; MARK(a); }
'''
# entered 10 times; the loop at L_00000104 goes round 1003 times (three more than its jumps say: the threads that counted raced, and the recorded
# number must stay), its test for n not below 3 holds 250 times; the way out by x9 is taken once, and n is below 3 there
OLD = HEAD + '''static __inline__ __attribute__((always_inline)) int below(Ctx *c, unsigned v) { return c->n < v; }
void f_00000100(Ctx *__restrict c)
{
    if (c->x[9]) goto L_00000120;
L_00000104:;
    store(c, c->x[1], c->x[2]);
    if (!below(c, 3)) { c->x[3]++; }
    c->x[0]--;
    if (c->x[0]) goto L_00000104;
    return;
L_00000120:;
    if (!below(c, 3)) { c->x[4] = 1; }
}
'''
# the same guest code written another way: the test of n once more before the loop, another new test in it, the last test turned
# into two statements, and below() a macro (nx2/fp_native.py makes macros of the float helpers)
NEW = HEAD + '''#define below(c, v) ((c)->n < (v))
void f_00000100(Ctx *__restrict c)
{
    u64 x0_ = c->x[0];
    if (!below(c, 3)) { c->x[6]++; }
    if (c->x[9]) goto L_00000120;
L_00000104:;
    store(c, c->x[1], c->x[2]);
    if (c->z > 7) { c->x[5]++; }
    if (!below(c, 3)) { c->x[3]++; }
    x0_ = x0_ - 1; c->x[0] = x0_;
    if (x0_) goto L_00000104;
    return;
L_00000120:;
    if (!below(c, 3)) { c->x[4] = 1; }
}
'''
# in the order of the text: the entry; the way out; the label; n is not below 3; back to the label; the other label; n there
OLD_COUNTS = [10, 1, 1003, 250, 990, 1, 0]
NEW_COUNTS = [10, None, 1, 1003, None, 250, 990, 1, 0]   # (None: a test nobody counted; any share of the times it is reached will do)
STORE, BELOW = [1003, 400], [1004]


def run(*args):
    """(exit code, what was printed)"""
    text, was = io.StringIO(), sys.argv
    sys.argv = ['pgo_carry.py', *map(str, args)]
    try:
        with contextlib.redirect_stdout(text):
            code = tool.main()
    finally:
        sys.argv = was
    return code, text.getvalue()


def main():
    try:
        clang = tool.tool('clang'), tool.tool('llvm-profdata')
    except SystemExit as e:
        print('SKIP:', e)
        return
    flags = [clang[0], '-target', 'x86_64-unknown-linux-gnu', '-ffreestanding', '-O2', '-w']
    # (a real tree's files and flags come from its ps5/build.py)
    tool.jobs_of = lambda tree, work, *_: (
        os.makedirs(work, exist_ok=True), ([(os.path.join(tree, 'code_hot_0.c'), flags)], dict(os.environ)))[1]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        shape = {}
        for name, text in (('old', OLD), ('new', NEW)):
            (tmp / name).mkdir()
            (tmp / name / 'code_hot_0.c').write_text(text)
            (tmp / 'w').mkdir(exist_ok=True)
            shape[name] = tool.compiled(str(tmp / name / 'code_hot_0.c'), flags, dict(os.environ), str(tmp / name), str(tmp / 'w'), False)
        f, small = 'f_00000100', next(n for n in shape['old'] if n.endswith('store'))
        assert small == 'code_hot_0.c:store'
        assert shape['old'][f][1] == len(OLD_COUNTS) and shape['new'][f][1] == len(NEW_COUNTS) and shape['old'][small][1] == 2
        assert shape['old'][f][0] != shape['new'][f][0], 'the two texts must differ in shape, or nothing is tested'
        recorded = tmp / 'recorded.profdata'
        tool.write_profile([(f, shape['old'][f][0], OLD_COUNTS), (small, shape['old'][small][0], STORE),
                            ('code_hot_0.c:below', shape['old']['code_hot_0.c:below'][0], BELOW), ('other', 7, [3, 1])], str(recorded), str(tmp))

        # what a profile fits: all of the old text, nothing of the new one
        assert run('--check', '--tree', tmp / 'old', '--profile', recorded, '--at-least', 60)[0] == 0
        code, text = run('--check', '--tree', tmp / 'new', '--profile', recorded, '--at-least', 60)
        assert code == 1 and 'WARNING' in text and 'fits 0 of 1' in text, text

        # onto the same text, by place: count for count
        assert run('--old', tmp / 'old', '--tree', tmp / 'old', '--profile', recorded, '--out', tmp / 'same.profdata', '--by-place')[0] == 0
        assert sorted(tool.read_profile(str(tmp / 'same.profdata'))) == sorted(tool.read_profile(str(recorded)))

        # onto the new text: the same places have the same counts, the new tests are within their blocks' counts, other files' entries stay
        code, text = run('--old', tmp / 'old', '--tree', tmp / 'new', '--profile', recorded, '--out', tmp / 'carried.profdata')
        assert code == 0 and '0 the same as before, 1 carried by place, 0 without counts' in text, text
        got = {n: (h, c) for n, h, c in tool.read_profile(str(tmp / 'carried.profdata'))}
        assert got[f][0] == shape['new'][f][0] and got[small] == (shape['new'][small][0], STORE) and got['other'] == (7, [3, 1]), got
        assert all(a == b for a, b in zip(got[f][1], NEW_COUNTS) if b is not None) and got[f][1][1] <= 10 and got[f][1][4] <= 1003, got[f]
        assert run('--check', '--tree', tmp / 'new', '--profile', tmp / 'carried.profdata', '--at-least', 99)[0] == 0

        # a text that is written while it is read (a translation still running) is refused, not mixed
        late = tmp / 'late.sh'
        late.write_text('#!/bin/sh\n"%s" "$@"; r=$?; echo >> "%s"; exit $r\n' % (flags[0], tmp / 'new' / 'code_hot_0.c'))
        late.chmod(0o755)
        flags[0] = str(late)
        try:
            run('--old', tmp / 'old', '--tree', tmp / 'new', '--profile', recorded, '--out', tmp / 'mixed.profdata')
            raise AssertionError('a text written meanwhile was accepted')
        except SystemExit as e:
            assert 'was written while it was read' in str(e), e
        assert not (tmp / 'mixed.profdata').exists()
        assert recorded.exists() and len(tool.read_profile(str(recorded))) == 4   # (the recorded one is never written)
    print('PASS: counts carried to the same places; a profile that no longer fits is said')


if __name__ == '__main__':
    main()
