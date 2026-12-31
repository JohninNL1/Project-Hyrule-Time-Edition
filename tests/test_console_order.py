"""RX_VK_OVERLAP2=4, the frame loop in the console's order: gpu/vk/console_order.h, tests/console_order_test.cpp.

  - rules: what a read of GPU results waits for, the pages learned at a frame's end, which fences end a frame, when the game may go on early
  - loop: the game's frame loop on threads, with pools remapped and the exposure's sums read while a wait is owed. The catch-up is vk_replay.cpp's own
    wait_queue_empty (and in the rules the end of event_signal_queued), the submit thread is submit_queue.h itself; the recorder with the slots' begins, the held submissions and the present have the locks
    and the waits of vk_replay.cpp. Run alone, without the submit thread, and both again with more threads spinning than the machine has cores
  - copies: vk_draw.cpp's co_copy and vk_memory.cpp's memory_co_touches_slow with it: what cannot be bound as a copy holds its frame
  - vk_replay.cpp: the places the rules depend on, by their text
  - controls: the header, the catch-up or the loop with one piece broken fails

After Longshot Oberon's console_order.h; its own test is not in the source release, so these cases are written here.

python -I -B tests/test_console_order.py [--cxx clang++]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
SIGNAL_END = ""   # (main: vk_replay.cpp's)
HEADERS = ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"


def once(text, old, new, what):
    if text.count(old) != 1:
        raise SystemExit("FAIL: %s: the anchor must appear once, not %d times: %r" % (what, text.count(old), old))
    return text.replace(old, new)


def catch_up(replay):
    """wait_queue_empty's half for the render thread"""
    m = re.search(r"\nvoid wait_queue_empty\(\) \{\n    if \(!async_on\(\)\) \{\n.*?\n    \}\n(    // \(the render thread: .*?)\n\}\n", replay, re.S)
    if not m:
        raise SystemExit("FAIL: vk_replay.cpp: wait_queue_empty is not where it was")
    return "void wait_queue_empty() {\n%s\n}\n" % m.group(1)


def signal_end(replay):
    """event_signal_queued from the job's hand-over on"""
    m = re.search(r"\nvoid event_signal_queued\(uint64_t gpu, uint32_t value\) \{\n.*?\n(    const bool meets = j\.id != 0;\n.*?)\n\}\n", replay, re.S)
    if not m or m.group(1).count("settle") != 1:
        raise SystemExit("FAIL: vk_replay.cpp: the end of event_signal_queued is not where it was")
    return m.group(1) + "\n"


