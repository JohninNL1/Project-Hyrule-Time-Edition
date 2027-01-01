"""The console's QSSR module in the title folder (ps5/qssr_assets.py, called by ps5/build.py): only when PS5_QSSR_PRX names it, and from any copy of it. A
dump, a backport, one that is wrapped already and one with a packager's padding all give the title the same file; what is another module is left out, with
the reason. The file named is never changed. This runs on a small stand-in; PS5_QSSR_PRX may name real ones for this test (read only, ':' between them)."""
from pathlib import Path
import ast
import hashlib
import json
import os
import re
import runpy
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = {"qssr_vulkan_bridge.cpp": "b603ba73129ce80adfc6504fed5cdf3ca7de548bc25bcdab2919d798b684d3d5",
          "qssr_vulkan_bridge.h": "6713ec9af383580ca985dcafd511a008352884e4c0583b0eb4ee5442a5673b3a"}   # (API v1, with Hyrule particle masks)
JOBS = """import importlib.util, json, os, sys
s = importlib.util.spec_from_file_location('ps5build', 'ps5/build.py'); b = importlib.util.module_from_spec(s); s.loader.exec_module(b)
jobs = b.jobs_for(os.path.join(b.OUT, 'rt64'), os.path.join(b.OUT, 'gen'))
print('JOBS:' + json.dumps([jobs, b.qssr_link_flags()]))
"""
CALLED = {"qK6Ll0jePDs": 0xd0, "P8Nv6GNg6Ik": 0xe0, "xzuzGRZyEtc": 0xf0, "gSu+8EdfrVI": 0x100, "+f2lu7RLR8w": 0x110, "TYJO30eBgDU": 0x120,
          "SRRwSchoJ8Q": 0x130, "PZazHznDmRk": 0x140}   # (as the pinned bridge calls them)
RECORD = b"\0\0\x22\0\x08libScePsmlMfsr2b:" + struct.pack("<IIII", 0x13000062, 0x07000001, 0x13000062, 0x07000001)


def module(called=CALLED, versions=(0x13590001, 0x13000062), code=b"code"):
    """A module's shape: two parts that are loaded, the loader's table and the symbols in the first, the version record behind them"""
    names, symbols = b"\0", bytes(24)
    for name, address in called.items():
        symbols += struct.pack("<IBBHQQ", len(names), 0x12, 0, 1, address, 16)
        names += name.encode() + b"#A#A\0"
    symbols += struct.pack("<IBBHQQ", len(names), 0x12, 0, 0, 0, 0)   # (one that it asks of others)
    names += b"imported###B#B\0"
    first = bytearray(code.ljust(0x100, b"\xcc"))
    first += struct.pack("<IIQII", 0x20, 0, 0, *versions) + bytes(8)
    tags = len(first)
    first += struct.pack("<8Q", 5, tags + 64 + len(symbols), 6, tags + 64, 0x6100003f, len(symbols), 0, 0) + symbols + names
    parts = [(1, 0x400, 0, first), (1, 0x1000, 0x4000, b"data" * 9), (0x61000002, 0x500, 0x100, first[0x100:0x120]), (2, 0x400 + tags, tags, bytes(64)),
             (0x6fffff01, 0x1100, 0, RECORD)]
    data = bytearray(0x1100 + len(RECORD))
    data[:0x40] = b"\x7fELF" + bytes(0x1c) + struct.pack("<Q", 0x40) + bytes(14) + struct.pack("<HH", 56, len(parts)) + bytes(6)
    for i, (kind, offset, address, content) in enumerate(parts):
        struct.pack_into("<IIQQQQQQ", data, 0x40 + 56 * i, kind, 4, offset, address, 0, len(content), len(content), 16)
        if kind in (1, 0x6fffff01):
            data[offset:offset + len(content)] = content
    return bytes(data)


