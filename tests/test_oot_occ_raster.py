"""The software occlusion rasterizer on host code (Longshot #2903): host/occ_raster.h's kernel against a pixel by pixel model of the
game's code, bit for bit, and host/oot_occ_raster.c's hook with stand-ins for the guest's memory. The hook's place in the lift is
tests/test_oot_gameplay_fixes.py's.

The kernel is compiled without AVX2 and, where this CPU has it, with AVX2 and FMA (the console's build): upstream's 24 cases and
400 more, half of them with NaNs, infinities and corners behind the eye, and 40 with a NaN for the camera's far plane or for the
depth a flag starts at; on x86 400 again with the flush to zero on, half of them of tiny values. The hook runs with
HOS_NATIVE_OCC_RASTER unset, 0 and check: what it writes and reports as written, what it leaves to the lifted code, and that check
mode writes nothing and tells a changed byte. Three cases have the form before them as a control, which has to fail: a NaN and the
flag's threshold, a subnormal far plane, a subnormal nearest depth.

python -I -B tests/test_oot_occ_raster.py
"""
import os
import platform
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# (the compiler's CPU detection also checks that the system enables the AVX registers)
PROBE = r"""
int main(void) {
#if defined(__x86_64__)
    __builtin_cpu_init();
    return __builtin_cpu_supports("avx2") && __builtin_cpu_supports("fma") ? 0 : 1;
#else
    return 1;
#endif
}
"""