COPIES = r"""
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <algorithm>
#include "console_order.h"
using VkBuffer = int;
constexpr VkBuffer VK_NULL_HANDLE = 0;
struct BufferRef { VkBuffer buffer = 0; uint64_t offset = 0, size = 0, address = 0; explicit operator bool() const { return buffer != 0; } };
ENUM
console_order::Guard g_co_guard;
uint64_t mem_rec_value = 0, g_co_gen = 1;
bool g_co_note = false, room = true, stream = true, readable = true, learned = true, co_held = false;
int gpu_wrote = 0, noted = 0;
struct { int64_t held[kCoHolds]; } co_st;
namespace turbo { int value(const char*, int with, int) { return with; } }
struct Pages { void note(uint64_t, uint64_t) { noted++; } bool hit(uint64_t, uint64_t) { return learned; } } pages, *co_pages = &pages;
struct Slot { uint8_t* mapped; uint64_t ub_snap_epoch; VkBuffer stream; } slot{nullptr, 1, 7}, *cur = &slot;
uint64_t co_guest(uint64_t gpu) { return gpu; }
int memory_gpu_written(uint64_t, uint64_t) { return gpu_wrote; }
bool memory_co_bytes_on() { return false; }   /* (RX_VK_CO_BYTES: a measurement) */
struct { void left(uint64_t, uint64_t) {} } co_bytes;
bool memory_co_copy_room(uint64_t) { return room; }
uint64_t stream_alloc(uint64_t, uint64_t align) { static uint64_t at = 0; return stream ? at += align * 64 : UINT64_MAX; }
bool memory_read_as_submitted(uint64_t, uint8_t*, uint64_t) { return readable; }
void memory_co_hold(CoHold why);
HOLD
TOUCHES
COPY
int bad = 0;
#define CHECK(x) ((x) ? (void)0 : (void)(bad++, std::printf("FAIL line %d: %s\n", __LINE__, #x)))
/* one bind of a frame, as its callers do it: a copy where the page is learned, else in place. Whether it was a copy, and whether the frame is held */
void bind(uint64_t gpu, uint64_t size, bool copied, int why) {
    co_st = {}, co_held = false;
    ++mem_rec_value;
    const BufferRef r = memory_co_touches_slow(gpu, size) ? co_copy(gpu, size, 16) : BufferRef{};
    CHECK(!!r == copied && co_held == (why >= 0));
    for (int i = 0; i < kCoHolds; i++) CHECK(co_st.held[i] == (i == why));
    CHECK(g_co_guard.frame(mem_rec_value, true) == (why < 0 ? console_order::Guard::Early : console_order::Guard::Held));
}
int main() {
    while (g_co_guard.frame(++mem_rec_value, true) != console_order::Guard::Early) {}
    bind(0x1000, 64, true, -1);
    learned = false, bind(0x2000, 64, false, -1), learned = true;
    bind(0x3000, (2u << 20) + 16, false, kCoLarge);
    room = false, bind(0x4000, 64, false, kCoNoRoom), room = true;              /* (the frame's copies are full) */
    stream = false, bind(0x5000, 64, false, kCoNoRoom), stream = true;          /* (the recording's stream is) */
    readable = false, bind(0x6000, 64, false, kCoNoRoom), readable = true;      /* (its bytes as submitted are not to be had) */
    cur = nullptr, bind(0x7000, 64, false, kCoNoRoom), cur = &slot;
    for (gpu_wrote = 1; gpu_wrote <= 2; gpu_wrote++) bind(0x8000, 64, false, kCoOwn);   /* (the GPU wrote it: in this submission, in one not done) */
    gpu_wrote = 0;
    bind(0x4000, 64, true, -1);   /* (what had no room was not kept as a copy) */
    bind(0x6000, 64, true, -1);
    CHECK(noted == 0);
    g_co_note = true, bind(0x9000, 64, true, -1);
    CHECK(noted == 1);
    if (!bad) std::printf("PASS copies\n");
    return bad != 0;
}
"""


