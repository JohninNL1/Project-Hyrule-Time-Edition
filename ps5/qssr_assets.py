"""The base PS5's own upscaler module (QSSR, libScePsmlMfsr2b.prx) in the title folder, only when the build is told where it is (PS5_QSSR_PRX=FILE).
Any copy of it will do: as dumped, a backport for another firmware, wrapped already or not, with a packager's padding. Its size and checksum are no
condition; what it has to be is a module with QSSR's functions where the bridge calls them. The file named is only read. gpu/vk/vk_qssr_ps5.cpp loads
the title's copy: docs/building.md, "QSSR". The owner supplies the file; there is no download and no copy of it in this repository."""
from pathlib import Path
import hashlib
import struct
import subprocess
import sys
import tempfile

# The shared bridge (third_party/qssr), API v1: the source the console probe ran. A changed bridge is compiled in only with its new hashes here.
BRIDGE_SHA256 = {"qssr_vulkan_bridge.cpp": "e5fde47a75a05194c1969790bf2dae517199e0943f904df977d9703157d71a20",
                 "qssr_vulkan_bridge.h": "a7e810fb4a1f82b22c359bc6d7b73dc982282fe5a72f52a289b45f86202287a0"}
# The functions the bridge calls, by the module's own names for them, and where it calls them (third_party/qssr/qssr_vulkan_bridge.cpp loadPsml)
CALLED = {"qK6Ll0jePDs": 0xd0, "P8Nv6GNg6Ik": 0xe0, "xzuzGRZyEtc": 0xf0, "gSu+8EdfrVI": 0x100, "+f2lu7RLR8w": 0x110, "TYJO30eBgDU": 0x120,
          "SRRwSchoJ8Q": 0x130, "PZazHznDmRk": 0x140}
TESTED_SHA256 = "02cbe4b50fda5a7adf1905e4691992e43961704ee1d922d081c1f3db020e5a02"   # (the module this title was played with, as for_the_loader gives it: for the message alone)
TITLE_VERSIONS = (0x08050001, 0x02000009)   # (those of the libc.prx that titles bring)
PRX_NAME = "psml/libScePsmlMfsr2b.prx"   # (in the title folder: /app0/psml/libScePsmlMfsr2b.prx on the console)
WRAPPED = (b"\x54\x14\xf5\xee", b"\x4f\x15\x3d\x1d")
LOAD, DYNAMIC, VERSIONS, RECORD = 1, 2, 0x61000002, 0x6fffff01


def verify_bridge(folder):
    for name, expected in BRIDGE_SHA256.items():
        source = Path(folder) / name
        if not source.is_file():
            raise ValueError(f"PS5_QSSR: no bridge source at {source} (it belongs in third_party/qssr; PS5_QSSR_BRIDGE names another folder)")
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f"PS5_QSSR: {source} is not the bridge this title was checked with (SHA-256 {expected})")


def headers(elf, at=0):
    """The program headers of the ELF at `at`: (type, flags, offset, address, physical, bytes in the file, bytes in memory, alignment)"""
    first = struct.unpack_from("<Q", elf, at + 0x20)[0]
    size, count = struct.unpack_from("<HH", elf, at + 0x36)
    if size != 56 or not 0 < count < 256:
        raise ValueError("no program headers")
    return [struct.unpack_from("<IIQQQQQQ", elf, at + first + i * size) for i in range(count)], first + size * count


def unwrapped(data):
    """The module in a wrapped file (FSELF), put together by the file's own table, wherever a packager moved its parts to"""
    count = struct.unpack_from("<H", data, 0x18)[0]
    entries = [struct.unpack_from("<QQQQ", data, 0x20 + 32 * i) for i in range(count)]
    at = data.index(b"\x7fELF", 0x20 + 32 * count, 0x20 + 32 * count + 0x100)
    parts, end = headers(data, at)
    elf = bytearray(max(p[2] + p[5] for p in parts))
    elf[:end] = data[at:at + end]
    for flags, offset, stored, size in entries:
        if not flags & 0x800:   # (a table of checksums)
            continue
        part = parts[flags >> 20 & 0xffff]
        if flags & 0xa or stored < part[5] or offset + part[5] > len(data):
            raise ValueError("encrypted, compressed or cut off")
        elf[part[2]:part[2] + part[5]] = data[offset:offset + part[5]]
    # The module's name and version record is behind the last part, in no table. Some tools put zeros in front of it
    rest = data[max(offset + stored for _, offset, stored, _ in entries):]
    for part in parts:
        if part[0] == RECORD and 4 < part[5] <= len(rest):
            at = max(rest.find(struct.pack("<HH", 0, part[5] - 4)), 0)
            if at + part[5] <= len(rest):
                elf[part[2]:part[2] + part[5]] = rest[at:at + part[5]]
    return bytes(elf)


def contents(elf):
    """What the console loads of a module: its program headers, and the bytes of each"""
    parts, _ = headers(elf)
    return [(part, elf[part[2]:part[2] + part[5]]) for part in parts]


