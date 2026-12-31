/* Which of the game's sounds the controller speaker plays (pad_speaker.h). The title's own sound archives are read once, when the speaker is first turned on, from
   its game file (host/ps5/nup_romfs.c); each sound of a kind that is wanted is kept by its checksum (pad_sounds.h), and a wave buffer the game hands to
   nn::audio is known by the header that lies before its samples. No game data is in the build.
   After chulinx's port for Longshot Oberon (its branch feat/ps5-dualsense-speaker; docs/credits.md), itself after upstream Longshot's
   host/audio_source.c and host/zs.c; the kinds are those of its controller speaker mod. */
#include "pad_speaker.h"
#include "pad_sounds.h"

#include <pthread.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zstd.h>

#include "nup_romfs.h"

void hos_log(const char *fmt, ...);
#ifdef HOS_PAD_SPEAKER_TEST
const void *pad_sounds_guest(uint64_t a, uint64_t n);
#else
#include "../hos.h"
static const void *
pad_sounds_guest(uint64_t a, uint64_t n)
{
   return hos_mem_region(a, n) ? GP(a) : NULL;
}
#endif

/* ---- the kinds, in the order they are asked: the archives and the assets by name, and where they are heard with the row at On ---- */
#define GUIDE "Npc_Navi|Dm_Npc_Navi"
#define INTERFACE "UI_Static*"
static const struct { int mode; const char *archive, *asset; } kind[] = {
   {PAD_SPEAKER_ONLY, GUIDE, "*SE_Navi_Lock*"},                                    /* targeting */
   {PAD_SPEAKER_BOTH, GUIDE, "*SE_Navi_*"},                                        /* Navi herself */
   {PAD_SPEAKER_ONLY, "NV_*_Custom_Navi*", "*"},                                   /* and her calls */
   {PAD_SPEAKER_BOTH, "Ocarina", "*"},
   {PAD_SPEAKER_ONLY, "Armor_Child_AgonyStone", "*"},
   {PAD_SPEAKER_BOTH, "Fairy|RevivalFairy", "*"},
   {PAD_SPEAKER_ONLY, "Obj_Rupee*|Obj_Heart*|DropItem|Obj_Token_Gold|Obj_MagicJar_*", "*"},
   {PAD_SPEAKER_ONLY, INTERFACE, "*SE_UI_PickUp_*|*SE_Sys_HeartRecover*|*SE_Sys_KeySmallGet*|*SE_Sys_BossKeyGet*|*SE_Sys_PieceofHeart*|*SE_Sys_PeaceOfHeart*"
                                 "|*SE_Sys_HeartMax_Up*|*SE_Sys_MagicRecover*"},
   {PAD_SPEAKER_ONLY, "Player", "*SE_Sys_HeartAlert*"},
   {PAD_SPEAKER_ONLY, "Weapon_FishingRod|Weapon_Lure|Weapon_SinkingLure", "*"},
   {PAD_SPEAKER_ONLY, "Animal_Fish_*", "*Bite*|*Hooking*"},
   {PAD_SPEAKER_ONLY, "Weapon_Bottle_*", "*"},
   {PAD_SPEAKER_BOTH, "Item_*|Weapon_Range_*", "*"},                               /* what is held and shot with */
   {PAD_SPEAKER_ONLY, INTERFACE, "*SE_Sys_*|*SE_UI_*"},                            /* the menus */
};
enum { KINDS = sizeof kind / sizeof kind[0] };

/* One pattern, n characters of p: "*" is any run */
static bool
wildcard(const char *p, size_t n, const char *s)
{
   for (; n; p++, n--, s++) {
      if (*p == '*') {
         do
            if (wildcard(p + 1, n - 1, s))
               return true;
         while (*s++);
         return false;
      }
      if (*p != *s)
         return false;
   }
   return !*s;
}

/* Any of the patterns, which '|' separates */
static bool
matches(const char *patterns, const char *s)
{
   for (const char *p = patterns;; p++) {
      const size_t n = strcspn(p, "|");
      if (wildcard(p, n, s))
         return true;
      if (!*(p += n))
         return false;
   }
}

static int
kind_of(const char *archive, const char *asset)
{
   for (int i = 0; i < KINDS; i++)
      if (matches(kind[i].archive, archive) && matches(kind[i].asset, asset))
         return i + 1;
   return 0;
}

static bool
archive_wanted(const char *archive)
{
   for (int i = 0; i < KINDS; i++)
      if (matches(kind[i].archive, archive))
         return true;
   return false;
}

int
pad_speaker_mode(int route)
{
   const int row = route < 1 || route > KINDS ? 0 : pad_speaker_row();
   return !row ? PAD_SPEAKER_OFF : row >= 2 ? PAD_SPEAKER_BOTH : kind[route - 1].mode;
}

