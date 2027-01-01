"""Nothing in the source is the game's, Sony's or private: no game file, console module, soundtrack, original art, key or personal path. And the
title's own name and pictures are the ones in the source. Looks at what git would publish (without git, as in a release: at every file of the source)."""
from pathlib import Path
import json, re, runpy, struct, subprocess
ROOT = Path(__file__).resolve().parents[1]
NAME = "Project Hyrule: Time Edition"
# (made from a game file or by a console's owner, or a console's own module)
NEVER = re.compile(r"\.(nup|nsp|nsz|xci|nca|nro|nso|keys|tik|cert|prx|sprx|self|sfo|pkg|ffpkg|ffpfsc?|elf|at9|bntx|bfres|bgyml|blarc|bfotf|bfwav|bfstm|bwav|sarc|szs|zs|"
                   r"spvpack|fgw|profraw|dll|exe|so|dylib|o|pyc|flac|mp3|wav|mp4)$|(^|/)(hyrule_arms\.bin|\.DS_Store|__pycache__|settings\.local\.json|\.env)($|/)", re.I)
PRIVATE = re.compile(rb"/home/(?!user\b|runner\b|you\b)[a-z][\w.-]+/|/Users/(?!you\b|name\b|runner\b)[A-Za-z][\w.-]+/|[A-Z]:\\+Users\\+(?!you\b|name\b)[A-Za-z][\w.-]+|"
                     rb"\b192\.168\.\d+\.\d+\b|-----BEGIN [A-Z ]*PRIVATE KEY|\bgh[pousr]_[A-Za-z0-9]{30,}|\bglpat-[\w-]{20,}")
BUILD_FOLDERS = {".git", "work", "dist", "deps", ".local", "output", "toolchains", "PS5 title"}
# The program's name of before 2026-12-31. It stands where the text names the projects this one comes from (their licence asks for that), and where
# an installed copy's old files are looked for; never as this program's own name: not in a file's name, a setting, a macro or a text it shows.
OLD_NAME = re.compile(r"[Ll]ongshot[-_.]\w+|LONGSHOT\w*|OBERON_\w*|\(longshot[),:]|Longshot PS5(?! Plus)|\"[^\"\n]*(?<!MagicBeanDev/)\bLongshot\b(?! Oberon)[^\"\n]*\"")
OLD_NAME_STAYS = re.compile(r"^(host/ps5/import_saves\.c|tests/test_(ps5_private_data|repository_clean)\.py|gpu/third_party/.*|third_party/.*/?PROVENANCE\.md|gpu/vk/oot_cheat_items\.h|"
                            r"nx2/ran_funcs\.txt|assets/pipeline_states/contrib/.*|docs/(credits|upstream-differences|ps5-startup-comparison|rendering-parity-audit)\.md|docs/reviews/.*)$")
OLD_LINK = re.compile(r"github\.com/rimidalv333/longshot-oberon\S*|PS5_Longshot\w*|\"\"\"[^\n]*|/\*[^\n]*")   # (and comments, which say where a change came from)
LINK = re.compile(r"\]\((?!https?:|mailto:|#)([^)#\s]+)(?:#[^)]*)?\)")


def files():
    git = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True) if (ROOT / ".git").exists() else None
    if git and not git.returncode:
        return sorted({n for n in git.stdout.decode().split("\0") if n and (ROOT / n).is_file()})
    found = (p.relative_to(ROOT) for p in ROOT.rglob("*") if p.is_file())
    return sorted(p.as_posix() for p in found if p.parts[0] not in BUILD_FOLDERS and "__pycache__" not in p.parts)   # (Python makes those while tests run)


def dds_size(path):
    data = path.read_bytes()
    assert data[:4] == b"DDS " and data[84:88] == b"DX10", path
    height, width = struct.unpack("<II", data[12:20])
    assert struct.unpack("<I", data[128:132])[0] == 98, f"{path}: not BC7 UNORM"   # (what the console's home screen took)
    assert len(data) == 148 + (width // 4) * (height // 4) * 16, f"{path}: {len(data)} bytes"
    return width, height


def main():
    for bad in ("a/oot.nup", "x/libScePsmlMfsr2b.prx", "ps5/sce_sys/snd0.at9", "a/.DS_Store", "title/mods/Common.bntx", "prod.keys", "title/hyrule_arms.bin"):
        assert NEVER.search(bad), bad
    for bad in (b"see /home/someone/work", b"/Users/someone/Downloads/a", b"C:\\Users\\Someone\\a", b"at 192.168.1.20 now"):
        assert PRIVATE.search(bad), bad
    names = files()
    assert len(names) > 1000, len(names)
    wrong = [n for n in names if NEVER.search(n)]
    assert not wrong, f"not for a public source: {wrong}"
    private = []
    for n in names:
        found = None if n == "tests/test_repository_clean.py" else PRIVATE.search((ROOT / n).read_bytes())
        if found:
            private.append((n, found[0][:60]))
    assert not private, f"private details: {private}"

    old = [n for n in names if re.search("longshot|oberon", n, re.I) and not n.startswith(("docs/reviews/", "assets/pipeline_states/contrib/"))]
    lost = []
    for n in names:
        data = (ROOT / n).read_bytes()
        if b"\0" in data[:4096]:
            continue
        text = data.decode("utf-8", "replace")
        if not OLD_NAME_STAYS.match(n):
            old += [f"{n}: {m[0][:60]}" for m in OLD_NAME.finditer(OLD_LINK.sub("", text))]
        if n.endswith(".md") and not n.startswith("third_party/"):
            lost += [f"{n}: {m[1]}" for m in LINK.finditer(text) if not ((ROOT / n).parent / m[1]).exists()]
    assert not old, f"the old name: {old[:20]} ({len(old)})"
    assert not lost, f"links to files that are not there: {lost}"

    art = ROOT / "ps5/sce_sys"
    param = json.loads((art / "param.json").read_text(encoding="utf-8"))
    assert {v["titleName"] for v in param["localizedParameters"].values() if isinstance(v, dict)} == {NAME}
    assert param["titleId"] == "PPSA93339"
    assert dds_size(art / "icon0.dds") == (512, 512)
    assert dds_size(art / "pic0.dds") == dds_size(art / "pic1.dds") == (3840, 2160)
    assert (art / "pic0.dds").read_bytes() != (art / "pic1.dds").read_bytes()
    icon = (art / "icon0.png").read_bytes()
    assert icon[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">IIBB", icon[16:26]) == (512, 512, 8, 6)
    # (the start-up screen's logo: a build needs no picture of its owner's)
    loading = runpy.run_path(str(ROOT / "ps5/loading_assets.py"))
    assert loading["DEFAULT_SOURCE"] == ROOT / "assets/logo.png"
    logo = loading["artwork_bytes"](loading["DEFAULT_SOURCE"])
    width, height = struct.unpack("<II", logo[8:16])
    assert logo[:8] == b"LDRGBA01" and (width, height) == (1536, 1024)
    print(f"PASS: {len(names)} source files without game files, console modules, original art or private details; the title is {NAME} with its own pictures")


if __name__ == "__main__":
    main()
