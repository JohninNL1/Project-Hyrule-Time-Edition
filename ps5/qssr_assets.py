"""The base PS5's own upscaler module (QSSR, libScePsmlMfsr2b.prx) in the title folder: made only from the exact shipped file, which stays as it is, and
only when the build is told where that is (PS5_QSSR_PRX=FILE). gpu/vk/vk_qssr_ps5.cpp loads it: docs/building.md, "QSSR". The owner supplies the file;
there is no download and no copy of it in this repository."""
from pathlib import Path
import hashlib
import struct
import subprocess
import tempfile

PRX_BYTES = 969078
PRX_SHA256 = "757ae2046fde3104548289a7908ec3b94a20eecff12a20fe2ea016bae84be75b"
# The shared bridge (third_party/qssr), API v1: the source the console probe ran. A changed bridge is compiled in only with its new hashes here.
BRIDGE_SHA256 = {"qssr_vulkan_bridge.cpp": "e5fde47a75a05194c1969790bf2dae517199e0943f904df977d9703157d71a20",
                 "qssr_vulkan_bridge.h": "a7e810fb4a1f82b22c359bc6d7b73dc982282fe5a72f52a289b45f86202287a0"}
SHIPPED_VERSIONS, TITLE_VERSIONS = (0x13590001, 0x13000062), (0x08050001, 0x02000009)
PRX_NAME = "psml/libScePsmlMfsr2b.prx"   # (in the title folder: /app0/psml/libScePsmlMfsr2b.prx on the console)


def verify_bridge(folder):
    for name, expected in BRIDGE_SHA256.items():
        source = Path(folder) / name
        if not source.is_file():
            raise ValueError(f"PS5_QSSR: no bridge source at {source} (it belongs in third_party/qssr; PS5_QSSR_BRIDGE names another folder)")
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f"PS5_QSSR: {source} is not the bridge this title was checked with (SHA-256 {expected})")


def verify_prx(path):
    source = Path(path)
    if not source.is_file():
        raise ValueError(f"PS5_QSSR_PRX: no QSSR module at {source}")
    with source.open("rb") as f:
        data = f.read(PRX_BYTES + 1)
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != PRX_BYTES or digest != PRX_SHA256:
        raise ValueError(f"PS5_QSSR_PRX: {source} is not the shipped QSSR module ({PRX_BYTES} bytes, SHA-256 {PRX_SHA256})")
    return {"bytes": PRX_BYTES, "sha256": PRX_SHA256}


def for_the_loader(data):
    """The copy a title's loader takes: the shipped file is refused (0x80020008 on firmware 13.590.001) for the two version numbers in the loader's own
    table (PT_DYNLIBDATA). They become those of the libc.prx that titles bring. After PS5_Vulkan tools/qssr-link.sh; no code or data differs"""
    data = bytearray(data)
    at = struct.unpack_from("<Q", data, 0x20)[0]
    size, count = struct.unpack_from("<HH", data, 0x36)
    tables = [struct.unpack_from("<Q", data, at + i * size + 8)[0] for i in range(count)
              if struct.unpack_from("<I", data, at + i * size)[0] == 0x61000002]
    if len(tables) != 1 or struct.unpack_from("<II", data, tables[0] + 0x10) != SHIPPED_VERSIONS:
        raise ValueError("PS5_QSSR_PRX: the module's version numbers are not those expected")
    struct.pack_into("<II", data, tables[0] + 0x10, *TITLE_VERSIONS)
    return bytes(data)


def stage_prx(source, app, tool):
    """The loader's copy in the title folder app, wrapped (FSELF) by PS5_Vulkan's ps5-native-tool. It is unwrapped again and compared before it takes its
    name; source is only read"""
    verify_prx(source)
    module = for_the_loader(Path(source).read_bytes())
    if not Path(tool).is_file():
        raise ValueError(f"PS5_QSSR_PRX: no ps5-native-tool at {tool}")
    placed = Path(app) / PRX_NAME
    with tempfile.TemporaryDirectory() as td:
        raw, wrapped, back = (Path(td) / n for n in ("module.prx", "wrapped.prx", "back.prx"))
        raw.write_bytes(module)
        for args in (("--sign", "--in", raw, "--out", wrapped), ("--extract", "--file", wrapped, "--out", back)):
            r = subprocess.run([str(tool), "self", *map(str, args)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if r.returncode:
                raise ValueError(f"PS5_QSSR_PRX: ps5-native-tool self {args[0]} failed: {r.stdout[-400:]}")
        if back.read_bytes() != module:
            raise ValueError("PS5_QSSR_PRX: the wrapped module does not give the module back")
        data = wrapped.read_bytes()
    placed.parent.mkdir(parents=True, exist_ok=True)
    part = placed.with_name(placed.name + ".tmp")
    try:
        part.write_bytes(data)
        part.replace(placed)
    finally:
        part.unlink(missing_ok=True)
    return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