# (upstream's tests/test_oot_occ_raster.py: the game's instructions one by one, a pixel at a time)
MODEL = r"""
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <float.h>
#pragma clang fp contract(off)
#include "occ_raster.h"

/* Exact pixel-by-pixel reference model matching the AArch64 disassembly instruction for instruction */
static void occ_raster_ref(const OccRasterArgs *a, OccRasterOut *out) {
    uint32_t pixel_count = 0;
    const uint8_t td = a->tile_dim;
    const uint32_t full_mask = a->full_tile_mask;

    for (int32_t iy = 0; iy < a->grid_h; iy++) {
        for (int32_t ix = 0; ix < a->grid_w; ix++) {
            const uint64_t idx = (uint64_t)(uint32_t)iy * (uint64_t)(uint32_t)a->grid_w + (uint64_t)(uint32_t)ix;
            const float h = a->heights[idx];
            const uint8_t raw_flag = a->cell_flags[idx];
            const float *xb = (const float *)(a->x_bounds + ((uint32_t)ix < a->x_cnt ? (size_t)(uint32_t)ix * 48u : 0u));
            const float *zb = (const float *)(a->z_bounds + ((uint32_t)iy < a->z_cnt ? (size_t)(uint32_t)iy * 48u : 0u));
            const float h2 = a->height_step + h;

            float min_x = FLT_MAX, max_x = -FLT_MAX;
            float min_y = FLT_MAX, max_y = -FLT_MAX;
            float min_z = FLT_MAX, max_z = -FLT_MAX;

            for (int k = 0; k < 2; k++) {
                const float th = (k == 0) ? h : h2;
                const float ty = fmaf(a->y_range, th, a->y_min);
                const float xs[2] = {fmaf(xb[2] - xb[0], th, xb[0]), fmaf(xb[3] - xb[1], th, xb[1])};
                const float zs[2] = {fmaf(zb[2] - zb[0], th, zb[0]), fmaf(zb[3] - zb[1], th, zb[1])};
                const float wy = fmaf(-a->vw[2], ty, a->vw[3]);
                const float xy = fmaf(-a->vx[2], ty, a->vx[3]);
                const float yy = fmaf(-a->vy[2], ty, a->vy[3]);
                const float zy = fmaf(-a->vz[2], ty, a->vz[3]);

                for (int cx = 0; cx < 2; cx++) {
                    const float wxy = fmaf(a->vw[0], xs[cx], wy);
                    const float xxy = fmaf(a->vx[0], xs[cx], xy);
                    const float yxy = fmaf(a->vy[0], xs[cx], yy);
                    const float zxy = fmaf(a->vz[0], xs[cx], zy);
                    for (int cz = 0; cz < 2; cz++) {
                        const float inv_w = 1.0f / fmaf(a->vw[1], zs[cz], wxy);
                        const float nx = fmaf(a->vx[1], zs[cz], xxy) * inv_w;
                        const float ny = fmaf(a->vy[1], zs[cz], yxy) * inv_w;
                        const float nz = fmaf(-a->vz[1], zs[cz], occ_neg(zxy));
                        if (!(h >= 1.0f) || !(k == 0 && cx == 0 && cz == 0)) {
                            if (min_x > nx) min_x = nx;
                            if (max_x < nx) max_x = nx;
                            if (min_y > ny) min_y = ny;
                            if (max_y < ny) max_y = ny;
                            if (!(h >= 1.0f)) {
                                if (min_z > nz) min_z = nz;
                                if (max_z < nz) max_z = nz;
                            }
                        } else {
                            min_x = occ_arm_fminnm(nx, FLT_MAX);
                            max_x = occ_arm_fmaxnm(nx, -FLT_MAX);
                            min_y = occ_arm_fminnm(ny, FLT_MAX);
                            max_y = occ_arm_fmaxnm(ny, -FLT_MAX);
                        }
                    }
                }
            }
            if (h >= 1.0f) {
                min_z = occ_arm_fminnm(a->far_depth, FLT_MAX);
                max_z = occ_arm_fmaxnm(a->far_depth, -FLT_MAX);
            }

            if (min_z < a->cull_min_z) continue;

            const uint32_t flag_hi = (min_z <= a->flag_depth_thresh) ? a->flag_hi_bit : 0u;   /* (csel ..., hi: 0 for a NaN too) */
            const uint8_t cell_flag = (uint8_t)(flag_hi | (raw_flag & a->flag_mask));
            const float cell_depth = (a->clamp_depth_min > max_z) ? a->clamp_depth_min : max_z;

            const int32_t x0 = occ_clamp_screen_coord(fmaf((min_x + 1.0f) * 0.5f, a->sw, a->bias), a->sw_m1);
            const int32_t x1 = occ_clamp_screen_coord(fmaf((max_x + 1.0f) * 0.5f, a->sw, occ_neg(a->bias)), a->sw_m1);
            const int32_t y0 = a->screen_h - 1 - occ_clamp_screen_coord(fmaf((max_y + 1.0f) * 0.5f, a->sh, occ_neg(a->bias)), a->sh_m1);
            const int32_t y1 = a->screen_h - 1 - occ_clamp_screen_coord(fmaf((min_y + 1.0f) * 0.5f, a->sh, a->bias), a->sh_m1);

            if (x0 > x1 || y0 > y1) continue;

            int32_t tx_in_lo = 0, tx_in_hi = 0, ty_in_lo = 0, ty_in_hi = 0;
            int has_int = 0;
            if (a->use_interior_fastpath) {
                tx_in_lo = (x0 + td - 1) / td;
                tx_in_hi = (x1 + 1) / td;
                ty_in_lo = (y0 + td - 1) / td;
                ty_in_hi = (y1 + 1) / td;
                has_int = (ty_in_lo < ty_in_hi) && (tx_in_lo < tx_in_hi);
                if (has_int) {
                    for (int32_t ty = ty_in_lo; ty < ty_in_hi; ty++) {
                        for (int32_t tx = tx_in_lo; tx < tx_in_hi; tx++) {
                            OccTile *t = &a->tiles[(size_t)ty * (size_t)a->tile_w + (size_t)tx];
                            t->mask |= (uint16_t)full_mask;
                            t->status |= cell_flag;
                            if (t->depth < cell_depth) t->depth = cell_depth;
                            pixel_count++;
                        }
                    }
                }
            }

            for (int32_t py = y0; py <= y1; py++) {
                const int32_t ty = py / td;
                const int32_t ly = py - ty * td;
                if (has_int && ty >= ty_in_lo && ty < ty_in_hi) {
                    for (int32_t px = x0; px <= x1; px++) {
                        const int32_t tx = px / td;
                        if (tx >= tx_in_lo && tx < tx_in_hi) continue;
                        const int32_t lx = px - tx * td;
                        OccTile *t = &a->tiles[(size_t)ty * (size_t)a->tile_w + (size_t)tx];
                        t->mask |= (uint16_t)(1u << (ly * td + lx));
                        t->status |= cell_flag;
                        if (t->depth < cell_depth) t->depth = cell_depth;
                        pixel_count++;
                    }
                } else {
                    for (int32_t px = x0; px <= x1; px++) {
                        const int32_t tx = px / td;
                        const int32_t lx = px - tx * td;
                        OccTile *t = &a->tiles[(size_t)ty * (size_t)a->tile_w + (size_t)tx];
                        t->mask |= (uint16_t)(1u << (ly * td + lx));
                        t->status |= cell_flag;
                        if (t->depth < cell_depth) t->depth = cell_depth;
                        pixel_count++;
                    }
                }
            }
        }
    }

    const uint32_t not_full_mask = (~0u) << ((uint32_t)td * (uint32_t)td);
    const float far_thresh = a->far_depth * 0.9990000128746033f;
    uint32_t far_cnt = 0, unfilled_cnt = 0, unflagged_cnt = 0;
    float g_min = -1.0f, g_max = -1.0f;
    uint8_t g_flags = 0;

    for (int32_t ty = 0; ty < a->tile_h; ty++) {
        for (int32_t tx = 0; tx < a->tile_w; tx++) {
            OccTile *t = &a->tiles[(size_t)ty * (size_t)a->tile_w + (size_t)tx];
            float d;
            if (((uint32_t)t->mask ^ not_full_mask) != 0xffffffffu) {
                t->pad |= 2u;
                d = a->far_depth;
                t->depth = d;
                unfilled_cnt++;
            } else {
                d = t->depth;
                if (far_thresh <= d) {
                    t->pad |= 1u;
                    far_cnt++;
                }
                if ((t->status & 3u) == 0u) unflagged_cnt++;
            }
            const uint8_t tf = t->status;
            const int g_valid = (g_min >= 0.0f) && (g_max >= 0.0f);
            if (!g_valid || !(g_min < d)) g_min = d;
            if (!g_valid || !(g_max > d)) g_max = d;
            g_flags |= tf;

            if (a->n_mips != 0) {
                uint32_t mi = (uint32_t)(ty >> 1) * (uint32_t)a->mip_descs[0].w + (uint32_t)(tx >> 1);
                if (mi >= a->mip_cap) mi = 0;
                OccMip *m = &a->mips[mi];
                const int m_valid = (m->min_d >= 0.0f) && (m->max_d >= 0.0f);
                if (!m_valid || !(m->min_d < d)) m->min_d = d;
                if (!m_valid || !(m->max_d > d)) m->max_d = d;
                m->flags |= tf;
            }
        }
    }
    const float inv_total = 1.0f / (float)(a->tile_w * a->tile_h);
    out->stats[0] = (float)far_cnt * inv_total;
    out->stats[1] = (float)unfilled_cnt * inv_total;
    out->stats[2] = inv_total * 0.0f;
    out->stats[3] = (float)unflagged_cnt * inv_total;
    out->global_min = g_min;
    out->global_max = g_max;
    out->global_flags = g_flags;

    if (a->n_mips >= 2) {
        for (uint8_t k = 0; k < a->n_mips - 1; k++) {
            const OccMipDesc sd = a->mip_descs[k < a->mip_desc_cnt ? k : 0];
            const OccMipDesc dd = a->mip_descs[(uint32_t)(k + 1) < a->mip_desc_cnt ? (k + 1) : 0];
            if (!sd.h || !sd.w) continue;
            for (uint16_t sy = 0; sy < sd.h; sy++) {
                for (uint16_t sx = 0; sx < sd.w; sx++) {
                    uint32_t doff = (uint32_t)dd.offset + (uint32_t)(sy >> 1) * (uint32_t)dd.w + (uint32_t)(sx >> 1);
                    if (doff >= a->mip_cap) doff = 0;
                    uint32_t soff = (uint32_t)sd.offset + (uint32_t)sy * (uint32_t)sd.w + (uint32_t)sx;
                    if (soff >= a->mip_cap) soff = 0;
                    OccMip *dm = &a->mips[doff];
                    if (((sy | sx) & 1u) == 0u) {
                        dm->min_d = -1.0f;
                        dm->max_d = -1.0f;
                        dm->flags = 0;
                    }
                    const OccMip *sm = &a->mips[soff];
                    if (!(sm->min_d >= 0.0f && sm->max_d >= 0.0f)) continue;
                    const int dv = (dm->min_d >= 0.0f) && (dm->max_d >= 0.0f);
                    if (!dv || !(dm->min_d < sm->min_d)) dm->min_d = sm->min_d;
                    if (!dv || !(dm->max_d > sm->max_d)) dm->max_d = sm->max_d;
                    dm->flags |= sm->flags;
                }
            }
        }
    }
    const uint8_t cmax = a->max_mip_cfg, nm = a->n_mips;
    out->max_mip_out = (uint8_t)(((cmax < nm) ? cmax : nm) - 1u);
    out->pixel_count = pixel_count;
}
"""

