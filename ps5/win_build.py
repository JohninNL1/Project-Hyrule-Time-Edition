"""Native Windows extraction, lifting and title assembly worker for ps5/build_title.py."""
import argparse
import ctypes
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TITLE_ID = "PPSA93339"
EXEFS_SHA256 = {
    "main": "2591fb99008d0814f8056c3f36b36790048ed857ff0ae2bb3a4c1e37b960a4de",
    "main.npdm": "94c154d83cbaca00d092958cc2b3a0494d7308fe49de8cb33ece7e9e67303ea7",
    "rtld": "219f25ef4a64a704e86dacfeb25d9e8977045f2145e629268b94baf34d5e0bbe",
    "sdk": "3ae3cd4cf340d72bdaba9e6f66016a74c1eae13737a5f7299375ed6654b9b1c5",
    "subsdk0": "0d32c4bdbcfcfa1c4110c37eff18eaf70061a55090b7fedc741a2e37224065ba",
}
ROMFS_PARTS = "Shader/,Layout2Shader/,Lib/,Movie/Ndve/,Effect/,Pack/ZsDic.pack.zs,System/Resource/,UI/Layout2Archive/,Font2/"
T0 = time.time()


def die(msg):
    print("\nbuild: %s" % msg, file=sys.stderr, flush=True)
    sys.exit(1)


def step(msg):
    print("\n==> %s" % msg, flush=True)


