"""The shipped base-PS5 QSSR module in the title folder (ps5/qssr_assets.py, called by ps5/build.py): only when PS5_QSSR_PRX names it, only from the
exact shipped file, which is never changed. The title gets the copy the console's loader takes: two version numbers and the loader's wrapping differ,
nothing else. The rules run here on a small stand-in with its own size and hash; the pins themselves are checked against the
shipped file where PS5_QSSR_PRX is set for this test (read only)."""
from pathlib import Path
import ast
import hashlib
import json
import os
import runpy
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = {"qssr_vulkan_bridge.cpp": "e5fde47a75a05194c1969790bf2dae517199e0943f904df977d9703157d71a20",
          "qssr_vulkan_bridge.h": "a7e810fb4a1f82b22c359bc6d7b73dc982282fe5a72f52a289b45f86202287a0"}   # (API v1, as the probe ran it)
JOBS = """import importlib.util, json, os, sys
s = importlib.util.spec_from_file_location('ps5build', 'ps5/build.py'); b = importlib.util.module_from_spec(s); s.loader.exec_module(b)
jobs = b.jobs_for(os.path.join(b.OUT, 'rt64'), os.path.join(b.OUT, 'gen'))
print('JOBS:' + json.dumps([jobs, b.qssr_link_flags()]))
"""
SHIPPED = (969078, "757ae2046fde3104548289a7908ec3b94a20eecff12a20fe2ea016bae84be75b")


def refused(call, *words):
    try:
        call()
    except ValueError as error:
        assert all(w in str(error) for w in words), error
        return
    raise AssertionError("not refused: " + " ".join(words))


def bridge(assets, a_bridge):
    """The shared bridge: compiled in with PS5_QSSR=1 only, from its pinned source; without it every compile and the link are as they were"""
    assert assets["BRIDGE_SHA256"] == BRIDGE
    if a_bridge:
        assets["verify_bridge"](a_bridge)
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        (folder / "lift/sa/gen").mkdir(parents=True)
        source = folder / "bridge"
        source.mkdir()
        for name in BRIDGE:
            (source / name).write_text("/* another bridge */")
        refused(lambda: assets["verify_bridge"](source), "QSSR", "qssr_vulkan_bridge")
        refused(lambda: assets["verify_bridge"](folder / "absent"), "QSSR", "absent")

        def jobs(value, ok=True):
            env = {k: v for k, v in os.environ.items() if not k.startswith("PS5_QSSR")}
            env.update(OOT_WORK=str(folder / "lift"), PS5_BUILD_DIR=str(folder / "out"), PS5_DEPS=os.environ.get("PS5_DEPS") or str(ROOT / "deps"),
                       PS5_FRAMEGEN="none", PS5_QSSR_BRIDGE=a_bridge or str(source), **({} if value is None else {"PS5_QSSR": value}))
            r = subprocess.run([sys.executable, "-I", "-B", "-c", JOBS], cwd=ROOT, env=env, capture_output=True, text=True)
            if not ok:
                assert r.returncode and "QSSR" in r.stderr, r.stderr
                return None
            assert r.returncode == 0, r.stderr
            return json.loads(next(s[5:] for s in r.stdout.splitlines() if s.startswith("JOBS:")))

        plain, link = jobs(None)
        assert not link and not [j for j in plain if "HOOKSHOT_QSSR" in " ".join(j[2]) or "qssr_vulkan_bridge" in j[0]]
        assert jobs("0") == [plain, link] and jobs("") == [plain, link]
        if not a_bridge:
            jobs("1", ok=False)   # (the stand-in is not the pinned source)
            return
        with_it, link = jobs("1")
        old, new = ({j[1]: j for j in x} for x in (plain, with_it))
        added = {Path(new[o][0]).name: new[o] for o in new.keys() - old.keys()}
        assert sorted(added) == ["qssr_stream.cpp", "qssr_vulkan_export.cpp", "vk_qssr_ps5.cpp"] and not old.keys() - new.keys(), sorted(added)
        for name, job in added.items():
            flags = " ".join(job[2])
            assert "-DHOOKSHOT_QSSR" in flags and "-I" + (a_bridge or str(source)) in job[2]
            # (what calls Vulkan by name does so through the renderer's pointers; and what stands in the driver's place is there before the link)
            assert name == "vk_qssr_ps5.cpp" or ("vk_qssr_loader.h" in flags and "-flto=thin" not in job[2]), name
        assert all(h in added["qssr_stream.cpp"][3] for h in BRIDGE.values())   # (another bridge, another object)
        changed = sorted(Path(new[o][0]).name for o in old if new[o] != old[o])
        assert changed == ["vk_main.cpp", "vk_menu.cpp", "vk_temporal.cpp"], changed
        assert link == "--wrap=ac_emit_cp_write_data", link