def copies(cxx, out, name, header, internal, memory, draw):
    """The copy of a learned page, and what becomes of a frame whose page cannot be one"""
    def cut(text, head):
        i = text.index("\n" + head) + 1
        return text[i:text.index("\n}\n", i) + 3]
    enum = re.search(r"^enum CoHold \{.*?\};$", internal, re.M).group(0)
    text = COPIES
    for key, part in (("ENUM", enum), ("HOLD", cut(memory, "void memory_co_hold(CoHold why) {")),
                      ("TOUCHES", cut(memory, "bool memory_co_touches_slow(uint64_t gpu, uint64_t size) {")),
                      ("COPY", cut(draw, "BufferRef co_copy(uint64_t gpu, uint64_t size, uint64_t align) {"))):
        text = once(text, "\n%s\n" % key, "\n%s\n" % part, key)
    d = out / name
    d.mkdir()
    (d / "console_order.h").write_text(header, encoding="utf-8")
    (d / "copies.cpp").write_text(text, encoding="utf-8")
    r = subprocess.run([cxx, "-std=c++20", "-O1", "-w", "-I" + str(d), str(d / "copies.cpp"), "-o", str(d / "copies")], stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("FAIL: %s: the build failed:\n%s" % (name, r.stdout))
    return run(d / "copies")


def build(cxx, out, name, header, catch, *defines, end=None):
    d = out / name
    d.mkdir()
    (d / "console_order.h").write_text(header, encoding="utf-8")
    (d / "wait_queue_empty.inc").write_text(catch, encoding="utf-8")
    (d / "signal_end.inc").write_text(end or SIGNAL_END, encoding="utf-8")
    (d / "submit_queue.h").write_text((VK / "submit_queue.h").read_text(encoding="utf-8"), encoding="utf-8")
    exe = d / "console_order_test"
    # (a control leaves things unused: only the real build is held to the warnings)
    warn = ["-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers"] if name == "real" else ["-w"]
    # (the rules' controls only have to be built, not to be fast)
    r = subprocess.run([cxx, "-std=c++20", "-O0" if name.startswith(("rules", "end")) else "-O2", *warn, "-I" + str(d), "-I" + str(HEADERS), *("-D" + x for x in defines),
                        str(ROOT / "tests" / "console_order_test.cpp"), "-o", str(exe), "-pthread"],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("FAIL: %s: the build failed:\n%s" % (name, r.stdout))
    return exe


def run(exe, *args):
    return subprocess.run([str(exe), *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=600)


def text_checks(replay, memory, draw):
    """What the threads' test takes for granted, in the code itself"""
    def order(text, what, *parts):
        at = -1
        for p in parts:
            n = text.find(p, at + 1)
            if n < 0:
                raise SystemExit("FAIL: %s: %r is missing or out of order" % (what, p))
            at = n

    def body(text, head):
        i = text.find(head)
        if i < 0:
            raise SystemExit("FAIL: %r is gone" % head)
        return text[i:text.index("\n}\n", i)]

    order(body(replay, 'extern "C" void mkwvk_table_before_map_change() {'), "a map change pays first, then catches up",
          "co_loop.pay(true)", "wait_queue_empty()")
    order(body(replay, "\nvoid vmap_changing(uint64_t gpu, uint64_t size) {"), "a mapped range that changes pays first too",
          "co_loop.pay(true)", "texture_gpu_written_in(", "wait_queue_empty()")
    if "return mkwvk_table_active() && hos_nvn_main_thread() != 0;" not in replay:
        raise SystemExit("FAIL: a frame may be owed without the page table, whose map changes pay for it")
    # (the textures stop making room at half their band over the reserve: on again no higher, vk_texture.cpp ps5_background_band)
    if "hos_ps5_direct_room(), ps5_tex_reserve(), ps5_evict_band() / 2);" not in replay:
        raise SystemExit("FAIL: the early frames come back at another line than half the textures' band")
    # (the wait for the GPU after the signal holds no lock the render thread or the presenting thread needs)
    order(body(replay, "void event_signal_queued(uint64_t gpu, uint32_t value) {"), "the signal's lock is let go before the wait",
          "std::unique_lock lk(submit_order_mu)", "enqueue(std::move(j))", "lk.unlock()", "co_loop.settle()")
    # (a job is done though its work stopped at a signal, or its present is held: the count at the loop's end has no condition)
    main = body(replay, "void replay_thread_main() {")
    tail = main[main.rindex("std::lock_guard lk(q_mu);"):]
    if not re.search(r"\n        q_done\+\+;\n", tail) or "continue" in tail:
        raise SystemExit("FAIL: a render thread's job is not counted as done whatever became of its work")
    order(body(replay, "        case JOB_EVENT_SIGNAL:"), "a signal's pages are looked at before its capture is taken",
          "memory_co_window(j.pages)", "co_reset_take()", "memory_take_capture(")
    order(body(replay, "void submit_recording("), "a recording is said to be recorded at the end, whichever way out",
          "~Recorded() { note_value_recorded(value); }", "draw_flush_recording(r.slot)")
    # (a search variant that is not prepared ends the process: asked for only after co_twin_ready)
    order(body(draw, "const Program* global_table_program("), "the twin is asked about before it is taken", "co_twin_ready(original)", "program_search_twin(")
    twin = body(draw, "bool co_twin_ready(")
    if "program_search_twin(original" in twin or "prepared_driver_catalog.has(" not in twin:
        raise SystemExit("FAIL: co_twin_ready must only look")
    # (a vertex buffer's binding is kept from frame to frame, kept_vb: one that held its frame is looked at again in the next)
    order(body(memory, "void memory_co_frame_end(uint64_t value) {"), "a binding left in place is looked at again in the next frame",
          "if (std::exchange(co_held, false)) g_co_gen++;", "co_watch_update();")
    if "(g_co_gen * " not in body(memory, "uint64_t gpu_bind_stamp() {"):
        raise SystemExit("FAIL: the kept bindings do not go by the console order's generation")
    if "listed" not in body(memory, "std::unique_ptr<Capture> capture_make() {"):
        raise SystemExit("FAIL: a capture copies pages under RX_VK_CO_LIVE")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    p.add_argument("--headers", type=Path, default=HEADERS)
    a = p.parse_args()
    globals()["HEADERS"] = a.headers
    header = (VK / "console_order.h").read_text(encoding="utf-8")
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    memory, draw, internal = ((VK / f).read_text(encoding="utf-8") for f in ("vk_memory.cpp", "vk_draw.cpp", "vk_internal.h"))
    text_checks(replay, memory, draw)
    catch = catch_up(replay)
    globals()["SIGNAL_END"] = signal_end(replay)
    with tempfile.TemporaryDirectory(prefix="console-order-") as tmp:
        out = Path(tmp)
        exe = build(a.cxx, out, "real", header, catch)
        for args in (["rules"], ["loop", "1200"], ["loop", "600", "submit", "6", "2"], ["loop", "600", "nosubmit", "6"]):
            r = run(exe, *args)
            print(r.stdout.rstrip())
            if r.returncode or "PASS" not in r.stdout:
                raise SystemExit("FAIL: %s (exit %s)" % (args, r.returncode))
        r = copies(a.cxx, out, "copies", header, internal, memory, draw)
        print(r.stdout.rstrip())
        if r.returncode:
            raise SystemExit("FAIL: the copies (exit %s)" % r.returncode)
        no_room = "return memory_co_hold(kCoNoRoom), BufferRef{};"
        own = "if (memory_gpu_written(guest, size)) return memory_co_hold(kCoOwn), false;"
        for i, (what, m, d) in enumerate((
                ("a copy with no room does not hold its frame", memory, once(draw, no_room, "return BufferRef{};", "no room")),
                ("a page the GPU writes itself does not hold its frame", once(memory, own, "if (memory_gpu_written(guest, size)) return false;", "own"), draw),
                ("a page the GPU writes itself is copied", once(memory, own, "", "own"), draw),
                ("a hold that is only counted", once(memory, "if (on) g_co_guard.hold(mem_rec_value);", "(void)on;", "hold"), draw))):
            if not copies(a.cxx, out, "copies%d" % i, header, internal, m, d).returncode:
                raise SystemExit("FAIL: the control '%s' passes" % what)
        # (a busy machine: twice as many spinning processes as cores)
        spin = [subprocess.Popen([sys.executable, "-c", "while True: pass"]) for _ in range(2 * (os.cpu_count() or 4))]
        try:
            loaded = [run(exe, "loop", "300"), run(exe, "loop", "200", "submit", "6"), run(exe, "loop", "200", "nosubmit")]
        finally:
            for s in spin:
                s.kill()
            for s in spin:
                s.wait()
        for r in loaded:
            print("under load: " + r.stdout.rstrip())
            if r.returncode:
                raise SystemExit("FAIL: the loop under load (exit %s)" % r.returncode)

        rules = (
            ("a newer writer is waited for", "if (!owed || owed <= done) return Read::Newer;", "if (!owed || owed <= done) return Read::Owed;"),
            ("an owed frame's newer writer is read", "return writer <= owed ? Read::Writer : Read::Owed;", "return Read::Writer;"),
            ("a late size of the exposure's", "if (rule == Read::Nothing || (!meter && (rule == Read::Newer || late))) return {};",
             "if (rule == Read::Nothing || late || (!meter && rule == Read::Newer)) return {};"),
            ("the pages looked for in the frame being recorded", "return find(prev_, prev_noted_, pages, n);\n    }\n    /// (D2)",
             "return find(cur_, noting_, pages, n);\n    }\n    /// (D2)"),
            ("a range's last page left out", "if (left < 63 - bit) w &= (2ull << left) - 1;", "if (left < 63 - bit) w &= (1ull << left) - 1;"),
            ("a hit across chunks missed", "p += 64 - bit;", "p += 1ull << kChunkShift;"),
            ("nothing let go", "if (frame_ - it->second < kForget) { ++it; continue; }", "{ ++it; continue; }"),
            ("an even count", "kWarm = 240, kEvery = 7;", "kWarm = 240, kEvery = 8;"),
            ("a held frame let on", "if (held_.load(std::memory_order_acquire) > before) return Held;", "(void)before;"),
            ("a hold for the frame after lost", "if (held_.load(std::memory_order_acquire) > before) return Held;",
             "if (before < f && held_.load(std::memory_order_acquire) == f) return Held;"),
            ("the memory's band left out", "else if (free >= reserve + band) short_ = false;", "else short_ = false;"),
            ("nothing looked at after a late wait", "n.late_ns += at - since, env_.paid_late(f);", "n.late_ns += at - since;"),
            ("the late wait open before the signal", "return mine() && signal_at_.load(std::memory_order_acquire); }", "return mine(); }"),
            ("a wait owed past the game's next one", "if (timeout_ns && mine()) pay(true);", ""),
            ("a light frame late", "work_.load(std::memory_order_relaxed) < light_ && ", "work_.load(std::memory_order_relaxed) < 0 && "),
            ("no quiet after a find", "quiet_ = std::max(quiet_, kQuiet);", "quiet_ = 0;"),
            ("misses that are not in a row add up", "        missed_ = 0;\n        n.rec_ns += ", "        n.rec_ns += "),
            ("a slow load ends it for the session", "if (pauses_ == kPauses) return", "if (true) return"),
            ("pauses without an end", "if (pauses_ == kPauses) return", "if (false) return"),
            ("a pause that does not end", "paused_.store(left - 1, ", "paused_.store(left, "),
            ("every other frame of a pause let on", "if (const int left = paused()) return ", "if (const int left = paused(); left && !(left & 1)) return "),
            ("two payers counted as two", "if (!owed_.compare_exchange_strong(f, 0, std::memory_order_acq_rel)) return;", "owed_.store(0, std::memory_order_release);"),
            ("the second payer goes on before the GPU is done", ("if (!f) return;\n", "if (!owed_.compare_exchange_strong(f, 0, std::memory_order_acq_rel)) return;"),
             ("if (!f || !owed_.compare_exchange_strong(f, 0, std::memory_order_acq_rel)) return;\n", "")),
        )
        def rule(i):
            what, old, new = rules[i]
            h = header
            for o, w in zip(*((old, new) if isinstance(old, tuple) else ((old,), (new,)))):
                h = once(h, o, w, what)
            return what, run(build(a.cxx, out, "rules%d" % i, h, catch), "rules").returncode
        settle = "if (!due && co_on()) co_loop.settle();"
        ends = (
            ("paid at a signal while work still waits for another", settle, "if (co_on()) co_loop.settle();"),
            ("paid without the console's order", settle, "if (!due) co_loop.settle();"),
            ("paid only at a signal that met a wait", settle, "if (meets && !due && co_on()) co_loop.settle();"),
            ("the open waits asked about before the signal is made", "    enqueue(std::move(j));\n    const bool due = bh_cpu_wait_open();\n",
             "    const bool due = bh_cpu_wait_open();\n    enqueue(std::move(j));\n"),
            ("paid with the signal's lock held", "    lk.unlock();\n", ""),
        )
        def end(i):
            what, old, new = ends[i]
            return what, run(build(a.cxx, out, "end%d" % i, header, catch, end=once(SIGNAL_END, old, new, what)), "rules").returncode
        with ThreadPoolExecutor(4) as pool:
            for what, code in pool.map(rule, range(len(rules))):
                if not code:
                    raise SystemExit("FAIL: the control '%s' passes" % what)
            for what, code in pool.map(end, range(len(ends))):
                if not code:
                    raise SystemExit("FAIL: the control '%s' passes" % what)
        loops = (
            ("no wait after the signal", header, catch, ["BREAK_SETTLE"]),
            ("the exposure's sums read over a newer writer of the frame in flight", once(header, "meter || rule == Read::Writer}",
                                                                                         "rule == Read::Writer || (meter && rule != Read::Owed)}", "meter"), catch, []),
            ("the exposure waits for the whole of a submission stopped at the signal", header, catch, ["BREAK_WRITER_WHOLE", "HANG_S_SHORT"]),
            ("the queue's lock held through the wait for the recorder", header, catch, ["BREAK_LOCK_FIRST", "HANG_S_SHORT"]),
            ("a held submission waited for and not sent", header, catch, ["BREAK_FLUSH", "HANG_S_SHORT"]),
            ("a slot begun while the GPU is at its last recording", header, catch, ["BREAK_SLOT"]),
            ("a map change that pays nothing", header, catch, ["BREAK_MAP_PAY"]),
            ("jobs done only once their work has gone on: a catch-up before the signal", header, catch, ["BREAK_JOB_DONE", "HANG_S_SHORT"]),
            ("the game let on before its frame is recorded", once(header, "if (!env_.wait_recorded(f, kRecordWait)) {", "if (false) {", "recorded"), catch, []),
        )
        def loop(i):
            what, h, c, defines = loops[i]
            # (a held submission is the submit thread's to send where there is one)
            r = run(build(a.cxx, out, "loop%d" % i, h, c, *defines), "loop", "600", "nosubmit" if "BREAK_FLUSH" in defines else "submit",
                    "6" if "BREAK_SLOT" in defines else "12", "2" if "recorded" in what else "1")
            return what, r
        with ThreadPoolExecutor(3) as pool:
            for what, r in pool.map(loop, range(len(loops))):
                if not r.returncode:
                    raise SystemExit("FAIL: the control '%s' passes:\n%s" % (what, r.stdout))
                print("control: %s: fails (%s)" % (what, r.stdout.strip().splitlines()[0][:90]))
        print("PASS console order: rules, copies, loop, loop under load, %d controls" % (len(rules) + len(ends) + 4 + len(loops)))


if __name__ == "__main__":
    main()