def functions(elf):
    """name: address, of what the module gives to others"""
    parts, _ = headers(elf)

    def place(address):
        return next(p[2] + address - p[3] for p in parts if p[0] == LOAD and p[3] <= address < p[3] + p[5])

    dynamic = next(p for p in parts if p[0] == DYNAMIC)
    tags = {}
    for i in range(0, dynamic[5] - 15, 16):
        tag, value = struct.unpack_from("<QQ", elf, dynamic[2] + i)
        tags.setdefault(tag, value)
    symbols, names, found = place(tags[6]), place(tags[5]), {}
    for i in range(tags[0x6100003f] // 24):
        name, _, _, section, address, _ = struct.unpack_from("<IBBHQQ", elf, symbols + 24 * i)
        if section and address:
            found[elf[names + name:elf.index(b"\0", names + name)].split(b"#")[0].decode("latin1")] = address
    return found


def read_prx(path):
    """What the file is: "module" (the plain module in it, None where the wrapping cannot be read), "problem" (why it cannot be used, or None)"""
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"PS5_QSSR_PRX: no QSSR module at {source}")
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    found = {"data": data, "bytes": len(data), "sha256": digest, "wrapped": data[:4] in WRAPPED, "module": None, "problem": None, "tested": False}
    if not found["wrapped"] and data[:4] != b"\x7fELF":
        return dict(found, problem="it is not a PS5 module")
    try:
        elf = unwrapped(data) if found["wrapped"] else data
        elf = elf[:max(p[2] + p[5] for p in headers(elf)[0])]   # (without what was put behind it)
        given = functions(elf)
    except (ValueError, KeyError, IndexError, StopIteration, struct.error):
        # (a wrapping this does not know is the console's own loader's to read; a plain file has to be read here, to wrap it)
        return found if found["wrapped"] else dict(found, problem="it is not whole")
    missing = sum(name not in given for name in CALLED)
    if missing:
        return dict(found, problem=f"{missing} of QSSR's {len(CALLED)} functions are not in it")
    if any(given[name] != at for name, at in CALLED.items()):
        return dict(found, problem="its functions are at other places than this title calls them at")
    return dict(found, module=elf, tested=hashlib.sha256(for_the_loader(elf)).hexdigest() == TESTED_SHA256)


def described(found):
    """One line for the build's log"""
    if found["problem"]:
        return f"not used: {found['problem']}. FSR 4 scales the picture up instead"
    kind = "the module this title was tested with" if found["tested"] else "another version than the tested one, with the same functions" if found["module"] else \
        "wrapped in a way this build cannot look into: it goes to the console as it is"
    return f"{found['bytes']} bytes, SHA-256 {found['sha256']}: {kind}"


def for_the_loader(module):
    """The copy a title's loader takes: a dump is refused as it is (0x80020008 on firmware 13.590.001) for the two version numbers in the loader's own
    table (PT_DYNLIBDATA). They become those of the libc.prx that titles bring, whatever they were. No code or data differs"""
    module = bytearray(module)
    for part in headers(module)[0]:
        if part[0] == VERSIONS and part[5] >= 0x18:
            struct.pack_into("<II", module, part[2] + 0x10, *TITLE_VERSIONS)
    return bytes(module)


def stage_prx(source, app, tool):
    """The loader's copy in the title folder app, wrapped (FSELF) by PS5_Vulkan's ps5-native-tool, whatever wrapping and padding the file had. It is
    unwrapped again and compared before it takes its name. source is only read"""
    found = read_prx(source)
    if found["problem"]:
        raise ValueError(f"PS5_QSSR_PRX: {source}: {found['problem']}")
    placed = Path(app) / PRX_NAME
    if not found["module"]:   # (wrapped in a way that is not to be read here)
        data = found["data"]
    else:
        if not Path(tool).is_file():
            raise ValueError(f"PS5_QSSR_PRX: no ps5-native-tool at {tool}")
        with tempfile.TemporaryDirectory() as td:
            raw, wrapped = Path(td) / "module.prx", Path(td) / "wrapped.prx"
            module = for_the_loader(found["module"])
            raw.write_bytes(module)
            r = subprocess.run([str(tool), "self", "--sign", "--in", str(raw), "--out", str(wrapped)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if r.returncode:
                raise ValueError(f"PS5_QSSR_PRX: ps5-native-tool self --sign failed: {r.stdout[-400:]}")
            data = wrapped.read_bytes()
        if data[:4] not in WRAPPED or contents(unwrapped(data)) != contents(module):
            raise ValueError("PS5_QSSR_PRX: the wrapped module does not give the module back")
    placed.parent.mkdir(parents=True, exist_ok=True)
    part = placed.with_name(placed.name + ".tmp")
    try:
        part.write_bytes(data)
        part.replace(placed)
    finally:
        part.unlink(missing_ok=True)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


if __name__ == "__main__":   # (qssr_assets.py FILE: what it is; qssr_assets.py FILE TITLE_FOLDER PS5_NATIVE_TOOL: put into that title)
    look = read_prx(sys.argv[1])
    print(described(look))
    if len(sys.argv) == 4 and not look["problem"]:
        print("%s: %d bytes, SHA-256 %s" % (PRX_NAME, *stage_prx(*sys.argv[1:]).values()))
    sys.exit(bool(look["problem"]))
