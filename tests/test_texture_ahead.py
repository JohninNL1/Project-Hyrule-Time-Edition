"""Exercise the learned preload policy and its Vulkan/NVN ownership hooks."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]
RUN_ALL_ARGS = ["--cxx", "{cxx}"]


def check_integration():
    texture = (ROOT / "gpu/vk/vk_texture.cpp").read_text()
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text()
    host = (ROOT / "host/nvn_native.c").read_text()
    bridge = (ROOT / "host/rx_backend.c").read_text()
    main = (ROOT / "gpu/vk/vk_main.cpp").read_text()

    created = block(replay, "void texture_created_of(")
    assert "texture_ahead_made(t)" in created, "NVN creation does not announce live storage to the learned preloader"
    released = block(replay, "void texture_released_of(")
    assert released.index("texture_ahead_gone(t)") < released.index("if (!async_on())")
    assert "rx_nvn_texture_created(o)" in block(host, "NV(nvnTextureInitialize)")
    assert "rx_nvn_texture_released(o)" in block(host, "NV(nvnTextureFinalize)")
    assert "vk->nvn_texture_created(t)" in block(bridge, "void rx_nvn_texture_created(")
    assert "vk->nvn_texture_released(t)" in block(bridge, "void rx_nvn_texture_released(")

    run = block(replay, "bool run_submit(")
    assert run.index("std::lock_guard lk(replay_mu)") < run.index("begin_recording(tag)") < run.index("texture_ahead_run(")
    assert run.index("memory_begin_submission()") < run.index("texture_ahead_run(") < run.index("replay_handle(cmd,")
    present = block(replay, "void do_present(const nvn_tex* t, const int crop[4])")
    assert present.index("std::lock_guard lk(replay_mu)") < present.index("texture_frame(completed())") < present.index("texture_ahead_frame(")
    ahead = block(texture, "void texture_ahead_run(")
    assert ahead.index("ahead_pressure()") < ahead.index("ahead_source_identity(") < ahead.index("texture_get(")
    assert ahead.index("ahead_queue.take(") < ahead.index("ahead_source_identity(")
    learning = block(texture, "void ahead_record_learned(")
    assert "charge_learning(" in learning and learning.index("charge_learning(") < learning.index("ahead_current_identity("), (
        "Heavy-frame first uses still perform unlimited optional source copies and hashing"
    )
    assert ahead.index("charge_read(") < ahead.index("ahead_source_identity(")
    frame = block(texture, "void texture_ahead_frame(")
    assert "cache_path(" not in frame and ".save(" not in frame and "poll_load(" in frame, (
        "A blocked learned-cache read or publication can still stall the game present"
    )
    touch = block(texture, "Texture* texture_touch(")
    assert touch.index("ahead_validate(") < touch.index("tex->checked_epoch == epoch")
    assert "ahead_serial" in block(texture, "bool texture_touch_quick(")
    assert "ahead_record_learned(" in touch
    finalize_pool = block(host, "NV(nvnMemoryPoolFinalize)")
    assert finalize_pool.index("ahead_pool_stamp(o, 0)") < finalize_pool.index("mkwvk_texture_ahead_pool_gone(")
    assert "ahead_pool_stamp(o, (uint64_t)InterlockedIncrement64(&pool_serials))" in block(host, "NV(nvnMemoryPoolInitialize)")
    assert "p->t.pool->reserved" in block(host, "int hos_nvn_texture_ahead_snapshot("), (
        "A prepared texture can still validate after its pool was finalized and reused"
    )
    assert "texture_ahead_close()" in block(main, "void mkwvk_close_asked(void)")
    create = block(texture, "Texture* create(const Key&")
    assert "create_image_in_existing_blocks(ci, x.image, x.allocation, in_textures)" in create, (
        "A known texture can grow a device-memory block through the demand allocator"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    check_integration()
    with tempfile.TemporaryDirectory(prefix="texture-ahead-") as tmp:
        exe = Path(tmp) / "texture-ahead"
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-pthread",
                        str(ROOT / "tests/test_texture_ahead.cpp"), "-o", str(exe)], check=True)
        subprocess.run([str(exe), tmp], check=True, timeout=15)
        subprocess.run([str(exe), tmp, "--restart"], check=True)
        vk = (ROOT / "gpu/vk/vk_texture.cpp").read_text()
        ps5 = (ROOT / "host/ps5/win32_ps5.c").read_text()
        nvn = (ROOT / "host/nvn_native.c").read_text()
        vma = (ROOT / "gpu/vk/vk_vma.cpp").read_text()
        fixture = (ROOT / "tests/texture_ahead_storage_test.cpp").read_text()
        pressure = block(vk, "bool ahead_pressure() {")
        pressure = pressure.replace("#ifdef __PROSPERO__", "#if 1")
        fixture = fixture.replace("// BACKED_COPY", block(ps5, "int hos_ps5_copy_backed("))
        fixture = fixture.replace("// LIVE_SNAPSHOT", block(nvn, "int hos_nvn_texture_ahead_snapshot("))
        fixture = fixture.replace("// PRESSURE", pressure)
        fixture = fixture.replace("// CURRENT_IDENTITY", block(vk, "uint64_t ahead_current_identity("))
        fixture = fixture.replace("// COUNTS", block(vk, "struct AheadCounts {") + " ahead_counts;")
        fixture = fixture.replace("// RECORD_LEARNED", block(vk, "void ahead_record_learned("))
        fixture = fixture.replace("// VALIDATE", block(vk, "void ahead_validate("))
        fixture = fixture.replace("// FRAME", block(vk, "void texture_ahead_frame("))
        fixture = fixture.replace("// CLOSE", block(vk, "void texture_ahead_close("))
        fixture = fixture.replace("// EXISTING_BLOCK_ALLOCATION", block(vma, "bool create_image_in_existing_blocks("))
        source = Path(tmp) / "storage.cpp"
        source.write_text(fixture)
        subprocess.run([args.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-pthread", "-iquote", str(ROOT),
                        str(source), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=15)


if __name__ == "__main__":
    main()
