"""(Longshot #4732) nvnCommandBufferReportValue, game-free, from the code itself (cut out with tests/srccut.py): host/nvn_native.c's entry
point records the game's value and address, and gpu/vk/vk_replay.cpp's case writes the 16-byte report word {value, 0, timestamp} in stream
order: once, by the pass that writes such words (a worker writes nothing), told to the stream's own reads and to the memory's owner, and with
an older count that still waits for the same place dropped.

Controls: each piece broken on its own fails.

python -I -B tests/test_nvn_report_value.py [--cc clang] [--cxx clang++]
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from srccut import block  # noqa: E402

HOST = r"""
#include <stdint.h>
#include <string.h>
#include "rx_nvn.h"
typedef struct { uint64_t x[31]; } Ctx;
typedef int LONG;
static int InterlockedIncrement(volatile LONG *v) { return ++*v; }
static void hos_log(const char *f, ...) { (void)f; }
static uint32_t rec_op;
static _Alignas(8) unsigned char rec_bytes[64];
static void *record(uint64_t cb, uint32_t op, size_t n) { rec_op = cb == 0x1000 ? op : 0; memset(rec_bytes, 0xaa, sizeof rec_bytes); return n <= 64 ? rec_bytes : 0; }
#define NV(name) static void n_##name(Ctx *c)
#define P(i) (c->x[i])
#define U32(i) ((uint32_t)c->x[i])
#define U64(i) (c->x[i])
#define CB(p) (p)
#define REC(cb, op, type) ((type *)record(cb, op, sizeof(type)))
@ENTRY@
int host_record(uint64_t value, uint64_t addr, void *out) {
    Ctx c = {{0}};
    c.x[0] = 0x1000, c.x[1] = value, c.x[2] = addr;
    n_nvnCommandBufferReportValue(&c);
    memcpy(out, rec_bytes, sizeof(nvn_p_report_value));
    return rec_op == NOP_REPORT_VALUE;
}
"""
REPLAY = r"""
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include "rx_nvn.h"
extern "C" int host_record(uint64_t value, uint64_t addr, void* out);
#define CHECK(x) ((x) ? void() : (std::printf("line %d: %s\n", __LINE__, #x), std::exit(1)))
static std::string did;
static uint64_t wrote_at, wrote[2], noted, owned, dropped;
template <class T> T payload(const void* a, size_t avail) { T t{}; std::memcpy(&t, a, avail < sizeof t ? avail : sizeof t); return t; }
static uint64_t report_timestamp_ticks() { return 0x1122334455667788ull; }
static bool dump_on() { return false; }
static int dump_seq() { return 0; }
template <class... A> void logf(const char*, A...) {}
static void guest_cpu_write(uint64_t at, const void* p, size_t n) { CHECK(n == 16); wrote_at = at, std::memcpy(wrote, p, n), did += 'w'; }
static void stream_wrote_note(uint64_t at, size_t n) { CHECK(n == 16); noted = at, did += 'n'; }
static void memory_cpu_owned(uint64_t at, size_t n) { CHECK(n == 16); owned = at, did += 'o'; }
static void occ_slot_next(uint64_t at) { dropped = at, did += 'd'; }
struct Host { uint64_t gpu_guest(uint64_t a) { return a + 0x10000; } } host_, *host = &host_;
static bool occ_pool;
static void replay(uint32_t op, const void* a, size_t avail, bool worker) {
    switch (op) {
        @CASE@
        default: did += '?';
    }
}
int main() {
    unsigned char rec[sizeof(nvn_p_report_value)];
    const uint64_t at = 0x5'4321'0010ull;
    CHECK(host_record(0xffffffff'80000007ull, at, rec));   // (a 32-bit argument: what the register holds above it is not the game's)
    for (const bool pool : {false, true}) {
        occ_pool = pool, did.clear();
        replay(NOP_REPORT_VALUE, rec, sizeof rec, true);
        CHECK(did.empty());
        replay(NOP_REPORT_VALUE, rec, sizeof rec, false);
        CHECK(did == (pool ? "wnod" : "wno"));
        CHECK(wrote_at == at && noted == at && owned == at + 0x10000 && (!pool || dropped == at));
        CHECK(wrote[0] == 0x80000007ull && wrote[1] == 0x1122334455667788ull);   // {value, 0, timestamp}
    }
    std::puts("ok");
}
"""
CONTROLS = {   # name: (which side, old, new)
    "registers_swapped": ("host", "r->addr = U64(2), r->value = U32(1)", "r->addr = U64(1), r->value = U32(2)"),
    "opcode": ("host", "NOP_REPORT_VALUE", "NOP_REPORT_COUNTER"),
    "worker_writes": ("replay", "if (worker) break;", ""),
    "no_timestamp": ("replay", "{r.value, report_timestamp_ticks()}", "{r.value, 0}"),
    "not_noted": ("replay", "stream_wrote_note(r.addr, sizeof rec);", ""),
    "not_owned": ("replay", "memory_cpu_owned(host->gpu_guest(r.addr), sizeof rec);", ""),
    "old_count_kept": ("replay", "if (occ_pool) occ_slot_next(r.addr);", ""),
}


def run(cc, cxx, out, name, entry, case):
    d = out / name
    d.mkdir()
    (d / "host.c").write_text(HOST.replace("@ENTRY@", entry), encoding="utf-8")
    (d / "replay.cpp").write_text(REPLAY.replace("@CASE@", case), encoding="utf-8")
    inc = "-I" + str(ROOT / "gpu" / "render")
    for cmd in ([cc, "-std=gnu11", "-O1", "-w", inc, "-c", str(d / "host.c"), "-o", str(d / "host.o")],
                [cxx, "-std=c++20", "-O1", "-w", inc, str(d / "replay.cpp"), str(d / "host.o"), "-o", str(d / "t")]):
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if r.returncode:
            raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    return subprocess.run([str(d / "t")], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cc", default=shutil.which("clang") or "gcc")
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    args = p.parse_args()
    native = (ROOT / "host" / "nvn_native.c").read_text(encoding="utf-8")
    code = {"host": block(native, "NV(nvnCommandBufferReportValue) {"),
            "replay": block((ROOT / "gpu" / "vk" / "vk_replay.cpp").read_text(encoding="utf-8"), "case NOP_REPORT_VALUE: {")}
    assert '{"nvnCommandBufferReportValue", n_nvnCommandBufferReportValue},' in native, "the game finds the entry point by its name"
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cc, args.cxx, out, "as_is", code["host"], code["replay"])
        assert r.returncode == 0, r.stdout
        for name, (side, old, new) in CONTROLS.items():
            assert code[side].count(old) == 1, "anchor must appear once: %r" % old
            broken = dict(code, **{side: code[side].replace(old, new)})
            assert run(args.cc, args.cxx, out, name, broken["host"], broken["replay"]).returncode, "the control %s passed" % name
    print("test_nvn_report_value: ok (%d controls fail as they should)" % len(CONTROLS))


if __name__ == "__main__":
    main()
