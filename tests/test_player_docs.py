"""The pages for players say what the title does: docs/controls.md has the buttons of the Button guide (gpu/headset/button_guide.h) and pictures made from
them, docs/settings.md every row the PS5's menu shows and no other, docs/troubleshooting.md only messages that the title and the builder really have."""
from pathlib import Path
import re, runpy
ROOT = Path(__file__).resolve().parents[1]
PAGES = ('docs/controls.md', 'docs/vr.md', 'docs/settings.md', 'docs/troubleshooting.md')
read = lambda name: (ROOT / name).read_text(encoding='utf-8')
squeeze = lambda t: re.sub(r'\s+', ' ', t)


def controls():
    make = runpy.run_path(str(ROOT / 'docs/make_controls.py')); page = read('docs/controls.md')
    guide = make['guide'](); assert [c['name'] for c in guide] == ['DualSense', 'PS VR2 Sense'] and sum(len(t['actions']) for c in guide for t in c['topics']) == 47
    assert make['filled'](page) == page, 'docs/controls.md is not what the Button guide says: python3 docs/make_controls.py'
    for c in guide:
        for t in c['topics']:
            for a in t['actions']: assert f"| **{a['what']}** | {a['button']} | {a['how']} |" in page, a['what']
    # the pictures: made from these buttons and this picture of the controllers, and on the page
    for name in make['PICTURES']:
        data = (ROOT / 'docs/images' / name).read_bytes(); assert data[:3] == b'\xff\xd8\xff' and len(data) < 600_000 and f'](images/{name})' in page, name
    assert make['made_from']() in page, 'the pictures of docs/controls.md are of other buttons: python3 docs/make_controls.py'


def settings():
    page = read('docs/settings.md'); table = read('gpu/vk/vk_menu.cpp'); rows = table[table.index('\nRow rows[] = {'):]; rows = set(re.findall(r'\{TAB_\w+, "([^"]+)"', rows[:rows.index('\n};')]))
    listed = re.findall(r'\{"([^"]+)", ?(?:nullptr|"|\n)', read('gpu/vk/ps5_menu_rows.h').split('kShown[] = {')[1].split('\n};')[0])
    assert len(listed) > 45, listed
    want = set(listed) | {'Button guide', 'Adaptive 4K', 'QSSR sharpening', 'PSSR scale', 'VR view', 'VR turning', 'VR gestures', 'VR picture'}; told = set(re.findall(r'^\| \*\*([^*]+)\*\* \|', page, re.M))
    modes = set(re.findall(r'^    \{"([^"]+)", "', read('host/ps5_picture_mode.h'), re.M)); eyes = set(re.findall(r'^    \{"([^"]+)", "', read('host/ps5_vr_picture.h'), re.M)); assert len(modes) == 6 and len(eyes) == 4
    name = lambda r: r.rstrip(':')
    assert want <= rows, want - rows
    assert {name(r) for r in want} | modes == told, ('not told', {name(r) for r in want} | modes - told, 'not there', told - modes - {name(r) for r in want})
    assert all(e in read('docs/vr.md') for e in eyes)


def messages():
    page = read('docs/troubleshooting.md'); said = re.findall(r'^### "([^"]+)"', page, re.M); assert len(said) >= 12, said
    texts = ''.join(squeeze(read(n)) for n in ('gpu/package_files.h', 'gpu/vk/vk_main.cpp', 'host/ps5/data_dir.c', 'host/ps5/import_saves.c', 'third_party/psvr2/psvr2.c', 'third_party/psvr2/gaze.h', 'ps5/tools/check_nup.py'))
    texts += ''.join(squeeze(p.read_text(encoding='utf-8')) for p in (ROOT / 'builder').glob('*.go') if not p.name.endswith('_test.go')); texts = re.sub(r'%016X v%d|%[ds]', '…', texts.replace('" "', ''))
    for m in said: assert m.rstrip('.') in texts, f'no such message: {m}'


def pages():
    titles = {}
    for name in PAGES:
        text = read(name); titles[name] = {re.sub(r'[^\w\- ]', '', h.lower()).replace(' ', '-') for h in re.findall(r'^#+ (.+)$', text, re.M)}
        assert f']({name})' in read('README.md') and f']({Path(name).name})' in read('docs/README.md'), f'no way to {name}'
        # Create is the console's own button: nothing we tell a player to press is on it. And nobody has played this on a PS5 Pro
        for line in text.splitlines():
            assert not re.search(r'"Create|\*\*Create\*\*|Create \+|\+ Create', line), (name, line[:120])
        assert 'PS5 Pro' not in text or re.search(r'experimental[^.|\n]*not (?:been )?tested', text), name
    for name in (*PAGES, 'README.md', 'docs/README.md'):
        for to, part in re.findall(r'\]\(([\w./-]*)#([\w-]+)\)', read(name)):
            at = (Path(name).parent / to).as_posix() if to else name
            if at in titles: assert part in titles[at], f'{name}: no such part: {to}#{part}'


def main():
    controls(), settings(), messages(), pages()
    print('PASS: the pages for players: the buttons of the Button guide with their pictures, every row of the PS5 menu, messages that exist, and a way to each page')


if __name__ == '__main__': main()
