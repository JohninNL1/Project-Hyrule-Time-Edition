"""The controller speaker on the PS5: which of the game's sounds go there (host/ps5/pad_sounds.c, on made-up sound archives), the port (host/ps5/pad_speaker.c,
against a stand-in) and the mixer (host/nn_audio.c's own voices, cut from it). A sound goes to the controller, to the TV or to both, never nowhere: with the row
off, without a controller or with the port refused it is on the TV. No console or game needed."""
from pathlib import Path
import struct
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
thread_check = runpy.run_path(str(ROOT / "tests/thread_check.py"))["flags"]
sys.path.insert(0, str(ROOT / "tests"))   # (python -I leaves the check's own folder off the path)
from srccut import between, block  # noqa: E402

SIDE = r'''
#include <math.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include "../gpu/vk/vk_api.h"
#include "ps5/pad_speaker.h"
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (0)
'''

PORT = SIDE + r'''
#include "ps5/nup_romfs.h"
#include "files.h"
static atomic_int row, volume = 100, has_pad = 1, refuse, fail_out, opens, closes, grains, loud, reads;
static atomic_int blocked, pace = 500;
static _Atomic double loud_at;
static double clock_ms(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (double)t.tv_sec * 1e3 + (double)t.tv_nsec / 1e6; }
static uint8_t memory[1 << 16];   /* (the game's own copy of an archive) */
#define AT 0x100000000ULL
void hos_log(const char *f, ...) { (void)f; }
int rx_option(int id, int otherwise) { return id == HOS_OPT_PAD_SPEAKER ? row : id == HOS_OPT_PAD_SPEAKER_VOLUME ? volume : otherwise; }
bool pad_player_ids(int p, int32_t *u, int32_t *h) { if (p) return false; *u = 5, *h = 9; return true; }   /* (one that is gone keeps its handle) */
uint32_t pad_players(void) { return has_pad ? 1 : 0; }
int sceAudioOutInit(void) { return 0; }
int32_t sceAudioOutOpen(int32_t u, int32_t type, int32_t i, uint32_t grain, uint32_t rate, uint32_t f) {
    if ((u != 5 && u != 0xff) || type != 4 || i || grain != 256 || rate != 48000 || f) abort();
    opens++;
    return refuse ? (int32_t)0x80260005 : 3;
}
int sceAudioOutClose(int32_t p) { if (p != 3) abort(); closes++; return 0; }
int sceAudioOutSetMixLevelPadSpk(int32_t p, uint32_t v) { return p == 3 && v == 32768 ? 0 : -1; }
int sceAudioOutOutput(int32_t p, const void *s) {
    if (p != 3) abort();
    while (blocked) usleep(1000);
    if (fail_out) return -1;
    if (s) { int top = 0; for (int i = 0; i < 256; i++) top = abs(((const int16_t *)s)[i]) > top ? abs(((const int16_t *)s)[i]) : top; if (top > loud) loud = top; if (top > 9000) loud_at = clock_ms(); grains++; }
    usleep((useconds_t)pace);
    return 0;
}
int sceKernelUsleep(uint32_t us) { return usleep(us > 20000 ? 20000 : us); }
const void *pad_sounds_guest(uint64_t a, uint64_t n) { return a >= AT && a + n <= AT + sizeof memory ? memory + (a - AT) : NULL; }
/* the title's game file: the archives of files.h */
int64_t nup_romfs_find(const char *p, int *dir, uint64_t *size) { *size = 0; *dir = !strcmp(p, NUP_ROMFS_ROOT "/Sound/Resource"); return *dir ? 1 : -1; }
int nup_romfs_dir_next(int64_t n, uint32_t *c, const char **name, size_t *len, int *dir, uint64_t *size) {
    if (n != 1 || *c + 1 >= FILES) return 0;
    *name = files[*c + 1].name + strlen("Sound/Resource/"), *len = strlen(*name), *dir = 0, *size = files[*c + 1].size;
    return ++*c, 1;
}
int64_t nup_romfs_open_file(const char *p) { for (int i = 0; i < FILES; i++) if (!strcmp(p + strlen(NUP_ROMFS_ROOT) + 1, files[i].name)) return reads++, i; return -1; }
uint64_t nup_romfs_size(int64_t h) { return files[h].size; }
int64_t nup_romfs_pread(int64_t h, void *b, size_t n, uint64_t at) { memcpy(b, files[h].data + at, n); return (int64_t)n; }
void nup_romfs_close(int64_t h) { (void)h; }
static int until(int want) { for (int i = 0; i < 2000 && pad_speaker_active() != want; i++) usleep(1000); return pad_speaker_active() == want; }
static int closed(int n) { for (int i = 0; i < 2000 && closes != n; i++) usleep(1000); return closes == n; }
static void tone(int ms, float a) { static int t; float m[240]; for (int k = 0; k < ms; k += 5) { for (int i = 0; i < 240; i++) m[i] = a * sinf((float)t++ * 0.2f); pad_speaker_write(m, 240); usleep(1000); } }
int main(void) {
    for (int i = 0; i < 200; i++) CHECK(!pad_speaker_active());
    CHECK(!opens && !reads);   /* (off: no port, no archive read) */
    memcpy(memory + 0x1000, wave_menu, sizeof wave_menu), memcpy(memory + 0x4000, wave_far, sizeof wave_far);
    CHECK(pad_speaker_route(AT + 0x1000 + 0x80) == -1);
    row = 1;
    CHECK(until(1) && opens == 1);
    for (int i = 0; i < 2000 && pad_speaker_route(AT + 0x1000 + 0x80) <= 0; i++) usleep(1000);
    const int menu = pad_speaker_route(AT + 0x1000 + 0x80);
    CHECK(menu > 0 && pad_speaker_mode(menu) == PAD_SPEAKER_ONLY);
    CHECK(pad_speaker_route(AT + 0x1000 + 0x80) == menu);                       /* (from memory, the second time) */
    CHECK(pad_speaker_route(AT + 0x4000 + 0x80) == 0);                          /* a sound of no kind that is wanted */
    CHECK(pad_speaker_route(AT + 0x1000 + 0x84) == -1 && pad_speaker_route(AT + 0x8000) == -1 && pad_speaker_route(0) == -1 && pad_speaker_route(AT - 64) == -1);
    memset(memory + 0x1000, 0, 0x80);
    CHECK(pad_speaker_route(AT + 0x1000 + 0x80) == -1);                         /* (the game put something else there) */
    CHECK(pad_speaker_mode(0) == PAD_SPEAKER_OFF && pad_speaker_mode(99) == PAD_SPEAKER_OFF);
    row = 2;
    CHECK(pad_speaker_mode(menu) == PAD_SPEAKER_BOTH);
    row = 1;
    tone(300, 0.5f);
    CHECK(loud > 12000 && loud < 20000);
    volume = 200, usleep(300000), loud = 0, tone(300, 0.9f);
    CHECK(loud > 24000 && loud <= 32767);
    volume = 0, usleep(300000), tone(100, 0.5f), usleep(200000), loud = 0, tone(200, 0.5f);
    CHECK(loud < 50);
    volume = 100;
    has_pad = 0;
    CHECK(until(0) && closed(1));
    has_pad = 1;
    CHECK(until(1) && opens == 2);
    fail_out = 1, tone(100, 0.5f);
    CHECK(until(0) && closed(2));
    fail_out = 0;
    CHECK(until(1));
    /* a port that hangs: the TV has every sound until it goes on */
    blocked = 1;
    for (int i = 0; i < 400 && pad_speaker_active(); i++) tone(5, 0.5f);
    CHECK(!pad_speaker_active());
    blocked = 0;
    CHECK(until(1));
    /* the mixer stood still and hands over a quarter of a second at once: what comes after is not late for ever */
    static float quiet[12000], loud_one[240];
    for (int i = 0; i < 240; i++) loud_one[i] = i / 12 % 2 ? 0.8f : -0.8f;
    pace = 5333, usleep(100000);
    pad_speaker_write(quiet, 12000);
    for (int i = 0; i < 60; i++) pad_speaker_write(quiet, 240), usleep(5000);
    loud_at = 0;
    const double told = clock_ms();
    pad_speaker_write(loud_one, 240);
    for (int i = 0; i < 100 && loud_at == 0; i++) pad_speaker_write(quiet, 240), usleep(5000);
    CHECK(loud_at > 0 && loud_at - told < 160);
    pace = 500;
    row = 0;
    CHECK(until(0) && pad_speaker_mode(menu) == PAD_SPEAKER_OFF);
    refuse = 1, row = 1;
    for (int i = 0; i < 300; i++) { CHECK(!pad_speaker_active()); usleep(1000); }
    return 0;
}
'''