CASES = r"""
static uint32_t rng_state;
static float frand(float lo, float hi) {
    rng_state = rng_state * 1664525u + 1013904223u;
    const float t = (float)(rng_state >> 8) * (1.0f / 16777216.0f);
    return lo + (hi - lo) * t;
}

static int run_case(uint32_t seed, int32_t gw, int32_t gh, int32_t tw, int32_t th, uint8_t td, uint8_t fastpath, int wild) {
    rng_state = seed;
    OccRasterArgs args;
    memset(&args, 0, sizeof args);
    args.grid_w = gw; args.grid_h = gh;
    args.tile_w = tw; args.tile_h = th;
    args.tile_dim = td;
    args.screen_w = tw * td;
    args.screen_h = th * td;
    args.use_interior_fastpath = fastpath;
    args.full_tile_mask = (uint32_t)((1u << (td * td)) - 1u);
    args.flag_mask = 3u;
    args.flag_hi_bit = (seed & 1u) ? 2u : 0u;
    args.x_cnt = (uint32_t)gw;
    args.z_cnt = (uint32_t)gh;

    /* Build mip chain down to 1x1 */
    OccMipDesc mds[8];
    uint32_t nm = 0, off = 0;
    uint32_t mw = (uint32_t)((tw + 1) / 2), mh = (uint32_t)((th + 1) / 2);
    while (nm < 8 && mw > 0 && mh > 0) {
        mds[nm].w = (uint16_t)mw;
        mds[nm].h = (uint16_t)mh;
        mds[nm].offset = (uint16_t)off;
        off += mw * mh;
        nm++;
        if (mw == 1 && mh == 1) break;
        mw = (mw > 1) ? ((mw + 1) / 2) : 1;
        mh = (mh > 1) ? ((mh + 1) / 2) : 1;
    }
    args.n_mips = (uint8_t)nm;
    args.max_mip_cfg = (uint8_t)(nm + 1);
    args.mip_desc_cnt = nm;
    args.mip_cap = off ? off : 1;
    args.mip_descs = mds;

    args.y_min = -50.0f;
    args.y_range = 100.0f;
    args.height_step = 0.08f;
    args.far_depth = 1000.0f;
    args.cull_min_z = 0.05f;
    args.clamp_depth_min = 0.2f;
    args.flag_depth_thresh = 250.0f;
    args.bias = 0.5f;
    args.sw = (float)args.screen_w;
    args.sw_m1 = args.sw - 1.0f;
    args.sh = (float)args.screen_h;
    args.sh_m1 = args.sh - 1.0f;

    /* Perspective-like projection coefficients */
    args.vx[0] = 1.4f;  args.vx[1] = 0.1f;  args.vx[2] = -0.05f; args.vx[3] = 0.0f;
    args.vy[0] = 0.05f; args.vy[1] = 1.6f;  args.vy[2] = 0.2f;   args.vy[3] = 0.0f;
    args.vz[0] = 0.1f;  args.vz[1] = -0.8f; args.vz[2] = 0.3f;   args.vz[3] = 120.0f;
    args.vw[0] = 0.02f; args.vw[1] = 0.9f;  args.vw[2] = -0.2f;  args.vw[3] = 100.0f;

    const size_t gn = (size_t)gw * (size_t)gh;
    const size_t tn = (size_t)tw * (size_t)th;
    const size_t mn = args.mip_cap;

    float *heights = (float *)malloc(gn * 4);
    uint8_t *cflags = (uint8_t *)malloc(gn);
    uint8_t *xbounds = (uint8_t *)malloc((size_t)gw * 48);
    uint8_t *zbounds = (uint8_t *)malloc((size_t)gh * 48);
    OccTile *t_ref = (OccTile *)calloc(tn, sizeof(OccTile));
    OccTile *t_opt = (OccTile *)calloc(tn, sizeof(OccTile));
    OccMip *m_ref = (OccMip *)malloc(mn * sizeof(OccMip));
    OccMip *m_opt = (OccMip *)malloc(mn * sizeof(OccMip));

    for (size_t i = 0; i < gn; i++) {
        heights[i] = (i % 7 == 0) ? 1.05f : frand(0.0f, 0.95f);
        cflags[i] = (uint8_t)(i & 3u);
    }
    for (int i = 0; i < gw; i++) {
        float *p = (float *)(xbounds + (size_t)i * 48);
        p[0] = -80.0f + i * 25.0f; p[1] = p[0] + 24.0f;
        p[2] = p[0] + 1.0f;        p[3] = p[1] - 1.0f;
    }
    for (int i = 0; i < gh; i++) {
        float *p = (float *)(zbounds + (size_t)i * 48);
        p[0] = -60.0f + i * 22.0f; p[1] = p[0] + 21.0f;
        p[2] = p[0] + 0.5f;        p[3] = p[1] - 0.5f;
    }
    if (wild == 2) {   /* (tiny: the same picture from products round the smallest normal, so what is flushed to zero moves it) */
        for (int i = 0; i < gw; i++) for (int k = 0; k < 4; k++) ((float *)(xbounds + (size_t)i * 48))[k] *= 1e-19f;
        for (int i = 0; i < gh; i++) for (int k = 0; k < 4; k++) ((float *)(zbounds + (size_t)i * 48))[k] *= 1e-19f;
        for (int k = 0; k < 4; k++) {
            const float by = k < 3 ? 1e-19f : 1e-38f;
            args.vx[k] *= by, args.vy[k] *= by, args.vz[k] *= by, args.vw[k] *= by;
        }
        args.y_min *= 1e-19f, args.y_range *= 1e-19f, args.cull_min_z = -1.0f;
    }
    if (wild == 1) {   /* (values the game's own scenes do not have: NaNs, infinities, corners behind the eye, zero w) */
        static const float odd[] = {NAN, INFINITY, -INFINITY, 0.0f, -0.0f, 1.0f, -3.5f, 1e30f, -1e30f, 1e-30f};
        #define WILD(x) do { if (frand(0.0f, 1.0f) < 0.08f) (x) = odd[(rng_state >> 12) % 10]; } while (0)
        for (size_t i = 0; i < gn; i++) WILD(heights[i]);
        for (int i = 0; i < gw; i++) for (int k = 0; k < 4; k++) WILD(((float *)(xbounds + (size_t)i * 48))[k]);
        for (int i = 0; i < gh; i++) for (int k = 0; k < 4; k++) WILD(((float *)(zbounds + (size_t)i * 48))[k]);
        args.vw[3] = frand(-60.0f, 100.0f);
    }
    if (wild == 3) {   /* (a camera whose planes are NaNs: the depth a flag starts at, or the far plane, a signalling one) */
        const uint32_t nan = seed & 2u ? 0x7f800001u : 0x7fc00000u;
        memcpy(seed & 4u ? &args.far_depth : &args.flag_depth_thresh, &nan, 4);
        args.flag_hi_bit = 2u;
    }
    for (size_t i = 0; i < mn; i++) {
        m_ref[i].min_d = m_opt[i].min_d = -1.0f;
        m_ref[i].max_d = m_opt[i].max_d = -1.0f;
        m_ref[i].flags = m_opt[i].flags = 0;
        m_ref[i].pad[0] = m_ref[i].pad[1] = m_ref[i].pad[2] = 0xa5;
        m_opt[i].pad[0] = m_opt[i].pad[1] = m_opt[i].pad[2] = 0xa5;
    }

    args.heights = heights;
    args.cell_flags = cflags;
    args.x_bounds = xbounds;
    args.z_bounds = zbounds;

    OccRasterArgs a_ref = args, a_opt = args;
    a_ref.tiles = t_ref; a_ref.mips = m_ref;
    a_opt.tiles = t_opt; a_opt.mips = m_opt;

    OccRasterOut o_ref, o_opt;
    memset(&o_ref, 0, sizeof o_ref);
    memset(&o_opt, 0, sizeof o_opt);
    occ_raster_ref(&a_ref, &o_ref);
    occ_raster_run(&a_opt, &o_opt);

    int err = 0;
    if (memcmp(&o_ref, &o_opt, sizeof o_ref) != 0) {
        fprintf(stderr, "FAIL seed=%u td=%u out mismatch: ref=(%u,%g,%g) opt=(%u,%g,%g)\n",
                seed, td, o_ref.pixel_count, o_ref.global_min, o_ref.global_max,
                o_opt.pixel_count, o_opt.global_min, o_opt.global_max);
        err = 1;
    }
    if (!err && memcmp(t_ref, t_opt, tn * sizeof(OccTile)) != 0) {
        for (size_t i = 0; i < tn; i++) {
            if (memcmp(&t_ref[i], &t_opt[i], sizeof(OccTile)) != 0) {
                fprintf(stderr, "FAIL seed=%u td=%u tile[%zu] ref=(%g,0x%04x,0x%02x,0x%02x) opt=(%g,0x%04x,0x%02x,0x%02x)\n",
                        seed, td, i, t_ref[i].depth, t_ref[i].mask, t_ref[i].pad, t_ref[i].status,
                        t_opt[i].depth, t_opt[i].mask, t_opt[i].pad, t_opt[i].status);
                break;
            }
        }
        err = 1;
    }
    if (!err && memcmp(m_ref, m_opt, mn * sizeof(OccMip)) != 0) {
        fprintf(stderr, "FAIL seed=%u td=%u mips mismatch\n", seed, td);
        err = 1;
    }

    free(heights); free(cflags); free(xbounds); free(zbounds);
    free(t_ref); free(t_opt); free(m_ref); free(m_opt);
    return err;
}

int main(void) {
    int fails = 0;
    for (uint8_t td = 1; td <= 4; td++) {
        for (uint8_t fp = 0; fp <= 1; fp++) {
            fails += run_case(100u + td * 10u + fp, 8, 8, 24, 16, td, fp, 0);
            fails += run_case(200u + td * 10u + fp, 16, 12, 32, 18, td, fp, 0);
            fails += run_case(300u + td * 10u + fp, 1, 1, 8, 8, td, fp, 0);
        }
    }
    for (uint32_t s = 0; s < 400; s++)
        fails += run_case(1000u + s * 7u, 1 + s % 11, 1 + s % 7, 4 + s % 29, 3 + s % 17, (uint8_t)(1 + s % 4), (uint8_t)(s >> 2 & 1), s & 1);
    for (uint32_t s = 0; s < 40; s++)
        fails += run_case(5000u + s, 1 + s % 11, 1 + s % 7, 4 + s % 29, 3 + s % 17, (uint8_t)(1 + s % 4), (uint8_t)(s >> 2 & 1), 3);
#if defined(__x86_64__)
    __builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() | 0x8040);   /* (FTZ and DAZ: FPCR.FZ as the console's game threads have it) */
    for (uint32_t s = 0; s < 400; s++)
        fails += run_case(9000u + s * 7u, 1 + s % 11, 1 + s % 7, 4 + s % 29, 3 + s % 17, (uint8_t)(1 + s % 4), (uint8_t)(s >> 2 & 1), s & 1 ? 2 : 0);
    __builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() & ~0x8040u);
#endif
    if (fails) { printf("%d cases differ\n", fails); return 1; }
    printf("avx2 %d ok\n", OCC_AVX2_FMA);
    return 0;
}
"""

