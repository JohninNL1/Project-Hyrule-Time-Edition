"""Makes the downloads of a release: the builder with this source, one archive for Windows and one for macOS, and their SHA-256 sums.

    python3 -I builder/release.py [--out dist/release] [--draft]

Needs Go, on a Mac (lipo puts both kinds of Mac in one program). The source is what is committed; --draft takes the working tree as it is, to try
the archives before that. Nothing of a game or a console can come in: tests/test_repository_clean.py looks at the same files first.
"""
import argparse
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = "Project Hyrule Builder"
FACTS = {"MEMORY": "16 GB of memory at the least; 32 GB or more is much faster", "DISK": "80", "TIME": "about 3 hours for the first build on a fast computer, longer on a slower one, plus the downloads"}
START = {
    "windows": """  1. Unpack this whole folder to a disk with enough room, for example C:\\Hyrule. A short path without a cloud folder is best.
  2. Put your .nup file in it, beside hyrule-builder.exe.
  3. Double-click hyrule-builder.exe.
     Windows may say it does not know the program ("Windows protected your PC"): choose More info, then Run anyway.

""",
    "macos": """  1. Unpack this whole folder to a disk with enough room, and put your .nup file in it, beside hyrule-builder.
  2. Open Terminal. Type   cd   and a space, drag the unpacked folder into the window and press Enter.
  3. Type these two lines. The first is needed once: macOS blocks programs from the internet that Apple has not looked at.

       xattr -dr com.apple.quarantine .
       ./hyrule-builder

""",
}


def run(*command, **more):
    return subprocess.run([str(c) for c in command], check=True, **more)


def source_files(draft):
    git = ["git", "-C", str(ROOT)]
    if not draft and subprocess.check_output([*git, "status", "--porcelain"], text=True).strip():
        raise SystemExit("the source has changes that are not committed (--draft takes them along, for a try)")
    names = subprocess.check_output([*git, "ls-files", "-z", *(["-co", "--exclude-standard"] if draft else [])], text=True).split("\0")
    return sorted({n for n in names if n and (ROOT / n).is_file()})


def program(system, folder):
    """The builder for one system"""
    env = dict(os.environ, CGO_ENABLED="0")
    build = lambda out, goos, arch: run("go", "build", "-trimpath", "-ldflags=-s -w", "-o", out, ".", cwd=ROOT / "builder", env=dict(env, GOOS=goos, GOARCH=arch))
    if system == "windows":
        build(folder / "hyrule-builder.exe", "windows", "amd64")
        return folder / "hyrule-builder.exe"
    for arch in ("arm64", "amd64"):
        build(folder / arch, "darwin", arch)
    run("lipo", "-create", "-output", folder / "hyrule-builder", folder / "arm64", folder / "amd64")
    return folder / "hyrule-builder"


def text_for(system):
    text = (ROOT / "builder/START HERE.txt").read_text(encoding="utf-8")
    clean = "hyrule-builder.exe clean, in a command window" if system == "windows" else "./hyrule-builder clean"
    for key, value in {**FACTS, "START": START[system], "CLEAN": clean}.items():
        text = text.replace(f"@{key}@", value)
    assert "@" not in text.replace("@github", ""), "a place in START HERE.txt was not filled in"
    return (text.replace("\n", "\r\n") if system == "windows" else text).encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description="Make the release archives of the builder.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist/release")
    parser.add_argument("--draft", action="store_true")
    a = parser.parse_args()
    run(sys.executable, "-I", "-B", ROOT / "tests/test_repository_clean.py")
    for system in ("windows", "darwin"):   # (the tests run here and nowhere else; the Windows program itself can only be looked over on a Mac)
        run("go", "vet", "./...", cwd=ROOT / "builder", env=dict(os.environ, GOOS=system))
    run("go", "test", "-count=1", "./...", cwd=ROOT / "builder")
    version = (ROOT / "VERSION").read_text().strip().lstrip("v")
    files = source_files(a.draft)
    a.out.mkdir(parents=True, exist_ok=True)
    made = []
    with tempfile.TemporaryDirectory() as td:
        for system, kind in (("windows", "windows-x64.zip"), ("macos", "macos.tar.gz")):
            folder = Path(td) / system
            folder.mkdir()
            top = f"{NAME} {version}"
            entries = [(program(system, folder), None, 0o755), (None, ("START HERE.txt", text_for(system)), 0o644)]
            archive = a.out / f"ProjectHyrule-{version}-{kind}"
            archive.unlink(missing_ok=True)
            if system == "windows":
                with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
                    for path, text, _ in entries:
                        z.write(path, f"{top}/{path.name}") if path else z.writestr(f"{top}/{text[0]}", text[1])
                    for n in files:
                        z.write(ROOT / n, f"{top}/source/{n}")
            else:
                def plain(info, mode=None):   # (no name of the person who packs it)
                    info.uid = info.gid = 0
                    info.uname = info.gname = ""
                    info.mode = mode or (0o755 if info.mode & 0o100 else 0o644)
                    return info
                with tarfile.open(archive, "w:gz", compresslevel=9, format=tarfile.PAX_FORMAT) as t:
                    for path, text, mode in entries:
                        if path:
                            t.add(path, f"{top}/{path.name}", filter=lambda i: plain(i, 0o755))
                        else:
                            info = tarfile.TarInfo(f"{top}/{text[0]}")
                            info.size, info.mtime = len(text[1]), int((ROOT / "VERSION").stat().st_mtime)
                            t.addfile(plain(info, 0o644), io.BytesIO(text[1]))
                    for n in files:
                        t.add(ROOT / n, f"{top}/source/{n}", filter=plain)
            made.append(archive)
    sums = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in made)
    (a.out / "SHA256SUMS.txt").write_text(sums)
    for p in made:
        print(f"{p} {p.stat().st_size / 1e6:.0f} MB")
    print(sums, end="")


if __name__ == "__main__":
    main()