MIXER = SIDE + r'''
static int speaker_active, speaker_mode[4];
int pad_speaker_active(void) { return speaker_active; }
int pad_speaker_mode(int route) { return route > 0 && route < 4 ? speaker_mode[route] : PAD_SPEAKER_OFF; }
@TYPES@
static Mix mixes[MAX_MIXES];
static Voice voices[1];
static Splitter splitters[1];
/* (a voice's sound: its left at its buffer's value, its right at half of it; the buffer changes half way) */
static int32_t step_at;
static int next_source_frame(Voice *v) { const int first = v->pos++ < step_at; v->source = v->wbc[first ? 0 : 1].source; v->cur[0] = 0.5f; v->cur[1] = 0.25f; return 1; }
@CODE@
static float tv[2], pad;
static void play(int first, int second, int splitter) {
    memset(voices, 0, sizeof voices[0]), memset(mixes, 0, 2 * sizeof mixes[0]), memset(splitters, 0, sizeof splitters[0]);
    Voice *v = &voices[0];
    v->used = 1, v->channels = 2, v->rate = RATE, v->pitch = 1, v->volume = 1, v->state = PLAY_STARTED, v->snap = 1;
    v->cur[0] = 0.5f, v->cur[1] = 0.25f, v->prev[0] = 0.5f, v->prev[1] = 0.25f;
    v->wbc[0].source = first, v->wbc[1].source = second, v->source = first, step_at = FRAME / 2;
    mixes[1].used = 1, mixes[1].buffers = 2, mixes[1].volume = 1;
    v->dest_kind = splitter ? DEST_SPLITTER : DEST_MIX, v->dest = splitter ? 0 : 1;
    v->vol[0][0] = v->vol[1][1] = 0.8f;
    splitters[0].used = 1, splitters[0].dests = 1, splitters[0].channels = 2, splitters[0].dest_mix[0] = 1;
    splitters[0].vol[0][0][0] = splitters[0].vol[0][1][1] = 0.8f;
    speaker_begin();
    render_voice(v);
}
#define NEAR(a, b) (fabsf((a) - (b)) < 0.001f)
#define FIRST 60
#define LAST 200
#define TV(i, l, r) (NEAR(mixes[1].buf[0][i], l) && NEAR(mixes[1].buf[1][i], r))
int main(void) {
    speaker_mode[1] = PAD_SPEAKER_ONLY, speaker_mode[2] = PAD_SPEAKER_BOTH;
    for (int splitter = 0; splitter < 2; splitter++) {
        speaker_active = 0;
        play(1, 1, splitter);
        CHECK(TV(FIRST, 0.4f, 0.2f) && TV(LAST, 0.4f, 0.2f) && !speaker_on);   /* off: all of it on the TV */
        speaker_active = 1;
        play(1, 1, splitter);
        CHECK(TV(FIRST, 0, 0) && TV(LAST, 0, 0) && NEAR(speaker_frame[FIRST], 0.3f) && NEAR(speaker_frame[LAST], 0.3f));   /* the controller alone: both sides' mean */
        play(2, 2, splitter);
        CHECK(TV(FIRST, 0.4f, 0.2f) && NEAR(speaker_frame[FIRST], 0.3f));
        play(0, 0, splitter);
        CHECK(TV(FIRST, 0.4f, 0.2f) && speaker_frame[FIRST] == 0);
        play(3, 3, splitter);   /* (a kind whose place is the TV) */
        CHECK(TV(FIRST, 0.4f, 0.2f) && speaker_frame[FIRST] == 0);
        play(1, 0, splitter);   /* another sound within the frame */
        CHECK(TV(FIRST, 0, 0) && NEAR(speaker_frame[FIRST], 0.3f) && TV(LAST, 0.4f, 0.2f) && speaker_frame[LAST] == 0);
    }
    return 0;
}
'''