def wrap(elf, magic=b"\x54\x14\xf5\xee", inside=0, before_record=0, flags=0x2804):
    """The loader's wrapping: a table, the ELF's headers, each loaded part behind its checksums, the record. With zeros where packagers' tools put them"""
    loads = [struct.unpack_from("<IIQQQQQQ", elf, 0x40 + 56 * i) for i in range(2)]
    table, body, at = b"", bytes(inside), 0x20 + 4 * 32 + 0x40 + 5 * 56
    for i, part in enumerate(loads):
        table += struct.pack("<QQQQ", (i + 1) << 20 | 0x10004, at + len(body), 32, 32)
        body += bytes(32)
        table += struct.pack("<QQQQ", i << 20 | flags, at + len(body), part[5], part[5])
        body += elf[part[2]:part[2] + part[5]]
    return magic + bytes(20) + struct.pack("<HHI", 4, 0, 0) + table + elf[:0x40 + 5 * 56] + body + bytes(before_record) + elf[-len(RECORD):]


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
        assert sorted(added) == ["pssr_vulkan_bridge.cpp", "qssr_stream.cpp", "qssr_vulkan_export.cpp", "vk_qssr_ps5.cpp"] and not old.keys() - new.keys(), sorted(added)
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
    look, stage, described = assets["read_prx"], assets["stage_prx"], assets["described"]
    assert assets["PRX_NAME"] == "psml/libScePsmlMfsr2b.prx"
    # (the functions looked for are those the pinned bridge calls, where it calls them)
    bridge_source = (ROOT / "third_party/qssr/qssr_vulkan_bridge.cpp").read_text()
    assert assets["CALLED"] == CALLED and all(re.search(rf"\b0x0*{at:x}\b", bridge_source) for at in CALLED.values())

    real = [p for p in os.environ.get("PS5_QSSR_PRX", "").split(":") if p]
    for path in real:
        found = look(path)
        assert found["module"] and not found["problem"], (path, described(found))

    dump = module()
    titles = module(versions=(0x08050001, 0x02000009))   # (the two numbers of a title's own modules)
    with tempfile.TemporaryDirectory() as td:
        folder = Path(td)
        source, app = folder / "a file.prx", folder / "a title" / "PPSA93339"
        tool = folder / "native tool"   # (ps5-native-tool self --sign)
        tool.write_text(f'''#!{sys.executable}
import os, runpy, sys
a = sys.argv[1:]
at = lambda k: a[a.index(k) + 1]
assert a[:2] == ["self", "--sign"]
data = runpy.run_path({str(Path(__file__).resolve())!r})["wrap"](open(at("--in"), "rb").read())
open(at("--out"), "wb").write(data.replace(b"code", b"c0de") if os.path.exists({str(folder / "spoil")!r}) else data)
''')
        tool.chmod(0o755)
        placed = app / "psml/libScePsmlMfsr2b.prx"
        wanted = wrap(titles)

        # one module, however it comes: the title always gets the same file
        old = b"\x4f\x15\x3d\x1d"
        backport = module(versions=(0x09040001, 0x04000031))
        for name, data in (("a dump", dump), ("a dump with padding", dump + bytes(4096)), ("wrapped", wrap(dump)), ("a title's own", wanted),
                           ("wrapped with padding", wanted + bytes(4096)), ("12 zeros before the record", wrap(dump, before_record=12)),
                           ("12 zeros in the middle", wrap(dump, inside=12)), ("a backport", wrap(backport, old)),
                           ("a backport with all of it", wrap(backport, old, 12, 12) + bytes(100))):
            source.unlink(missing_ok=True)
            source.write_bytes(data)
            source.chmod(0o444)
            before = source.stat()
            assert stage(source, app, tool) == {"bytes": len(wanted), "sha256": hashlib.sha256(wanted).hexdigest()}, name
            assert placed.read_bytes() == wanted and [p.name for p in placed.parent.iterdir()] == [placed.name], name
            assert look(source)["sha256"] in described(look(source)) and "FSR 4" not in described(look(source)), name
            after = source.stat()
            assert source.read_bytes() == data and (before.st_size, before.st_mtime_ns, before.st_mode) == (after.st_size, after.st_mtime_ns, after.st_mode), name
        source.chmod(0o644)

        # other code with the same functions is another version of it
        source.write_bytes(wrap(module(code=b"other code"), old))
        stage(source, folder / "other version", tool)
        assert (folder / "other version/psml/libScePsmlMfsr2b.prx").read_bytes() == wrap(module(versions=(0x08050001, 0x02000009), code=b"other code"))

        # a wrapping that cannot be read here is the console's to judge: it goes in as it is
        source.write_bytes(wrap(dump, flags=0x2806))
        assert "as it is" in described(look(source))
        stage(source, folder / "closed", folder / "no tool")
        assert (folder / "closed/psml/libScePsmlMfsr2b.prx").read_bytes() == source.read_bytes()

        # what is not this module, or has its functions elsewhere, is not used, and the reason is said
        moved = dict(CALLED, qK6Ll0jePDs=0x1d0)
        less = {n: a for n, a in CALLED.items() if a != 0x140}
        for data, why in ((b"", "not a PS5 module"), (b"<html>", "not a PS5 module"), (dump[:0x480], "not whole"), (b"\x7fELF another file", "not whole"),
                          (module(less), "1 of QSSR's 8 functions"), (wrap(module({"other": 0xd0})), "8 of QSSR's 8 functions"),
                          (module(moved), "other places"), (wrap(module(moved), old), "other places")):
            source.write_bytes(data)
            found = look(source)
            assert why in found["problem"] and why in described(found) and "FSR 4" in described(found), (why, found["problem"])
            refused(lambda: stage(source, folder / "fresh", tool), "QSSR", why)
            assert not (folder / "fresh").exists(), why
        refused(lambda: look(folder / "absent.prx"), "QSSR", "absent.prx")
        refused(lambda: look(folder), "QSSR")

        # a wrapping that does not give the module back, or no tool: not staged, and what was there stays
        source.write_bytes(dump)
        (folder / "spoil").touch()
        refused(lambda: stage(source, app, tool), "QSSR")
        (folder / "spoil").unlink()
        refused(lambda: stage(source, folder / "fresh", folder / "no tool"), "QSSR", "no tool")
        assert placed.read_bytes() == wanted and [p.name for p in placed.parent.iterdir()] == [placed.name]

    # ps5/build.py: asked for by its setting only, checked before anything compiles, staged after a link that worked
    text = (ROOT / "ps5/build.py").read_text()
    body = next(n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef) and n.name == "main")
    code = ast.get_source_segment(text, body)
    assert code.count('os.environ.get("PS5_QSSR_PRX")') == 1
    assert code.index('qssr_assets["read_prx"](qssr_prx)') < code.index("jobs_for(")
    assert 'env["PS5_LINK_EXTRA"] = (env.get("PS5_LINK_EXTRA", "") + " " + qssr_link_flags()).strip()' in code[code.index('os.environ.get("PS5_ORDER")'):]   # (that one sets the options anew)
    staged = code.index('qssr_assets["stage_prx"](qssr_prx')
    assert staged > code.index("linked = subprocess.run(") and "if not linked and qssr_prx:" in code[:staged]
    mac()
    bridge(assets, a_bridge=os.environ.get("PS5_QSSR_BRIDGE") or str(ROOT / "third_party/qssr"))
    print("PASS: any copy of the QSSR module gives the title the same file; another module is left out, with the reason" + (f" ({len(real)} real files read)" if real else ""))


if __name__ == "__main__":
    main()
