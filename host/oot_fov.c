/* The Insert menu's Field of view, as a percentage of the game's current vertical
   angle. nx2/oot_fov.py calls this after the angle load, before the game builds its
   projection (including the cached half-angle tangent used by CPU culling).

   Only camera zero's gameplay view is adjusted. Event cameras keep their authored
   angle. The source camera is never written: zooms still vary with the game, each
   update starts from its own angle, and 100% restores it on the next update. */
#include "hos.h"
#include "../gpu/vk/vk_api.h"
#include <math.h>
#include <string.h>
#include "headset_hooks.h"

int rx_option(int id, int otherwise);

/* The camera's shape (how much wider than high), which the game reads right after the angle. The PS VR2's lens has one of its own: the game's
   is kept, and put back when the headset is taken off or an event begins. (One camera, one thread: the game's own update of it.) */
#define CAMERA_SHAPE 0x140
static struct { uint64_t camera; uint32_t own, set; } headset_kept;

static void headset_put_back(Ctx *c) {
    if (headset_kept.camera && recomp_load32(c, headset_kept.camera + CAMERA_SHAPE) == headset_kept.set)
        recomp_store32(c, headset_kept.camera + CAMERA_SHAPE, headset_kept.own);
    headset_kept.camera = 0;
}

void hos_oot_fov(Ctx *c, uint64_t camera) {
    float worn_angle = 0;
    const float worn = headset_lens(&worn_angle);
    if (camera && headset_kept.camera == camera && !(worn > 0.0f)) headset_put_back(c);
    const int percent = rx_option(HOS_OPT_FOV, 100);
    if (!camera || (!(worn > 0.0f) && (percent == 100 || percent < 50 || percent > 150))) return;

    const uint64_t views = recomp_load64(c, camera + 0x18);
    const uint64_t view = views ? recomp_load64(c, views + 8) : 0;
    if (!view || recomp_load64(c, view) != 0x84c18a88ULL) return;   /* sead::LookAtCamera */

    /* CameraMgr's first camera supplies the gameplay view (hos_main.c's free view
       uses the same ownership check). Portraits, reflections and UI stay alone. */
    const uint64_t singleton = recomp_load64(c, 0x84ca6bc0ULL);
    const uint64_t manager = singleton ? recomp_load64(c, singleton) : 0;
    const uint64_t cameras = manager && recomp_load32(c, manager + 32) ? recomp_load64(c, manager + 40) : 0;
    const uint64_t main_camera = cameras ? recomp_load64(c, cameras) : 0;
    if (!main_camera || recomp_load64(c, main_camera + 120) != view) return;

    const uint64_t event_singleton = recomp_load64(c, 0x84c9e090ULL);
    const uint64_t events = event_singleton ? recomp_load64(c, event_singleton) : 0;
    if (events && recomp_load64(c, events + 104)) {
        headset_put_back(c);
        return;
    }
    if (worn > 0.0f) {
        uint32_t set, angle;
        memcpy(&set, &worn, sizeof set), memcpy(&angle, &worn_angle, sizeof angle);
        const uint32_t now = recomp_load32(c, camera + CAMERA_SHAPE);
        if (headset_kept.camera != camera || now != headset_kept.set) headset_kept.camera = camera, headset_kept.own = now;
        headset_kept.set = set;
        recomp_store32(c, camera + CAMERA_SHAPE, set);
        a64_vset64(c->vreg[0], angle);
        return;
    }

    float angle;
    memcpy(&angle, c->vreg[0], sizeof angle);
    if (!isfinite(angle) || angle <= 0.0f || angle >= 3.141592654f) return;
    /* Keep the vertical lens within 5..140 degrees even during an extreme zoom. */
    angle = fminf(2.443460953f, fmaxf(0.087266463f, angle * ((float)percent / 100.0f)));
    uint32_t bits;
    memcpy(&bits, &angle, sizeof bits);
    a64_vset64(c->vreg[0], bits);
}