/* ---- the archives: zstd frames made with one of the game's own dictionaries (Pack/ZsDic.pack.zs: a SARC in a plain frame) ---- */
#define MOST_FILE (64u << 20)
static struct { unsigned id; ZSTD_DDict *dict; char name[48]; } dicts[16];
static int ndicts;

static uint8_t *
unpack(const uint8_t *z, size_t zn, size_t *n, const ZSTD_DDict *dict)
{
   const unsigned long long raw = ZSTD_getFrameContentSize(z, zn);
   if (raw == ZSTD_CONTENTSIZE_ERROR || raw == ZSTD_CONTENTSIZE_UNKNOWN || raw > MOST_FILE)
      return NULL;
   uint8_t *d = malloc((size_t)raw + 1);
   ZSTD_DCtx *ctx = d ? ZSTD_createDCtx() : NULL;
   const size_t got = !ctx ? 0 : dict ? ZSTD_decompress_usingDDict(ctx, d, (size_t)raw, z, zn, dict) : ZSTD_decompressDCtx(ctx, d, (size_t)raw, z, zn);
   ZSTD_freeDCtx(ctx);
   if (!ctx || ZSTD_isError(got) || got != raw) {
      free(d);
      return NULL;
   }
   *n = (size_t)raw;
   return d;
}

static uint8_t *
read_file(const char *name, size_t *n)
{
   char path[512];
   snprintf(path, sizeof path, "%s/%s", NUP_ROMFS_ROOT, name);
   const int64_t h = nup_romfs_open_file(path);
   if (h < 0)
      return NULL;
   const uint64_t size = nup_romfs_size(h);
   uint8_t *b = size <= MOST_FILE ? malloc((size_t)size + 1) : NULL;
   if (b && nup_romfs_pread(h, b, (size_t)size, 0) != (int64_t)size)
      free(b), b = NULL;
   nup_romfs_close(h);
   *n = (size_t)size;
   return b;
}

static void
read_dictionaries(void)
{
   size_t zn = 0, n = 0;
   uint8_t *z = read_file("Pack/ZsDic.pack.zs", &zn), *p = z ? unpack(z, zn, &n, NULL) : NULL;
   free(z);
   const size_t head = p && n >= 0x14 && !memcmp(p, "SARC", 4) && pad_sounds_u16(p + 6) == 0xfeff ? pad_sounds_u16(p + 4) : 0;
   const size_t data = head ? pad_sounds_u32(p + 12) : 0;
   if (head && head + 12 <= n && !memcmp(p + head, "SFAT", 4) && data <= n) {
      const size_t count = pad_sounds_u16(p + head + 6), nodes = head + pad_sounds_u16(p + head + 4), names = nodes + count * 16 + 8;
      for (size_t i = 0; i < count && nodes + i * 16 + 16 <= n && ndicts < (int)(sizeof dicts / sizeof dicts[0]); i++) {
         const uint8_t *e = p + nodes + i * 16;
         const uint32_t from = pad_sounds_u32(e + 8), to = pad_sounds_u32(e + 12);
         ZSTD_DDict *d = from <= to && to <= n - data ? ZSTD_createDDict(p + data + from, to - from) : NULL;
         if (!d)
            continue;
         dicts[ndicts].id = ZSTD_getDictID_fromDict(p + data + from, to - from), dicts[ndicts].dict = d;
         const size_t at = names + 4 * (size_t)(pad_sounds_u32(e + 4) & 0xffffff);
         if (at < n && memchr(p + at, 0, n - at))
            snprintf(dicts[ndicts].name, sizeof dicts[0].name, "%s", (const char *)p + at);
         ndicts++;
      }
   }
   free(p);
   if (!ndicts)
      hos_log("pad speaker: no dictionaries in Pack/ZsDic.pack.zs");
}

/* (a frame names its dictionary by number, or not at all: then it is the archives' own, zs.zsdic) */
static const ZSTD_DDict *
dictionary_for(const uint8_t *z, size_t zn)
{
   const unsigned id = ZSTD_getDictID_fromFrame(z, zn);
   for (int i = 0; i < ndicts; i++)
      if (id ? dicts[i].id == id : !strcmp(dicts[i].name, "zs.zsdic"))
         return dicts[i].dict;
   return NULL;
}

/* ---- the list, made once in a thread of its own ---- */
static PadSoundsTable *table; /* (NULL until it is whole) */