def mac():
    """build-mac.sh hands the two settings to the container, the module read-only; without them the container is told nothing of it"""
    with tempfile.TemporaryDirectory() as td:
        d = Path(td).resolve()
        tools, sources, module = d / "bin", d / "sources", d / "a folder/shipped.prx"
        for folder in (tools, module.parent, d / "out", *(sources / r / ".git" for r in ("PS5_Mesa", "PS5_Vulkan", "PS5_PayloadSDK"))):
            folder.mkdir(parents=True)
        module.touch()
        (tools / "docker").write_text("""#!/bin/bash
case $1 in
    info) [[ ${2:-} != --format ]] || echo '8 24000000000' ;;
    run) printf '%s\\n' "$@" > "$RECORD" ;;
esac
""")
        (tools / "sysctl").write_text("#!/bin/bash\n[[ $2 != hw.memsize ]] || { echo 64000000000; exit; }\necho 90\n")
        for tool in tools.iterdir():
            tool.chmod(0o755)

        def container(**settings):
            env = {k: v for k, v in os.environ.items() if not k.startswith("PS5_")}
            env.update(PATH=f"{tools}:{env['PATH']}", PS5_SOURCES=str(sources), RECORD=str(d / "record"), **settings)
            r = subprocess.run(["bash", str(ROOT / "build-mac.sh"), "--check", "--out", str(d / "out")], env=env, capture_output=True, text=True)
            return r, (d / "record").read_text().splitlines() if r.returncode == 0 else []

        assert not [a for a in container()[1] if "qssr" in a.lower()]
        given = container(PS5_QSSR_PRX=str(module), PS5_QSSR="1")[1]
        assert f"{module}:/game/qssr.prx:ro" in given and "PS5_QSSR_PRX=/game/qssr.prx" in given, given
        assert "PS5_QSSR=1" in given and not [a for a in given if "PS5_QSSR_BRIDGE" in a], given   # (the repository's own copy)
        r, _ = container(PS5_QSSR_PRX=str(d / "absent.prx"))
        assert r.returncode and "absent.prx" in r.stderr, r.stderr