def note(msg):
    print("    %s" % msg, flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# What the translation reads: the lifter and what it imports, the game's patches, the translator, the lists they go by. The same list as
# ps5/build_linux.sh's lift_files; tests/test_lift_stamp.py holds both to what nx2/lift.py imports
LIFT_FILES = (
    "nx2/lift.py", "nx2/scalarfp.py", "nx2/cmpflags.py", "nx2/fastvec.py", "nx2/guest_locals.py", "nx2/vecfp.py", "nx2/fastfp.py", "nx2/fpxkeep.py",
    "nx2/ran_funcs.txt", "nx2/oot_site_fixes.py", "nx2/oot_patches.py", "nx2/split_hot.py", "ps5/profiles/hot_funcs_hyrule_v3.txt",
    "nx2/lift_guard.py", "nx2/lift_guard.txt",
    "nx2/adr_entries.py", "nx2/chunks.py", "nx2/entry_hooks.py", "nx2/image.py", "nx2/insn.py", "nx2/kit.py", "nx2/lift_fixes.py",
    "nx2/lifted_c.py", "nx2/nso2.py", "nx2/oot_fov.py", "nx2/oot_headset.py", "nx2/oot_jitter.py", "nx2/oot_shadow.py", "nx2/oot_wide.py", "nx2/poll.py",
    "nx2/standalone.py", "nx2/suyu_rt_fixes.py", "nx2/whole_write.py", "third_party/a64-kit/hos/nx_image.py",
    "third_party/a64-kit/lift/a64_lift.py", "third_party/a64-kit/lift/a64_rtgen.py", "third_party/a64-kit/lift/a64emit.cpp",
    "third_party/a64-kit/lift/a64emit.py", "third_party/a64-kit/lift/build_emit.py", "third_party/a64-kit/lift/suyu/arm64_to_c.h",
    "third_party/a64-kit/tools/nso.py", "third_party/a64-kit/tools/toolchain.py")
HOST_HOOK = re.compile(r"^(?:HLE|ENTRY_HOOK_SYM|ENTRY_HOOK_SYM_FROM)\([^)\r\n]*\)|^void imp_[A-Za-z0-9_]+\(Ctx", re.M)


def lift_inputs(root=ROOT):
    """The lift stamp's text: each file's hash and name (one that is not there adds no line), then the names of the host's hooks,
    which decide the SDK functions the lift replaces and the stubs it writes (nx2/standalone.py, nx2/entry_hooks.py)"""
    text = ""
    for name in LIFT_FILES:
        path = os.path.join(root, *name.split("/"))
        if os.path.isfile(path):
            text += sha256(path) + "  " + name + "\n"
    host, hooks = os.path.join(root, "host"), []
    for name in sorted(os.listdir(host)) if os.path.isdir(host) else ():
        if name.endswith(".c"):
            with open(os.path.join(host, name), encoding="utf-8", errors="replace") as f:
                hooks += HOST_HOOK.findall(f.read())
    return text + "".join(hook + "\n" for hook in sorted(hooks))


def run(log_name, cmd, env=None):
    """quiet while it works (a dot a minute), the end of its log when it fails"""
    log = os.path.join(ROOT, "work", "logs", log_name + ".log")
    start = time.time()
    with open(log, "w", newline="\n") as f:
        p = subprocess.Popen(cmd, stdout=f, stderr=subprocess.STDOUT, cwd=ROOT, env=env)
        while p.poll() is None:
            time.sleep(1)
            if int(time.time() - start) % 60 == 0 and time.time() - start > 1:
                note("... still working (%d min)" % ((time.time() - start) // 60))
                time.sleep(1)
    if p.returncode:
        with open(log, encoding="utf-8", errors="replace") as f:
            print("".join(f.readlines()[-40:]), file=sys.stderr)
        die("that step failed; the whole log: " + log)
    note("done in %d s" % (time.time() - start))


def rmtree(path):
    if os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=False, onerror=lambda f, p, e: (os.chmod(p, 0o700), f(p)))
    elif os.path.exists(path):
        os.remove(path)


def mem_gb():
    if os.name == "nt":
        class MS(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong), ("sullAvailExtendedVirtual", ctypes.c_ulonglong)]
        m = MS()
        m.dwLength = ctypes.sizeof(MS)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.ullTotalPhys // (1 << 30)
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") // (1 << 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("game")
    ap.add_argument("--tools", required=True)
    ap.add_argument("--jobs", type=int)
    ap.add_argument("--skip-hash-check", action="store_true")
    ap.add_argument("--log", help="also write worker output to this file")
    a = ap.parse_args()
    if a.log:
        class Tee:
            def __init__(self, a_, b_):
                self.a, self.b = a_, b_
            def write(self, t):
                self.a.write(t)
                self.a.flush()
                self.b.write(t)
                self.b.flush()
            def flush(self):
                self.a.flush()
                self.b.flush()
        logf = open(a.log, "a", encoding="utf-8", newline="\n")
        logf.write("\n---- %s ----\n" % time.strftime("%Y-%m-%d %H:%M:%S"))
        sys.stdout, sys.stderr = Tee(sys.stdout, logf), Tee(sys.stderr, logf)
    game = os.path.abspath(a.game)
    if not os.path.isfile(game):
        die("no such file: " + game)
    tools = os.path.abspath(a.tools)
    deps = os.environ["PS5_DEPS"]
    staging = os.environ["PS5_DIST"]
    os.chdir(ROOT)
    os.makedirs(os.path.join(ROOT, "work", "logs"), exist_ok=True)

    step("this PC")
    exe = ".exe" if os.name == "nt" else ""
    llvm = os.path.join(tools, "llvm", "bin")
    python = sys.executable
    for need in (os.path.join(llvm, "clang" + exe), os.path.join(llvm, "ld.lld" + exe), os.path.join(tools, "bin", "a64emit.dll"),
                 os.path.join(tools, "bin", "zbic.dll"), os.path.join(tools, "bin", "ps5-native-tool" + exe),
                 os.path.join(deps, "ps5-payload-sdk"), os.path.join(deps, "PS5_Vulkan")):
        if not os.path.exists(need):
            die("missing %s: the builder's tools folder or the release's deps/ is incomplete" % need)
    try:
        import capstone, unicorn, numpy, zstandard, lz4  # noqa: F401
    except ImportError as e:
        die("the bundled Python is missing a package: %s" % e)
    if subprocess.run([os.path.join(llvm, "clang" + exe), "--version"], capture_output=True).returncode:
        die("the bundled clang does not run")
    # (the prebuilt helpers in the places the lift and the .nup reader look: a64emit's with build_emit.py's stamp, so it is used
    # as it is and not built again)
    lift_dir = os.path.join(ROOT, "third_party", "a64-kit", "lift")
    shutil.copyfile(os.path.join(tools, "bin", "a64emit.dll"), os.path.join(lift_dir, "a64emit.dll"))
    key = hashlib.sha1(b"".join(open(os.path.join(lift_dir, f), "rb").read()
                                for f in ("a64emit.cpp", os.path.join("suyu", "arm64_to_c.h")))).hexdigest()
    with open(os.path.join(lift_dir, "a64emit.dll.sha1"), "w") as f:
        f.write(key)
    shutil.copyfile(os.path.join(tools, "bin", "zbic.dll"), os.path.join(ROOT, "third_party", "zbic", "zbic.dll"))
    env = dict(os.environ)
    env["PATH"] = llvm + os.pathsep + os.path.dirname(python) + os.pathsep + env.get("PATH", "")
    env.update(PS5_CLANG=os.path.join(llvm, "clang" + exe), LLVM_CONFIG=os.path.join(llvm, "llvm-config" + exe),
               PS5_PAYLOAD_SDK=os.path.join(deps, "ps5-payload-sdk"), PS5_VULKAN=os.path.join(deps, "PS5_Vulkan"),
               PS5_MIHAWKGEN=os.path.join(deps, "PS5_MihawkGen"), PS5_DEPS=deps,
               PS5_NATIVE_TOOL=os.path.join(tools, "bin", "ps5-native-tool" + exe), PYTHONUTF8="1")
    for k in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(k, None)
    os.environ.update(env)
    gb = mem_gb()
    jobs = a.jobs or max(1, min(os.cpu_count() or 1, gb // 4))
    note("ok: %d cores, %d GB of memory, %d files at once (--jobs)" % (os.cpu_count() or 1, gb, jobs))
    for k in ("RX_FP_NATIVE", "PS5_PGO", "PS5_VK_PGO", "PS5_GAME_OPT", "PS5_HOT_OPT", "RX_MARK_BITMAP", "PS5_NATIVE_TLS"):
        if os.environ.get(k):
            note("%s=%s" % (k, os.environ[k]))

    step("your game file")
    check = os.path.join(ROOT, "work", ".nup-checked")
    st = os.stat(game)
    mark = "%d %d %s" % (st.st_size, int(st.st_mtime), game)
    if a.skip_hash_check:
        mark += " [unchecked]"
        note("not checked (--skip-hash-check)")
    elif os.path.exists(check) and open(check).read().strip() == mark:
        note("checked already")
    else:
        note("(if this check fails on a dump you know is good, run the same command again with --skip-hash-check at the end)")
        r = subprocess.run([python, "-I", "-X", "utf8", os.path.join(ROOT, "ps5", "tools", "check_nup.py"), game], env=env)
        if r.returncode:
            die("%s is not a good .nup of Ocarina of Time 1.1.1 (see above). If you are sure it is your own good dump, run "
                "build.cmd again with --skip-hash-check (unsupported)" % os.path.basename(game))
        with open(check, "w") as f:
            f.write(mark + "\n")

    def exefs_ok():
        if a.skip_hash_check:
            return True
        d = os.path.join(ROOT, "work", "game", "exefs")
        return all(os.path.isfile(os.path.join(d, n)) and sha256(os.path.join(d, n)) == h for n, h in EXEFS_SHA256.items())

    step("the game's program: read out of the .nup and translated to C (5 to 15 minutes)")
    lift_mark = mark + " " + hashlib.sha256(lift_inputs().encode()).hexdigest()[:16]
    done_file = os.path.join(ROOT, "work", "lift", ".done")
    if os.path.isfile(os.path.join(ROOT, "work", "lift", "sa", "gen", "a64_table.c")) and \
            os.path.isfile(os.path.join(ROOT, "work", "lift", "sa", "image", "image.bin")) and \
            os.path.exists(done_file) and open(done_file).read().strip() == lift_mark:
        note("done already, from this file")
    else:
        if os.path.exists(done_file):
            os.remove(done_file)
        for attempt in (1, 2, 3):
            rmtree(os.path.join(ROOT, "work", "game"))
            run("game-extract", [python, "-I", "-u", "-X", "utf8", "nx2/nup.py", game, "--only", "exefs", "--extract",
                                 os.path.join(ROOT, "work", "game")], env)
            if exefs_ok():
                break
            note("the extracted program does not match its hash (attempt %d): extracting it again" % attempt)
            if attempt == 3:
                die("the game's program never extracted right: not Ocarina of Time 1.1.1, or this PC's memory is unstable")
        os.makedirs(os.path.join(ROOT, "work", "lift", "image"), exist_ok=True)
        lenv = dict(env, OOT_WORK=os.path.join(ROOT, "work", "lift"),
                    A64_HOT_FUNCS=os.path.join(ROOT, "ps5", "profiles", "hot_funcs_hyrule_v3.txt"), A64_HOT_CHUNK="1")
        run("game-lift", [python, "-I", "-u", "-X", "utf8", "nx2/lift.py", "--standalone", "--write", "--exefs",
                          os.path.join(ROOT, "work", "game", "exefs"), "--work", os.path.join(ROOT, "work", "lift")], lenv)
        run("game-split-hot", [python, "-I", "nx2/split_hot.py", "work/lift/sa/gen"], env)
        run("game-patches", [python, "-s", "-E", "nx2/oot_patches.py", "work/lift/sa/gen"], env)
        with open(done_file, "w") as f:
            f.write(lift_mark + "\n")

    step("the game's shader list and button prompts, from its files (5 to 10 minutes)")
    romfs = os.path.join(ROOT, "work", "romfs")
    assets = os.path.join(ROOT, "work", "assets")
    adone = os.path.join(assets, ".done")
    shader_list = os.path.join(assets, "hyrule_shaders.bin")
    drawn = subprocess.run([python, "-I", "-X", "utf8", "nx2/prompt_assets.py", "--stamp"], check=True, capture_output=True,
                           text=True, env=env, cwd=ROOT).stdout.strip()   # (another once the pictures' drawing changes)
    if os.path.isfile(shader_list) and os.path.exists(adone) and open(adone).read().strip() == mark + " " + drawn:
        note("done already, from this file")
    else:
        # (only the pictures' drawing changed: the shader list, which the prepared package is made for, stays as it is)
        listed = os.path.isfile(shader_list) and os.path.exists(adone) and open(adone).read().startswith(mark)
        if not listed:
            rmtree(assets)
        rmtree(os.path.join(assets, "prompts"))
        rmtree(romfs)
        os.makedirs(assets, exist_ok=True)
        extract = os.path.join(ROOT, "work", "romfs-extract")
        run("game-romfs", [python, "-I", "-u", "-X", "utf8", "nx2/nup.py", game, "--only", "romfs", "--extract", extract,
                           "--romfs-parts", ROMFS_PARTS], env)
        found = heads = None
        for base, dirs, files in os.walk(extract):
            depth = os.path.relpath(base, extract).count(os.sep) + 1
            if depth > 3:
                dirs[:] = []
                continue
            if found is None and "romfs" in dirs and depth <= 2:
                found = os.path.join(base, "romfs")
            if heads is None and "romfs_zstd_heads.txt" in files:
                heads = os.path.join(base, "romfs_zstd_heads.txt")
        if not found:
            die("the .nup's romfs was not extracted; the log: work/logs/game-romfs.log")
        if heads and len(open(heads).readlines()) > 1:
            die("game files failed their hashes as they were extracted (%s lists them): run again" % heads)
        shutil.move(found, romfs)
        rmtree(extract)
        if not listed:
            run("shader-list", [python, "-I", "-X", "utf8", "nx2/shader_census.py", romfs, "--out", shader_list], env)
        with open(os.path.join(ROOT, "work", "logs", "prompts.log"), "w", newline="\n") as f:
            r = subprocess.run([python, "-I", "-X", "utf8", "nx2/prompt_assets.py", "--romfs", romfs, "--out",
                                os.path.join(assets, "prompts"), "--fixed", "ps5"], stdout=f, stderr=subprocess.STDOUT, env=env)
        if r.returncode == 0:
            note("button prompts made")
        else:
            rmtree(os.path.join(assets, "prompts"))
            note("warning: the button prompts were not made (the log: work/logs/prompts.log)")
        rmtree(romfs)
        with open(adone, "w") as f:
            f.write(mark + " " + drawn + "\n")
    # (the player's hands in the PS VR2; without this file the game is built all the same, and Link's hands stay with Link)
    with open(os.path.join(ROOT, "work", "logs", "link-arms.log"), "w", newline="\n") as f:
        r = subprocess.run([python, "-I", "-X", "utf8", "nx2/link_arms.py", "--game", game, "--assets", assets, "--mark", mark], stdout=f,
                           stderr=subprocess.STDOUT, env=env, cwd=ROOT)
    note("Link's arms for the headset are there" if r.returncode == 0 else
         "warning: Link's arms for the headset were not made (the log: work/logs/link-arms.log)")

    prepared=env.get("PS5_PREPARED_CACHE")
    if not prepared:
        die("Native Windows builds require --prepared-cache DIR. Prepare the complete shader and driver package on Linux/WSL first.")
    run("prepared-cache-check",[python,"-I","-B","ps5/prepared_cache.py",prepared,
                               "--seed",os.path.join(assets,"hyrule_shaders.bin"),
                               "--profile",env["PS5_STARTUP_PROFILE"]],env)
    step("the title: the game, the runtime and the renderer compiled and linked (30 to 90 minutes the first time)")
    tenv = dict(env, PS5_VK_PGO=os.environ.get("PS5_VK_PGO") or os.path.join(ROOT, "ps5", "profiles", "vk.profdata"),
                PS5_VK_LTO="thin")
    for attempt in (1, 2):
        log = os.path.join(ROOT, "work", "logs", "title.log")
        with open(log, "w", newline="\n") as f:
            p = subprocess.Popen([python, "-I", "-u", "ps5/build.py", "--jobs", str(jobs)], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, env=tenv, cwd=ROOT, text=True, encoding="utf-8", errors="replace")
            for line in p.stdout:   # (tee)
                sys.stdout.write(line)
                sys.stdout.flush()
                f.write(line)
            p.wait()
        if p.returncode == 0:
            break
        if attempt == 2:
            die("the title was not built twice; the whole log: %s (if the compiler was killed for want of memory, use "
                "--jobs 2 or --jobs 1)" % log)
        note("the title's build failed (the end of its log is above): trying once more, with what compiled kept")
    title = os.path.join(staging, TITLE_ID)
    if not (os.path.isfile(os.path.join(title, "eboot.bin")) and os.path.isfile(os.path.join(title, "image.bin"))):
        die("no title at %s; the log: work/logs/title.log" % title)

    step("the title folder")
    shutil.copyfile(os.path.join(assets, "hyrule_shaders.bin"), os.path.join(title, "hyrule_shaders.bin"))
    rmtree(os.path.join(title, "hyrule_arms.bin"))
    if os.path.isfile(os.path.join(assets, "hyrule_arms.bin")):
        shutil.copyfile(os.path.join(assets, "hyrule_arms.bin"), os.path.join(title, "hyrule_arms.bin"))
    shipped = os.path.join(title, "hyrule_pipeline_states_shipped.bin")
    if os.path.exists(shipped):
        os.remove(shipped)
    rmtree(os.path.join(title, "prompts"))
    rmtree(os.path.join(title, "mods"))
    if os.path.isdir(os.path.join(assets, "prompts")):
        # (the textures as they are finished; what a PC makes them from, 260 MB, stays here)
        shutil.copytree(os.path.join(assets, "prompts"), os.path.join(title, "prompts"),
                        ignore=shutil.ignore_patterns("Common.bntx", "textures.bin"))
    else:
        note("no button prompts (see work/logs/prompts.log): the game shows the Switch's")
    shutil.copytree(os.path.join(ROOT, "title", "mods"), os.path.join(title, "mods"))
    # (which shaders the console loads ahead: known only once the prepared package is there)
    subprocess.run([sys.executable, "-I", "-B", os.path.join(ROOT, "nx2", "start_list.py"), os.path.join(title, "prepared")], cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