static void *
load_main(void *unused)
{
   (void)unused;
   PadSoundsTable *t = calloc(1, sizeof *t);
   int files = 0, failed = 0, dir = 0;
   uint64_t size = 0;
   const int64_t node = t ? nup_romfs_find(NUP_ROMFS_ROOT "/Sound/Resource", &dir, &size) : -1;
   if (node >= 0 && dir) {
      read_dictionaries();
      uint32_t cursor = 0;
      const char *name;
      size_t len;
      int is_dir;
      while (nup_romfs_dir_next(node, &cursor, &name, &len, &is_dir, &size)) {
         char archive[200], path[256];
         if (is_dir || len <= 8 || len >= sizeof archive || memcmp(name + len - 8, ".bars.zs", 8))
            continue;
         memcpy(archive, name, len - 8), archive[len - 8] = 0;
         if (!archive_wanted(archive))
            continue;
         snprintf(path, sizeof path, "Sound/Resource/%.*s", (int)len, name);
         size_t zn = 0, n = 0;
         uint8_t *z = read_file(path, &zn), *bars = z ? unpack(z, zn, &n, dictionary_for(z, zn)) : NULL;
         free(z);
         if (bars && pad_sounds_add_bars(t, archive, bars, n, kind_of) >= 0)
            files++;
         else if (failed++ < 6)
            hos_log("pad speaker: %s is not read as a sound archive: its sounds stay on the TV", archive);
         free(bars);
      }
   }
   for (int i = 0; i < ndicts; i++)
      ZSTD_freeDDict(dicts[i].dict);
   ndicts = 0;
   hos_log("pad speaker: %d sounds from %d archives%s", t ? t->count : 0, files, t && t->full ? "; the list is full, some are left out" : "");
   __atomic_store_n(&table, t, __ATOMIC_RELEASE);
   return NULL;
}

void
pad_sounds_load(void) /* (the speaker's thread) */
{
   static bool begun;
   if (begun)
      return;
   begun = true;
   pthread_attr_t attr;
   pthread_attr_init(&attr);
   (void)pthread_attr_setstacksize(&attr, 512 << 10);
   pthread_t thread;
   if (pthread_create(&thread, &attr, load_main, NULL) == 0)
      pthread_detach(thread);
   pthread_attr_destroy(&attr);
}

/* ---- a wave buffer's sound: by the header before its samples. Where one was found is remembered, all its channels at once (under the mixer's lock) ---- */
enum { KNOWN = 512 };
static struct { uint64_t data; uint32_t back, crc; } known[KNOWN]; /* (back 0: there is no header before it) */

static unsigned
known_slot(uint64_t data)
{
   return (unsigned)(((data >> 6) * 0x9E3779B97F4A7C15ull) >> 55) & (KNOWN - 1);
}

/* The header's distance, looked for in as much as can be read before the samples */
static size_t
look_back(uint64_t data, size_t before, uint32_t *crc)
{
   const uint8_t *p = NULL;
   for (; before >= BWAV_ALIGN * 2; before = before / 2 / BWAV_ALIGN * BWAV_ALIGN)
      if (data > before && (p = pad_sounds_guest(data - before, before)) != NULL)
         return pad_sounds_find_back(p + before, before, crc);
   return 0;
}

int
pad_speaker_route(uint64_t data)
{
   const PadSoundsTable *t = __atomic_load_n(&table, __ATOMIC_ACQUIRE);
   if (!t || !data)
      return -1;
   const unsigned slot = known_slot(data);
   const bool seen = known[slot].data == data;
   uint32_t crc = known[slot].crc;
   size_t back = seen ? known[slot].back : 0;
   if (back) { /* (still the same sound there?) */
      const uint8_t *h = pad_sounds_guest(data - back, back);
      if (h && pad_sounds_is_bwav(h, back) && pad_sounds_u32(h + BWAV_CRC) == crc)
         return pad_sounds_get(t, crc);
   }
   back = look_back(data, BWAV_FIRST_MAX, &crc); /* (a first channel's header is close) */
   if (!back && !(seen && !known[slot].back))
      back = look_back(data, BWAV_MAX_BEFORE, &crc);
   if (!back) {
      known[slot].data = data, known[slot].back = 0;
      return -1;
   }
   const uint8_t *h = pad_sounds_guest(data - back, back);
   for (unsigned ch = 0; h && ch < pad_sounds_u16(h + BWAV_CHANNELS); ch++) {
      const uint32_t off = pad_sounds_u32(h + BWAV_HEADER + ch * BWAV_CHANNEL + BWAV_CHANNEL_SAMPLES);
      if (off < BWAV_ALIGN * 2)
         continue;
      const uint64_t start = data - back + off;
      const unsigned s = known_slot(start);
      known[s].data = start, known[s].back = off, known[s].crc = crc;
   }
   return pad_sounds_get(t, crc);
}