def raw_zstd(data):
    """A zstd frame of raw blocks: its magic, the content's size in 8 bytes, the blocks (no compressor needed)"""
    out = struct.pack("<IBQ", 0xFD2FB528, 0xE0, len(data))
    parts = [data[i:i + 0x10000] for i in range(0, len(data), 0x10000)] or [b""]
    for i, p in enumerate(parts):
        out += struct.pack("<I", len(p) << 3 | (i == len(parts) - 1))[:3] + p
    return out


def wave(crc):
    """A sound of one channel: its header, the channel's table with its samples at 0x80, the samples"""
    table = bytearray(0x4C)
    struct.pack_into("<I", table, 0x34, 0x80)
    head = b"BWAV" + struct.pack("<HHIHH", 0xFEFF, 1, crc, 0, 1) + bytes(table)
    return head.ljust(0x80, b"\0") + bytes(64)


def bars(assets):
    """An archive of (name, checksum)"""
    count = len(assets)
    at, body, pairs = 0x10 + 12 * count, b"", b""
    for name, crc in assets:
        meta = name.encode() + b"\0"
        amta = b"AMTA" + struct.pack("<HHI", 0xFEFF, 5, 12 + len(meta)) + meta
        amta += bytes(-(at + len(body) + len(amta)) % 64)
        pairs += struct.pack("<II", at + len(body), at + len(body) + len(amta))
        body += amta + wave(crc)
    return b"BARS" + struct.pack("<IHHI", 0, 0xFEFF, 0x102, count) + bytes(4 * count) + pairs + body


