"""The queue's submits on a thread of their own (gpu/vk/submit_queue.h, RX_VK_SUBMIT_THREAD), tests/submit_queue_test.cpp:

  - with a recorder, a presenter and a user of the queue itself at once: every command buffer goes out once and in the order recorded, a
    drain gives the queue to its caller alone, no submit comes between a copy's submit and its present
  - a present the thread calls itself (RX_VK_ASYNC_PRESENT): right after its copy's submit, in order, and the next one waits for it
  - what is held goes out with nobody sending it; a copy that was left out is said so
  - controls: the header with one piece broken fails
  - vk_replay.cpp: the thread waits for no recorder and never drains itself; the start's submits do not go through it; one owner of the retry

python -I -B tests/test_submit_queue.py [--cxx clang++]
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

VK = ROOT / "gpu" / "vk"
HEADERS = ROOT / "deps/cpm/vulkanheaders/v1.4.345/include"
CONTROLS = {
    "drain_not_busy": ("made_cv.wait(lk, [&] { return jobs.empty() && !busy; });", "made_cv.wait(lk, [&] { return jobs.empty(); });"),
    "no_window": ("if (j.window && res == VK_SUCCESS && !left_out) windowed = true;", ""),
    "behind_a_copy": ("return !copy && (!b.copy || b.joins);", "return !b.copy || b.joins;"),
    "window_kept": ("if (j.window && res == VK_SUCCESS && !left_out) windowed = true;", "if (j.window) windowed = true;"),
    "present_not_waited_for": ("if (j.presents) presenting = true;", ""),
    "present_lost": ("presents = b.presents, ", ""),
    "present_after_drain": ("if (j.presents) present(j, res, left_out);\n            lk.lock();\n            busy = false;",
                            "lk.lock();\n            busy = false;\n            lk.unlock();\n            if (j.presents) present(j, res, left_out);\n            lk.lock();"),
    "batch_lost": ("batch = std::max(batch, b.batch), rec", "rec"),
}


def run(cxx, headers, out, name, text):
    d = out / name
    d.mkdir()
    (d / "submit_queue.h").write_text(text, encoding="utf-8")
    exe = d / "submit_queue_test"
    r = subprocess.run([cxx, "-std=c++20", "-O2", "-pthread", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-I" + str(d),
                        "-I" + str(headers), str(ROOT / "tests" / "submit_queue_test.cpp"), "-o", str(exe)],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        raise SystemExit("%s: the build failed:\n%s" % (name, r.stdout))
    try:
        return subprocess.run([str(exe)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess([str(exe)], 99, "timed out")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cxx", default=shutil.which("clang++") or "g++")
    p.add_argument("--headers", default=str(HEADERS))
    args = p.parse_args()
    text = (VK / "submit_queue.h").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        r = run(args.cxx, args.headers, out, "as_is", text)
        assert r.returncode == 0, r.stdout
        for name, (old, new) in CONTROLS.items():
            assert text.count(old) == 1, "anchor must appear once: %r" % old
            assert run(args.cxx, args.headers, out, name, text.replace(old, new)).returncode, "the control %s passed" % name
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")
    assert "!loading_ui::state.visible()" in block(replay, "bool submits_on() {")
    assert "rec::Direct direct;" in block(replay, "void submits_main() {")
    held = block(replay, "bool submits_send_held() {")
    assert "drain" not in held and "std::try_to_lock" in held and held.index("!submits_on()") < held.index("queue_send_locked")
    make = block(replay, "VkResult submits_make(")
    assert "vkQueueSubmit2" not in make and "ordered_recording_submit(si, j.fence)" in make
    flush = block(replay, "VkResult queue_flush_locked_ex(const VkCommandBufferSubmitInfo* extra_cb, const VkSemaphoreSubmitInfo* extra_wait,\n"
                          "                           const VkSemaphoreSubmitInfo* extra_signal, VkFence fence) {")
    assert flush.index("submit_queue().drain();") < flush.index("pend.cbs.empty()")
    out = block(replay, "static bool present_out(uint32_t index, std::unique_lock<decltype(dev.present_mu)>& qk) {")
    assert out.index("submit_queue().drain();") < out.index("vkQueuePresentKHR(dev.queue, &pi)")
    # the thread's own present: it takes no lock whose holder may drain, and names no swapchain that may go meanwhile
    own = block(replay, "void submits_present(const SubmitJob& j, VkResult made, bool left_out) {")
    assert "present_mu" not in own and "create_swapchain" not in own and "present_finish(res, true);" in own
    assert own.index("left_out") < own.index("vkQueuePresentKHR")
    image = block(replay, "bool present_image(VkImage src, uint32_t sw, uint32_t sh, const int crop[4], VkImageView view, bool valid_guest) {")
    wait = "submit_queue().wait_presented();"
    assert image.index("present_image_mu") < image.index(wait) < image.index("present_abandoned") and image.index(wait) < image.index("dev.swap_resize")
    assert image.index(wait) < image.index("vkAcquireNextImageKHR")
    for head in ("bool present_commit(const PendingPresent& p) {", "void present_thread_drain() {", "void perf30_flip_rate() {"):
        assert wait in block(replay, head), head
    chosen = image[image.index("const bool own ="):]
    for never in ("!framegen_on()", "!present_thread_on()", "!fps_breakdown_on()"):   # (frames shown at their time; the presents of another thread; its clock)
        assert never in chosen[:chosen.index(";")], never
    print("test_submit_queue: ok")


if __name__ == "__main__":
    main()