def main():
    assets = runpy.run_path(str(ROOT / "ps5/qssr_assets.py"))
    verify, stage = assets["verify_prx"], assets["stage_prx"]
    assert (assets["PRX_BYTES"], assets["PRX_SHA256"]) == SHIPPED, "not the shipped module's size and hash"
    assert assets["PRX_NAME"] == "psml/libScePsmlMfsr2b.prx"

    shipped = os.environ.get("PS5_QSSR_PRX")
    if shipped:
        assert verify(shipped) == {"bytes": SHIPPED[0], "sha256": SHIPPED[1]}
    # (a module's shape: the loader's own table, whose two version numbers the console compares)
    data = bytearray(b"\x7fELF" + bytes(range(256)) * 9)
    struct.pack_into("<Q", data, 0x20, 0x40)
    struct.pack_into("<HH", data, 0x36, 56, 2)
    struct.pack_into("<IIQQQQQQ", data, 0x40, 1, 5, 0x300, 0, 0, 0x100, 0x100, 16)
    struct.pack_into("<IIQQQQQQ", data, 0x40 + 56, 0x61000002, 4, 0x500, 0, 0, 0x40, 0x40, 16)
    struct.pack_into("<II", data, 0x510, 0x13590001, 0x13000062)
    loaders = bytearray(data)
    struct.pack_into("<II", loaders, 0x510, 0x08050001, 0x02000009)
    data, loaders = bytes(data), bytes(loaders)
    pins = dict(PRX_BYTES=len(data), PRX_SHA256=hashlib.sha256(data).hexdigest())
    for f in (verify, stage):
        f.__globals__.update(pins)

    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        source, app = folder / "shipped file.prx", folder / "a title" / "PPSA93339"
        source.write_bytes(data)
        source.chmod(0o444)
        before = source.stat()
        tool = folder / "native tool"   # (ps5-native-tool self: the wrapping, and it taken off)
        tool.write_text(f'''#!{sys.executable}
import sys
a = sys.argv[1:]
at = lambda k: a[a.index(k) + 1]
assert a[0] == "self"
if "--sign" in a: open(at("--out"), "wb").write(b"SELF" + open(at("--in"), "rb").read())
else: open(at("--out"), "wb").write(open(at("--file"), "rb").read()[4:] + (b"!" if __import__("os").path.exists({str(folder / "spoil")!r}) else b""))
''')
        tool.chmod(0o755)
        wrapped = b"SELF" + loaders
        assert stage(source, app, tool) == {"bytes": len(wrapped), "sha256": hashlib.sha256(wrapped).hexdigest()}
        placed = app / "psml/libScePsmlMfsr2b.prx"
        assert placed.read_bytes() == wrapped and [p.name for p in placed.parent.iterdir()] == [placed.name]
        after = source.stat()
        assert (before.st_size, before.st_mtime_ns, before.st_ctime_ns, before.st_mode) == \
               (after.st_size, after.st_mtime_ns, after.st_ctime_ns, after.st_mode), "the shipped file was touched"
        assert source.read_bytes() == data
        stage(source, app, tool)   # (a second build into the same folder)

        # a wrapping that does not give the module back, or no tool: not staged, and what was there stays
        (folder / "spoil").touch()
        refused(lambda: stage(source, app, tool), "QSSR")
        (folder / "spoil").unlink()
        refused(lambda: stage(source, folder / "fresh", folder / "no tool"), "QSSR", "no tool")
        assert placed.read_bytes() == wrapped and [p.name for p in placed.parent.iterdir()] == [placed.name]
        # version numbers this was not tested with are not written over
        for f in (verify, stage):
            f.__globals__.update(PRX_BYTES=len(loaders), PRX_SHA256=hashlib.sha256(loaders).hexdigest())
        other = folder / "other.prx"
        other.write_bytes(loaders)
        refused(lambda: stage(other, app, tool), "QSSR", "version")
        for f in (verify, stage):
            f.__globals__.update(pins)

        # another file is never staged, and what was there stays
        for name, wrong in (("one byte", data[:-1] + b"!"), ("shorter", data[:-1]), ("longer", data + b"\0"), ("empty", b"")):
            other = folder / "other.prx"
            other.write_bytes(wrong)
            refused(lambda: verify(other), "QSSR")
            refused(lambda: stage(other, app, tool), "QSSR")
            refused(lambda: stage(other, folder / "fresh", tool), "QSSR")
            assert placed.read_bytes() == wrapped and not (folder / "fresh/psml").exists(), name
        refused(lambda: verify(folder / "absent.prx"), "QSSR", "absent.prx")
        refused(lambda: verify(folder), "QSSR")

    # ps5/build.py: asked for by its setting only, checked before anything compiles, staged after a link that worked
    text = (ROOT / "ps5/build.py").read_text()
    body = next(n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == "main")
    code = ast.get_source_segment(text, body)
    assert code.count('os.environ.get("PS5_QSSR_PRX")') == 1
    assert code.index('qssr_assets["verify_prx"](qssr_prx)') < code.index("jobs_for(")
    assert 'env["PS5_LINK_EXTRA"] = (env.get("PS5_LINK_EXTRA", "") + " " + qssr_link_flags()).strip()' in code[code.index('os.environ.get("PS5_ORDER")'):]   # (that one sets the options anew)
    staged = code.index('qssr_assets["stage_prx"](qssr_prx')
    assert staged > code.index("linked = subprocess.run(") and "if not linked and qssr_prx:" in code[:staged]
    mac()
    bridge(assets, a_bridge=os.environ.get("PS5_QSSR_BRIDGE") or str(ROOT / "third_party/qssr"))
    print("PASS: the QSSR module is staged only when asked for, from the exact shipped file, as the console's loader takes it" + (" (checked with the shipped file)" if shipped else ""))


if __name__ == "__main__":
    main()
