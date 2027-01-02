"""The controls page for players, from the title's own Button guide (gpu/headset/button_guide.h): its tables in docs/controls.md, and the pictures of both
controllers with what each button does. Run it after a change of a button: python3 docs/make_controls.py (the pictures need Pillow).
tests/test_player_docs.py says when that was forgotten."""
from pathlib import Path
import hashlib, re
ROOT = Path(__file__).resolve().parents[1]
GUIDE, PAGE, SHEET, IMAGES = ROOT / 'gpu/headset/button_guide.h', ROOT / 'docs/controls.md', ROOT / 'assets/controllers.png', ROOT / 'docs/images'
# each picture: the controller, and the parts of the sheet it has under one another (which picture there, from and to, in thousandths of its height)
PICTURES = {'dualsense.jpg': ('DualSense', 1800, 430, .5875, (('kShoulders', 165, 825), ('kFace', 20, 985))),
            'sense-controllers.jpg': ('PS VR2 Sense', 1900, 400, .56, (('kSense', 100, 880), ('kGrips', 90, 860)))}   # (..., its width, the room for words at each side, its scale, the parts)
WORDS = {'These settings': 'Settings menu', 'Headset: straight ahead': 'In the headset: straight ahead', 'Headset: other view': 'In the headset: other view'}   # (outside the menu itself)
SHORT = {'Take the sword': 'Behind your back: take the sword', 'Take the shield': 'Behind your back: take the shield', 'Raise the shield': 'in front: raise it'}   # (on the pictures)
ORDER = ('kFace', 'kShoulders', 'kSense', 'kGrips')


def guide():
    """[{name, topics: [{name, actions: [{what, button, how, marks: [(picture, x, y, r, name)]}]}]}]"""
    text = GUIDE.read_text(encoding='utf-8'); found = {}
    for space in ('pad', 'sense'):
        part = text[text.index(f'namespace {space} {{'):]; part = part[:part.index('\n}\n')]
        marks = {m[1]: (m[2], int(m[3]), int(m[4]), int(m[5]), m[6]) for m in re.finditer(r'(\w+)\{(k\w+), (\d+), (\d+), (\d+), "([^"]+)"\}', part)}
        for name, lines in re.findall(r'constexpr Action (\w+)\[\] = \{\n(.*?)\n\};', part, re.S):
            found[f'{space}::{name}'] = [dict(what=WORDS.get(m[1], m[1]), button=m[2], how=m[3], marks=[marks[k.strip()] for k in (m[4] or '').split(',') if k.strip()])
                                         for m in re.finditer(r'\{"([^"]+)", "([^"]+)", "([^"]+)"(?:, \{([^}]*)\})?\}', lines)]
            assert len(found[f'{space}::{name}']) == lines.count('\n') + 1, name
    table = text[text.index('kControllers[] = {'):]
    return [dict(name=c[0], topics=[dict(name=n, actions=found[a]) for n, a in re.findall(r'topic\("([^"]+)", ([\w:]+)\)', c[1])]) for c in re.findall(r'\{"([^"]+)", \{(topic\(.*?)\}, \d\}', table[:table.index('\n};')])]


def tables(controller):
    out = []
    for t in controller['topics']:
        out += [f"### {controller['name']}: {t['name'].lower()}", '', '| What | Press | How |', '| --- | --- | --- |', *(f"| **{a['what']}** | {a['button']} | {a['how']} |" for a in t['actions']), '']
    return '\n'.join(out)


def made_from():
    """What the pictures were made from, as a line on the page that a reader does not see"""
    marks = repr([(c['name'], a['what'], a['button'], a['marks']) for c in guide() for t in c['topics'] for a in t['actions']])
    return f"<!-- pictures: {hashlib.sha256(marks.encode() + SHEET.read_bytes()).hexdigest()[:16]} -->"


def filled(page):
    for c in guide():
        start, end = f"<!-- buttons: {c['name']} -->", '<!-- end of the buttons -->'; a = page.index(start) + len(start); b = page.index(end, a)
        page = page[:a] + '\n\n' + tables(c) + '\n' + page[b:]
    return page


def labels(controller, pictures):
    """Each button once, with all it does by itself: {mark: [what, ...]}. What takes two buttons is only in the tables"""
    found = {}
    for t in controller['topics']:
        for a in t['actions']:
            if len(a['marks']) != 1: continue
            m = a['marks'][0]; key = next((k for k in found if k[:3] == m[:3]), m); said = SHORT.get(a['what'], a['what']) + (' (hold)' if a['button'].endswith(', held') else ' (click)' if a['button'] in ('L3', 'R3') else '')
            if a['button'].startswith('D-pad'): key = (*m[:4], a['button'])
            if key in found: said = said[0].lower() + said[1:]
            if said not in found.setdefault(key, []): found[key].append(said)
    assert {k[0] for k in found} == set(pictures), found.keys()
    return found