# (a guest of 1 MB at 0x10000: the object, the frame, a grid of 6 x 5 cells, 16 x 9 tiles and the pyramid)
HOOK = r"""
#include <stdarg.h>
#define A64_NOESC
typedef struct { uint64_t x[32]; uint64_t vreg[32][2]; uint64_t fpcr; } Ctx;
#define BASE 0x10000ull
static _Alignas(16) uint8_t mem[1 << 20], was[1 << 20];
static uint8_t marked[1 << 20];
static int mismatches, lines, lefts;
static char left[512];   /* (the line about a call left to the lifted code) */
static void *hos_guest_range(uint64_t va, size_t n) {
    return va < BASE || n > sizeof mem || va - BASE > sizeof mem - n ? NULL : mem + (va - BASE);
}
static void written(const void *p, size_t n) { memset(marked + ((const uint8_t *)p - mem), 1, n); }
#define HOS_WRITTEN(p, n) written(p, n)
static int64_t hos_now_ns(void) { return 5; }
static void hos_log(const char *f, ...) {
    char s[512]; va_list v; va_start(v, f); vsnprintf(s, sizeof s, f, v); va_end(v);
    lines++; if (strstr(s, "MISMATCH (")) mismatches++;
    if (strstr(s, "left a call")) lefts++, memcpy(left, s, sizeof s);
}
@SOURCE@
static void p32(uint64_t at, uint32_t v) { memcpy(mem + at, &v, 4); }
static void p64(uint64_t at, uint64_t v) { memcpy(mem + at, &v, 8); }
static void pf(uint64_t at, float v) { memcpy(mem + at, &v, 4); }
static void vf(Ctx *c, int r, float v) { uint32_t u; memcpy(&u, &v, 4); c->vreg[r][0] = u; }
enum { SELF = 0x1000, SP = 0x2000, HEIGHTS = 0x3000, FLAGS = 0x4000, XB = 0x5000, ZB = 0x6000, TILES = 0x7000, DESCS = 0x9000,
       MIPS = 0xa000, GW = 6, GH = 5, TW = 16, TH = 9 };
static Ctx guest(void) {
    Ctx c; memset(&c, 0, sizeof c); memset(mem, 0xa5, sizeof mem); memset(marked, 0, sizeof marked);
    c.x[19] = BASE + SELF; c.x[20] = BASE + TILES; c.x[31] = BASE + SP; c.x[8] = 77;
    c.x[15] = TW * 4; c.x[10] = TH * 4; c.x[13] = 1; c.x[12] = 0xffff;
    mem[SELF + 1] = 0; mem[SELF + 0x6dd] = 4;
    p32(SELF + 0x510, GW); p32(SELF + 0x514, GH); p32(SELF + 0x5c0, TW); p32(SELF + 0x5c4, TH);
    p64(SELF + 0x650, BASE + HEIGHTS); p64(SELF + 0x658, BASE + FLAGS); p64(SELF + 0x4f8, BASE + XB); p64(SELF + 0x508, BASE + ZB);
    p32(SELF + 0x4f0, GW); p32(SELF + 0x500, GH);
    const uint16_t d[4][3] = {{8, 5, 0}, {4, 3, 40}, {2, 2, 52}, {1, 1, 56}};
    memcpy(mem + DESCS, d, sizeof d);
    p32(SELF + 0x6b0, 57); p64(SELF + 0x6b8, BASE + MIPS); p32(SELF + 0x6c0, 4); p64(SELF + 0x6c8, BASE + DESCS);
    mem[SELF + 0x6d8] = 4; mem[SELF + 0x6d9] = 5;
    pf(SELF + 0x1d8, -50); pf(SELF + 0x1dc, 50); pf(SELF + 0x44c, 1000); pf(SELF + 0x67c, 0.5f);
    p32(SP + 0x0c, 3); p32(SP + 0x10, 2); pf(SP + 0x14, 0.2f); pf(SP + 0x18, 250); pf(SP + 0x1c, 0.08f); pf(SP + 0x20, 0.05f);
    pf(SP + 0x24, -0.8f); pf(SP + 0x28, 120); pf(SP + 0x2c, 0.3f);
    pf(SP + 0x4c, TH * 4 - 1); pf(SP + 0x50, TH * 4); pf(SP + 0x54, TW * 4 - 1); pf(SP + 0x58, TW * 4);
    pf(SP + 0x5c, 100); pf(SP + 0x60, -0.2f); pf(SP + 0x70, 0); pf(SP + 0x80, 0.2f); pf(SP + 0x90, 0); pf(SP + 0xa0, -0.05f);
    vf(&c, 7, 1.4f); vf(&c, 25, 0.1f); vf(&c, 12, 0.05f); vf(&c, 26, 1.6f); vf(&c, 31, 0.1f); vf(&c, 9, 0.02f); vf(&c, 24, 0.9f);
    for (int i = 0; i < GW * GH; i++) { pf(HEIGHTS + i * 4, i % 7 ? (float)(i * 13 % 19) / 20 : 1.05f); mem[FLAGS + i] = i & 3; }
    for (int i = 0; i < GW; i++) { const float x = -80 + i * 25; const float v[4] = {x, x + 24, x + 1, x + 23}; memcpy(mem + XB + i * 48, v, 16); }
    for (int i = 0; i < GH; i++) { const float z = -60 + i * 22; const float v[4] = {z, z + 21, z + 0.5f, z + 20}; memcpy(mem + ZB + i * 48, v, 16); }
    memset(mem + TILES, 0, TW * TH * 8);
    for (int i = 0; i < 57; i++) { pf(MIPS + i * 12, -1); pf(MIPS + i * 12 + 4, -1); mem[MIPS + i * 12 + 8] = 0; }
    memcpy(was, mem, sizeof mem);
    return c;
}
/* what the lifted code does, by the model */
static void lifted(Ctx *c) {
    OccRasterArgs a; OccRasterOut o; uint8_t *self; size_t t, m;
    if (!occ_extract_and_validate(c, &a, &self, &t, &m)) { printf("model: declined\n"); exit(1); }
    occ_raster_ref(&a, &o);
    for (int i = 0; i < 4; i++) wrf32(self + 0x690 + i * 4, o.stats[i]);
    wrf32(self + 0x6a0, o.global_min); wrf32(self + 0x6a4, o.global_max);
    self[0x6a8] = o.global_flags; self[0x6da] = o.max_mip_out; c->x[8] = o.pixel_count;
}
#define CHECK(x) do { if (!(x)) { printf("line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main(int argc, char **argv) {
    const char mode = argc > 1 ? argv[1][0] : '1';
    static uint8_t want[sizeof mem];
    Ctx m = guest(); lifted(&m); memcpy(want, mem, sizeof mem);
    CHECK(m.x[8] > 0 && memcmp(want, was, sizeof want));
    Ctx c = guest();
    if (mode == '1') {
        CHECK(hos_oot_occ_raster(&c) == 1);
        CHECK(!memcmp(want, mem, sizeof mem));
        CHECK(!memcmp(&c, &m, sizeof c));   /* (w8 and no other register) */
        for (size_t i = 0; i < sizeof mem; i++) CHECK(mem[i] == was[i] || marked[i]);
        CHECK(!hos_oot_occ_checking);
        CHECK(lines == 1 && lefts == 0);
        /* (each left as it was, and the first of them said with its reason, once: the host's own mark is cleared for the next) */
        #define LEFT(why, change) do { c = guest(); change; memcpy(was, mem, sizeof mem); const Ctx b = c; occ_left_said = lefts = 0; \
            for (int again = 0; again < 3; again++) \
                CHECK(hos_oot_occ_raster(&c) == 0 && !memcmp(was, mem, sizeof mem) && !memcmp(&b, &c, sizeof c)); \
            CHECK(lefts == 1 && strstr(left, why)); } while (0)
        LEFT("debug mode", mem[SELF + 1] = 2);
        LEFT("FPCR has another rounding mode", c.fpcr = 1 << 22);
        LEFT("a tile's side (5, 0;", mem[SELF + 0x6dd] = 5);
        LEFT("the grid's size (6, 0;", p32(SELF + 0x514, 0));
        LEFT("the tiles' number (-1, 9;", p32(SELF + 0x5c0, -1));
        LEFT("too many cells", (p32(SELF + 0x510, 1 << 20), p32(SELF + 0x514, 1 << 10)));
        LEFT("cells, bounds or tiles outside", p64(SELF + 0x650, BASE + sizeof mem - 8));
        LEFT("cells, bounds or tiles outside", c.x[20] = 0);
        LEFT("the object or the stack is outside", c.x[31] = 0);
        LEFT("levels without a pyramid (0, 4;", p32(SELF + 0x6b0, 0));
        LEFT("too large a pyramid", p32(SELF + 0x6b0, 1 << 23));
        LEFT("the pyramid is outside", p64(SELF + 0x6b8, 0));
        LEFT("a subnormal far or nearest depth", p32(SELF + 0x44c, 0x00400001));   /* (moved as it is by the game's code) */
        LEFT("a subnormal far or nearest depth", p32(SP + 0x14, 0x80000001u));
#if defined(__x86_64__)
        LEFT("MXCSR does not flush as FPCR.FZ says", c.fpcr = 1 << 24);
#endif
        c = guest(); c.fpcr = 1 << 24;   /* (FZ is taken, on x86 only while the host flushes too) */
#if defined(__x86_64__)
        __builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() | 0x8040);
#endif
        CHECK(hos_oot_occ_raster(&c) == 1);
#if defined(__x86_64__)
        LEFT("MXCSR does not flush as FPCR.FZ says", c.fpcr = 0);
        __builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() & ~0x8040u);
#endif
    } else if (mode == 'f' || mode == 'n') {   /* (FZ=1 and a subnormal: 'f' the far plane, 'n' the nearest depth, met by near cells only) */
        const uint32_t tiny = 0x00400001;
        c = guest(); c.fpcr = 1 << 24;
        if (mode == 'f') p32(SELF + 0x44c, tiny);
        else {
            p32(SP + 0x14, tiny); pf(SELF + 0x44c, -1); pf(SP + 0x20, -2);
            for (int i = 0; i < GW * GH; i++) pf(HEIGHTS + i * 4, 1.05f);
            for (int i = 0; i < TW * TH; i++) pf(TILES + i * 8, -1);
        }
        memcpy(was, mem, sizeof mem);
#if defined(__x86_64__)
        __builtin_ia32_ldmxcsr(__builtin_ia32_stmxcsr() | 0x8040);
#elif defined(__aarch64__)
        __asm__ volatile("msr fpcr, %0" :: "r"((uint64_t)1 << 24));
#endif
        const int taken = hos_oot_occ_raster(&c);
        int kept = 0, flushed = 0;
        for (int i = 0; i < TW * TH; i++) {
            uint32_t d; memcpy(&d, mem + TILES + i * 8, 4);
            kept += d == tiny, flushed += d == 0;
        }
        uint32_t least; memcpy(&least, mem + SELF + 0x6a0, 4);
        if (mode == 'f') flushed = least == 0;
        if (taken) { printf("taken, %s\n", flushed ? "flushed" : kept ? "kept" : "not drawn"); return 1; }
        CHECK(!memcmp(was, mem, sizeof mem));
    } else if (mode == '0') {
        CHECK(hos_oot_occ_raster(&c) == 0 && !memcmp(was, mem, sizeof mem) && !hos_oot_occ_checking);
    } else {
        CHECK(hos_oot_occ_raster(&c) == 0 && !memcmp(was, mem, sizeof mem) && hos_oot_occ_checking);
        lifted(&c); hos_oot_occ_raster_end(&c); CHECK(mismatches == 0 && occ_total_checked == 1);
        hos_oot_occ_raster_end(&c); CHECK(occ_total_checked == 1);   /* (once a call) */
        c = guest(); CHECK(hos_oot_occ_raster(&c) == 0); lifted(&c); mem[TILES + 8 * 20 + 7] ^= 4; hos_oot_occ_raster_end(&c);
        CHECK(mismatches == 1 && occ_total_mismatch == 1);
        c = guest(); CHECK(hos_oot_occ_raster(&c) == 0); lifted(&c); c.x[8]++; hos_oot_occ_raster_end(&c);
        CHECK(mismatches == 1 && occ_total_mismatch == 2);   /* (the first is told, all are counted) */
    }
    printf("ok %c\n", mode);
    return 0;
}
"""