def carray(name, data):
    return "static const unsigned char %s[] = {%s};\n" % (name, ",".join(map(str, data)))


def main():
    sarc_names = b"zs.zsdic\0".ljust(12, b"\0")
    sarc = b"SARC" + struct.pack("<HHIII", 0x14, 0xFEFF, 0, 0x60, 0x100) + b"SFAT" + struct.pack("<HHI", 0xC, 1, 0x65) + \
        struct.pack("<IIII", 0, 0x01000000, 0, 64) + b"SFNT" + struct.pack("<HH", 8, 0) + sarc_names
    sarc = sarc.ljust(0x60, b"\0") + bytes(range(64))
    files = [("Pack/ZsDic.pack.zs", raw_zstd(sarc)),
             ("Sound/Resource/UI_Static.bars.zs", raw_zstd(bars([("SE_Sys_Cursor", 0x1111), ("SE_Sys_Decide", 0x2222)]))),
             ("Sound/Resource/Obj_Rupee_Green.bars.zs", raw_zstd(b"BARS" + bytes(8))),          # (a broken one: left alone)
             ("Sound/Resource/Enemy_Something.bars.zs", raw_zstd(bars([("SE_Roar", 0x3333)]))),   # (of no kind: not read)
             ("Sound/Resource/Item_Bow.txt", b"x")]
    table = "".join(carray("f%d" % i, d) for i, (_, d) in enumerate(files)) + carray("wave_menu", wave(0x2222)) + carray("wave_far", wave(0x3333)) + \
        "static const struct { const char *name; const unsigned char *data; size_t size; } files[] = {%s};\nenum { FILES = %d };\n" % (
            ", ".join('{"%s", f%d, sizeof f%d}' % (n, i, i) for i, (n, _) in enumerate(files)), len(files))
    mixer = (ROOT / "host/nn_audio.c").read_text()
    types = between(mixer, "#define FRAME 240", "static CRITICAL_SECTION lock;")
    code = "\n".join(block(mixer, m) for m in ("static void biquad_frame(", )) + "\n" + \
        between(mixer, "/* ---- the controller speaker:", "static void render_voice(") + block(mixer, "static void render_voice(")
    zstd = sorted((ROOT / "third_party/zstd/lib").rglob("*.[cS]"))
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        (td / "files.h").write_text(table)
        (td / "port.c").write_text(PORT)
        (td / "mixer.c").write_text(MIXER.replace("@TYPES@", types).replace("@CODE@", code))
        flags = ["cc", "-std=gnu11", "-O1", "-g", "-DHOS_PAD_SPEAKER_TEST", "-DPAD_SPEAKER_RETRY_NS=200000000LL", "-I", str(ROOT / "host"), "-I", str(td), "-I", str(ROOT / "third_party/zstd/lib")]
        warn = ["-Wall", "-Wextra", "-Werror", "-Wno-unused-value", "-Wno-unused-function", "-Wno-unused-variable"]
        subprocess.run(flags + warn + ["-fsanitize=address,undefined", str(td / "mixer.c"), "-o", str(td / "mixer"), "-lm"], check=True)
        subprocess.run([str(td / "mixer")], check=True, timeout=60)
        subprocess.run(flags + ["-w", "-DZSTD_DISABLE_ASM", "-c"] + [str(z) for z in zstd if z.suffix == ".c"], check=True, cwd=td)
        subprocess.run(flags + warn + [*thread_check(td), str(td / "port.c"), str(ROOT / "host/ps5/pad_speaker.c"), str(ROOT / "host/ps5/pad_sounds.c")] +
                       [str(o) for o in td.glob("*.o")] + ["-o", str(td / "port"), "-lm", "-lpthread"], check=True)
        subprocess.run([str(td / "port")], check=True, timeout=60, env={})
    append = block(mixer, "HLE(_ZN2nn5audio16AppendWaveBufferEPNS0_9VoiceTypeEPKNS0_10WaveBufferE)")
    assert "pad_speaker_route(" in append, "each wave buffer is asked what it is"
    print("PASS: the controller speaker: the kinds of sounds, the port and its failures, and the mixer's share for the controller and the TV")


if __name__ == "__main__":
    main()