def draw(name):
    from PIL import Image, ImageDraw, ImageFont
    title, width, board, k, parts = PICTURES[name]; controller = next(c for c in guide() if c['name'] == title); sheet = Image.open(SHEET).convert('RGBA'); half = round(800 * k)
    fonts = ROOT / 'third_party/fonts/libertinus'; strong, body = (ImageFont.truetype(str(fonts / f), n) for f, n in (('LibertinusSans-Bold.ttf', 31), ('LibertinusSans-Regular.ttf', 27)))
    heights = [round((b - a) * 960 * k / 1000) for _, a, b in parts]; gap, edge = 26, 36; whole = Image.new('RGB', (width, sum(heights) + gap * (len(parts) - 1) + 2 * edge)); pen = ImageDraw.Draw(whole, 'RGBA')
    for y in range(whole.height):   # (the menu's own brown, lighter at the top)
        t = y / whole.height; pen.line([(0, y), (width, y)], tuple(round(a + (b - a) * t) for a, b in zip((74, 62, 46), (34, 27, 19))))
    gold, ink, dark = (240, 205, 120), (250, 242, 224), (20, 13, 6)
    said = labels(controller, [p for p, _, _ in parts]); top = edge
    for (which, a, b), h in zip(parts, heights):
        y0 = ORDER.index(which) * 960; piece = sheet.crop((0, y0 + round(a * .96), 1600, y0 + round(b * .96))); piece = piece.resize((2 * half, h), Image.LANCZOS); 
        for x, part in ((board, piece.crop((0, 0, half, h))), (width - board - half, piece.crop((half, 0, 2 * half, h)))): whole.paste(part, (x, top), part)
        at = lambda m: (board + m[1] * 1.6 * k if m[1] <= 500 else width - board - (1000 - m[1]) * 1.6 * k, top + (m[2] - a) * .96 * k)
        inner = lambda m: which == 'kSense' and abs(m[1] - 500) < 200; column = lambda m: 1 if m[1] == 500 or inner(m) else 0 if m[1] < 500 else 2
        for place, x0, x1 in ((0, 20, board - 20), (1, width // 2 - 135, width // 2 + 135), (2, width - board + 20, width - 20)):
            mine = sorted((m for m in said if m[0] == which and column(m) == place and m[1] != 500), key=lambda m: (m[2], m[1])); boxes = []
            for m in mine:
                rows = wrapped(pen, body, ', '.join(said[m]), x1 - x0 - 24); boxes.append([m, rows, 46 + 32 * len(rows)])
            # each beside its button where there is room, in order from the top, and none over another
            y = [at(m)[1] - bh / 2 for m, _, bh in boxes]
            for _ in range(200):
                for i in range(len(y)):
                    if i and y[i] < y[i - 1] + boxes[i - 1][2] + 12: d = (y[i - 1] + boxes[i - 1][2] + 12 - y[i]) / 2; y[i] += d; y[i - 1] -= d
                    y[i] = min(max(y[i], top - 20), top + h + 20 - boxes[i][2])
            for (m, rows, bh), by in zip(boxes, y):
                px, py = at(m); r = m[3] * 1.6 * k + 4; ex, ey = (x1 if px > x1 else x0), by + bh / 2; d = max(1, ((ex - px) ** 2 + (ey - py) ** 2) ** .5)
                line = [(px + (ex - px) * r / d, py + (ey - py) * r / d), (ex, ey)]; pen.line(line, dark + (230,), 8); pen.line(line, gold, 3)
                pen.ellipse((px - r, py - r, px + r, py + r), outline=dark + (230,), width=8); pen.ellipse((px - r + 2, py - r + 2, px + r - 2, py + r - 2), outline=gold, width=4)
                pen.rounded_rectangle((x0, by, x1, by + bh), 8, fill=dark + (225,), outline=gold, width=2); pen.text((x0 + 14, by + 5), m[4], gold, strong)
                for i, row in enumerate(rows): pen.text((x0 + 14, by + 41 + 32 * i), row, ink, body)
        for m in (m for m in said if m[0] == which and m[1] == 500):   # (the touchpad: room enough on it)
            px, py = at(m); words = ', '.join(said[m]); w = max(strong.getlength(m[4]), body.getlength(words)) / 2 + 18
            pen.rounded_rectangle((px - w, py - 42, px + w, py + 42), 8, fill=dark + (225,), outline=gold, width=2); pen.text((px - strong.getlength(m[4]) / 2, py - 38), m[4], gold, strong); pen.text((px - body.getlength(words) / 2, py), words, ink, body)
        top += h + gap
    IMAGES.mkdir(exist_ok=True); whole.save(IMAGES / name, quality=88, optimize=True); return whole.size


def wrapped(pen, font, text, room):
    rows = ['']
    for word in text.split(' '):
        if rows[-1] and font.getlength(rows[-1] + ' ' + word) > room: rows.append(word)
        else: rows[-1] = (rows[-1] + ' ' + word).strip()
    return rows


if __name__ == '__main__':
    for name in PICTURES: print(name, *draw(name))
    page = filled(PAGE.read_text(encoding='utf-8')); page, n = re.subn(r'<!-- pictures: ?\w* -->', made_from(), page); assert n == 1
    PAGE.write_text(page, encoding='utf-8'); print('docs/controls.md')
