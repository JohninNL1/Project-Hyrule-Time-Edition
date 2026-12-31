"""The builder's part inside its container (ps5/container/): the sources at one revision, downloads tried again, the early check of the game
file, and how far the long steps are. The real scripts, on small stand-ins."""
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BOX = ROOT / "ps5/container"


def bash(script, **env):
    r = subprocess.run(["bash", "-c", script], env=dict(os.environ, HYRULE_RETRY_SECONDS="0", **env), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return r.returncode, r.stdout


def moved(name, folder, **places):
    """A script with the container's fixed folders put elsewhere"""
    text = (BOX / name).read_text()
    for old, new in places.items():
        at = {"proj": "/proj/", "b": "/b/", "src": "/src/"}[old]
        text = re.sub(r"(?<![\w./}])" + at, f"{new}/", text)
    (folder / name).write_text(text)
    return folder / name


def sources(d):
    git = lambda *a: subprocess.run(["git", "-C", str(d / "far"), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True, text=True).stdout.strip()
    (d / "far").mkdir()
    git("init", "-q")
    git("config", "uploadpack.allowAnySHA1InWant", "true")
    for n in ("one", "two"):
        (d / "far/file").write_text(n)
        git("add", "file")
        git("commit", "-q", "-m", n)
    first = git("rev-parse", "HEAD~1")
    script = moved("sources.sh", d, proj=ROOT, b=d / "b", src=d / "src")
    ask = f'source "{script}"; source_tree Tree "file://{d}/far" {first} && git -C "$Tree" show {first}:file && echo " at $Tree"'
    code, said = bash(ask)
    assert code == 0 and "downloading Tree" in said and said.endswith(f"one at {d}/b/src/Tree\n"), said
    shutil.rmtree(d / "far")   # (there already: nothing is asked of the network)
    code, said = bash(ask)
    assert code == 0 and "downloading" not in said, said
    # a folder of the person's own that has the revision is used; one that has not is left alone
    (d / "src").mkdir()
    (d / "b/src/Tree").rename(d / "src/Tree")
    code, said = bash(ask)
    assert code == 0 and said.endswith(f"at {d}/src/Tree\n"), said
    code, said = bash(ask.replace(first, "0" * 40))
    assert code and said.count("attempt") == 4 and "could not be downloaded" in said, said
    assert (d / "src/Tree/.git").is_dir()


def again(d):
    script = moved("sources.sh", d, proj=ROOT)
    code, said = bash(f'source "{script}"; again bash -c "echo x >> {d}/n; [[ \\$(wc -l < {d}/n) -ge 3 ]]"')
    assert code == 0 and (d / "n").read_text() == "x\n" * 3 and said.count("once more") == 2, said


def game(d):
    (d / "p/ps5/tools").mkdir(parents=True)
    check = moved("check-game.sh", d, proj=d / "p", b=d / "b")
    (d / "p/ps5/tools/check_nup.py").write_text(f"import sys\nopen({str(d / 'asked')!r}, 'a').write('x')\nsys.exit(int(open({str(d / 'answer')!r}).read()))\n")
    nup = d / "game.nup"
    nup.write_text("a game")
    run = lambda: subprocess.run(["bash", str(check), str(nup)], capture_output=True, text=True).returncode
    if subprocess.run(["python3", "-I", "-c", "import zstandard, lz4"], capture_output=True).returncode:
        assert run() == 1   # (the check cannot run here: that is not the game's fault)
        return
    (d / "answer").write_text("1")
    assert run() == 3 and run() == 3 and not (d / "b/project-hyrule/work/.nup-checked").exists()
    (d / "answer").write_text("0")
    assert run() == 0 and run() == 0 and (d / "asked").read_text() == "xxx"   # (a good one is read once)
    # the build goes by the same mark: ps5/build_linux.sh
    mark = f'{nup.stat().st_size} {int(nup.stat().st_mtime)} {nup.resolve()}\n'
    assert (d / "b/project-hyrule/work/.nup-checked").read_text() == mark
    worker = (ROOT / "ps5/build_linux.sh").read_text()
    assert """mark="$(stat -c '%s %Y' -- "$game") $game\"""" in worker and 'check="$root/work/.nup-checked"' in worker
    nup.write_text("another game")
    (d / "answer").write_text("1")
    assert run() == 3


def progress(d):
    logs = d / "work/logs"
    logs.mkdir(parents=True)
    (d / "work/.nup-checked").write_text("x")
    os.utime(d / "work/.nup-checked", (1, 1))
    p = subprocess.Popen(["bash", str(BOX / "progress.sh"), str(d)], env=dict(os.environ, HYRULE_PROGRESS_SECONDS="0.1"), stdout=subprocess.PIPE, text=True)
    try:
        bank = [json.dumps({"total_programs": 57000, "verified_programs": n, "total_shards": 9, "verified_shards": 1, "elapsed_seconds": 1.5}) for n in (500, 1000)]
        (logs / "prepared-cache.log").write_text("starting\n" + "\n".join(bank) + "\n")
        assert p.stdout.readline() == "@@ shaders translated 1000 of 57000\n"
        with (logs / "prepared-cache.log").open("a") as f:
            f.write("".join(json.dumps({"driver_chunk_verified": n, "chunks": 64, "programs": 9}) + "\n" for n in (3, 1)))
        assert p.stdout.readline() == "@@ shaders compiled for the PS5 2 of 64 parts\n"
    finally:
        p.kill()
    # (the lines it goes by are still what the two steps print)
    assert "'total_programs':nprograms,'verified_programs':" in (ROOT / "nx2/prepare_program_bank.py").read_text()
    assert "{'driver_chunk_verified':part,'chunks':chunks," in (ROOT / "nx2/build_offline_driver.py").read_text()


def blocks(d):
    """The watcher of the shader blocks' memory: stand-ins for the blocks (by name and size) and for the container's memory"""
    (d / "memory.max").write_text(str(20 << 30))
    used = lambda percent: (d / "memory.stat").write_text(f"anon {(20 << 30) * percent // 100 + 1}\n")
    used(50)
    hold = "import sys, time; keep = bytearray(int(sys.argv[1]) << 20); keep[::4096] = b'x' * len(keep[::4096]); time.sleep(60)"
    state = lambda p: Path(f"/proc/{p.pid}/stat").read_text().rsplit(")", 1)[1].split()[0] if p.poll() is None else "ended"
    ps = []

    def until(want, seconds=15):
        for _ in range(seconds * 20):
            now = ["T" if state(p) in "Tt" else "ended" if p.poll() is not None else "runs" for p in ps]
            if now == want:
                return True
            time.sleep(0.05)
        return now
    try:
        for size in (90, 90, 90, 5):   # (three big ones, the oldest first, and a small one)
            ps.append(subprocess.Popen(["python3", "-I", "-c", hold, str(size), "offline_driver_cache"]))
            time.sleep(1.1)
        watcher = subprocess.Popen(["bash", str(BOX / "shader-blocks.sh"), "8", str(d / "budget")], stdout=subprocess.DEVNULL,
                                   env=dict(os.environ, SHADER_BLOCK_BIG_MB="60", SHADER_BLOCK_CGROUP=str(d), SHADER_BLOCK_SECONDS="0.1"))
        try:
            assert until(["runs", "runs", "T", "runs"]) is True, until(["runs"], 1)       # two of 8 GB fit in 20
            used(87)
            assert until(["runs", "T", "T", "runs"]) is True, until(["runs"], 1)          # short: the oldest big one alone
            used(80)
            time.sleep(1)
            assert until(["runs", "T", "T", "runs"], 1) is True, until(["runs"], 1)       # (a little less is not enough: no creeping up to the limit)
            used(60)
            assert until(["runs", "runs", "T", "runs"]) is True, until(["runs"], 1)
            used(94)
            assert until(["runs", "ended", "ended", "runs"]) is True, until(["runs"], 1)  # before the system ends the largest: the youngest big ones, never the oldest
            assert all(p.returncode == -9 for p in ps[1:3])
            time.sleep(0.5)
            assert until(["runs", "ended", "ended", "runs"], 1) is True
            used(10)
            for _ in range(100):
                if (d / "budget").read_text().strip() == "8":
                    break
                time.sleep(0.05)
            assert (d / "budget").read_text().strip() == "8"
        finally:
            watcher.kill()
    finally:
        for p in ps:
            p.kill()


def main():
    for script in BOX.glob("*.sh"):
        assert subprocess.run(["bash", "-n", str(script)]).returncode == 0, script
    if subprocess.run(["stat", "-c", "%s", "/"], capture_output=True).returncode:
        print("SKIP: needs GNU stat (Linux)")
        return
    for part in (sources, again, game, progress, blocks):
        with tempfile.TemporaryDirectory() as td:
            part(Path(td).resolve())
    print("PASS: sources at one revision, downloads tried again, the game file checked first and once, progress as the steps report it, and the shader blocks' memory")


if __name__ == "__main__":
    main()
