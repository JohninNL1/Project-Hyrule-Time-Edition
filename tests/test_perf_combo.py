"""ps5/tools/perf_combo.py changes four numbers in two files of the player's own .nup, and refuses anything it does not know. No game data here:
the parameter files and the .nup are made up."""
from pathlib import Path
import contextlib
import hashlib
import importlib.util
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('perf_combo', ROOT / 'ps5/tools/perf_combo.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
S32, F32 = tool.S32, tool.F32


def byml(values):
    """A parameter file with these (name, type, number) at its root"""
    names = sorted(n for n, _, _ in values)
    text = b''.join(n.encode() + b'\0' for n in names)
    head, at, offsets = 4 + 4 * (len(names) + 1), 0, []
    for n in names:
        offsets.append(head + at)
        at += len(n) + 1
    table = b'\xc2' + len(names).to_bytes(3, 'little') + struct.pack('<%dI' % (len(names) + 1), *offsets, head + at) + text
    table += bytes(-len(table) % 4)
    root = b'\xc1' + len(values).to_bytes(3, 'little')
    for n, kind, number in sorted(values):
        root += names.index(n).to_bytes(3, 'little') + bytes([kind]) + struct.pack(tool.FORMAT[kind], number)
    return struct.pack('<2sHIII', b'YB', 7, 16, 0, 16 + len(table)) + table + root


def numbers(data):
    return {n: struct.unpack_from(tool.FORMAT[t], data, at)[0] for n, (t, at) in tool.root_values(data).items()}


REAL = tool.FILES
GAME = [byml([(n, t, old) for n, t, old, _ in edits] + [('Another', S32, 7), ('ZLast', F32, 0.5)]) for _, _, edits in REAL]


def package(contents, title=(tool.TITLE_ID, tool.VERSION)):
    """Stands in for the .nup: the files under their paths, among others"""
    class Package:
        def __init__(self, path, strict):
            assert strict
            self.titles = [dict(id=tool.TITLE_ID, version=65536, exefs=0, romfs=1), dict(id=title[0], version=title[1], exefs=0, romfs=2)]

        def verify_walk(self, node):
            assert node == 2, 'the newest title'
            yield 'Shader/other.bin', (0, 0, 0, 0, 0, 0)
            for (rel, _, _), data in zip(REAL, contents):
                if data is not None:
                    yield rel, (0, 0, len(data), data, 0, 0)

        def copy_to(self, record, sink, name, packed):
            assert name in {rel for rel, _, _ in REAL}, 'a file it does not need was read'
            sink.write(record[3])
    return Package


def run(mods, contents=GAME, *more, known=GAME, **title):
    tool.nupmod.Nup = package(contents, **title)
    tool.FILES = tuple((rel, hashlib.sha256(d).hexdigest(), edits) for (rel, _, edits), d in zip(REAL, known))
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        code = tool.main(['x.nup', '--mods', str(mods), *more])
    return code, said.getvalue()


def files(mods):
    return sorted(str(p.relative_to(mods)) for p in Path(mods).rglob('*') if p.is_file())


def main():
    with tempfile.TemporaryDirectory() as tmp:
        fresh = lambda n=iter(range(99)): Path(tmp, str(next(n)))
        # off unless asked for, and each file with its two numbers changed and nothing else
        mods = fresh()
        assert run(mods)[0] == 0 and files(mods) == sorted('_PerfCombo/romfs/' + rel for rel, _, _ in REAL)
        for (rel, _, edits), before in zip(REAL, GAME):
            after = (mods / '_PerfCombo/romfs' / rel).read_bytes()
            want = numbers(before) | {n: new for n, _, _, new in edits}
            assert numbers(after) == want and len(after) == len(before) and want['Another'] == 7 and want['ZLast'] == 0.5
        assert run(mods)[0] == 0   # (again: there already)
        assert run(mods, GAME, '--on')[0] == 0 and (mods / 'PerfCombo').is_dir()

        def refused(contents=GAME, *more, prepare=None, **kw):
            mods = fresh()
            if prepare:
                prepare(mods)
            had = files(mods)
            code, said = run(mods, contents, *more, **kw)
            assert code == 1 and 'nothing written' in said and files(mods) == had, said
        refused([GAME[0], GAME[1] + b'\0'])                           # another file: the first, which is right, is not written either
        refused([GAME[0], None])                                      # not there
        refused(title=(tool.TITLE_ID, 65536 * 3))                     # another version
        refused(title=(tool.TITLE_ID + 0x1000, tool.VERSION))         # another game
        # (known by its hash, and still not what the edits were written for)
        odd = lambda values: [GAME[0], byml(values)]
        for values in ([('NPCFadeStart', F32, 24.0), ('NPCFadeEnd', F32, 30.0)], [('NPCFadeStart', S32, 25), ('NPCFadeEnd', F32, 30.0)],
                       [('NPCFadeEnd', F32, 30.0)]):
            refused(odd(values), known=odd(values))
        for data in (GAME[1][:-6], GAME[1][:9], b'BY' + GAME[1][2:], b''):
            refused([GAME[0], data], known=[GAME[0], data])

        def other(name):
            def make(mods):
                path = mods / name / 'romfs' / REAL[0][0]
                path.parent.mkdir(parents=True)
                path.write_bytes(b'the player\'s own')
            return make
        refused(prepare=other('_PerfCombo'))                          # never written over
        refused(GAME, '--on', prepare=other('AnotherShadowMod'))      # two mods on for one file
        refused(GAME, '--on', prepare=other('pack/deeper'))
        mods = fresh()
        other('_AnotherShadowMod')(mods)                              # (that one is off)
        assert run(mods, GAME, '--on')[0] == 0
    # what it makes stays out of git, on or off
    if shutil.which('git') and (ROOT / '.git').exists():
        for name in ('PerfCombo', '_PerfCombo'):
            for rel, _, _ in REAL:
                assert subprocess.run(['git', 'check-ignore', '-q', f'title/mods/{name}/romfs/{rel}'], cwd=ROOT).returncode == 0, rel
    print('PASS: four numbers in two files, off unless asked for; an unknown file, number, version or a second mod is refused')


if __name__ == '__main__':
    main()