def compiler():
    return shutil.which("clang") or shutil.which("gcc")


class RasterTests(unittest.TestCase):
    def build(self, tmp, name, text, *flags):
        src, exe = Path(tmp) / (name + ".c"), Path(tmp) / (name + ".exe")
        src.write_text(text, encoding="utf-8")
        r = subprocess.run([compiler(), "-std=gnu11", "-O2", "-Wno-unknown-pragmas", *flags, "-I", str(ROOT / "host"), str(src), "-o",
                            str(exe), "-lm"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        return exe

    def run_it(self, exe, *args, code=0, **env):
        full = {k: v for k, v in os.environ.items() if not k.startswith("HOS_")}
        full.update(env)
        r = subprocess.run([str(exe), *args], capture_output=True, text=True, timeout=120, env=full)
        self.assertEqual(r.returncode, code, "exit %d: %s%s" % (r.returncode, r.stdout, r.stderr))
        return r.stdout + r.stderr if code else r.stdout

    def before(self, text, now, then):
        """the source with one form put back to the one before it"""
        self.assertEqual(text.count(now), 1, now)
        return text.replace(now, then)

    def kinds(self, tmp):
        """the compiler flags of the kernel's two forms, the second where this CPU runs it"""
        x86 = platform.machine().lower() in ("x86_64", "amd64")
        yield "scalar", ["-mno-avx", "-mno-avx2", "-mno-fma"] if x86 else []
        if x86 and subprocess.run([str(self.build(tmp, "probe", PROBE))]).returncode == 0:
            yield "avx2", ["-mavx2", "-mfma"]

    def test_the_kernel_bit_for_bit(self):
        with tempfile.TemporaryDirectory(prefix="hyrule-occ-") as tmp:
            for name, flags in self.kinds(tmp):
                with self.subTest(name):
                    self.assertIn("ok", self.run_it(self.build(tmp, name, MODEL + CASES, *flags)))
            # the control: a flag for a NaN too. The cases with a NaN plane differ, and no other
            old = Path(tmp) / "before"
            old.mkdir()
            kernel = (ROOT / "host" / "occ_raster.h").read_text(encoding="utf-8")
            (old / "occ_raster.h").write_text(self.before(
                kernel, "(min_z <= a->flag_depth_thresh) ? a->flag_hi_bit : 0u", "(min_z > a->flag_depth_thresh) ? 0u : a->flag_hi_bit"),
                encoding="utf-8")
            for name, flags in self.kinds(tmp):
                with self.subTest(name + ", before"):
                    said = self.run_it(self.build(tmp, "before-" + name, MODEL + CASES, "-I", str(old), *flags), code=1)
                    seeds = [int(x) for x in re.findall(r"FAIL seed=(\d+)", said)]
                    self.assertTrue(seeds)
                    self.assertTrue(all(5000 <= x < 5040 for x in seeds), said)

    def test_the_hook(self):
        source = (ROOT / "host" / "oot_occ_raster.c").read_text(encoding="utf-8")
        self.assertEqual(source.count('#include "hos.h"\n'), 1)
        source = source.replace('#include "hos.h"\n', "").replace('"../gpu/vk/', '"%s/gpu/vk/' % ROOT.as_posix())
        with tempfile.TemporaryDirectory(prefix="hyrule-occ-") as tmp:
            for name, flags in self.kinds(tmp):
                exe = self.build(tmp, "hook-" + name, MODEL + HOOK.replace("@SOURCE@", source), *flags)
                with self.subTest(name):
                    self.assertEqual(self.run_it(exe, "1"), "ok 1\n")
                    self.assertEqual(self.run_it(exe, "1", HOS_NATIVE_OCC_RASTER="1"), "ok 1\n")
                    self.assertEqual(self.run_it(exe, "0", HOS_NATIVE_OCC_RASTER="0"), "ok 0\n")
                    self.assertEqual(self.run_it(exe, "c", HOS_NATIVE_OCC_RASTER="check"), "ok c\n")
                    self.assertEqual(self.run_it(exe, "f"), "ok f\n")
                    self.assertEqual(self.run_it(exe, "n"), "ok n\n")
                # the controls: the call taken without a look at the one value. x86's minima and maxima then flush it
                for mode, value in (("f", "far_bits"), ("n", "clamp_bits")):
                    old = self.before(source, "%s - 1u < 0x007fffffu" % value, "%s != %s" % (value, value))
                    exe = self.build(tmp, "before-" + mode + name, MODEL + HOOK.replace("@SOURCE@", old), *flags)
                    with self.subTest(name + ", before", value=value):
                        said = self.run_it(exe, mode, code=1)
                        self.assertIn("taken, flushed" if platform.machine().lower() in ("x86_64", "amd64") else "taken, ", said)


if __name__ == "__main__":
    unittest.main()
