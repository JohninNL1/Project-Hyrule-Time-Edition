/* (Longshot #3177) The full-screen texts read aloud keep the game's own pace under the Insert menu's Text speed.

   After a sage's medallion the game shows their last words alone on a white screen, with a voice, and closes the screen a while
   after the last letter: letters stepped faster closed it with the voice still speaking.

   f_80a8c460 looks a message box's text up; nx2/oot_patches.py calls hos_oot_text_opened after that lookup with its answer (0:
   found) and the address of the message file's name pointer. While the last text found is one of these (its file
   EventFlowMsg/Dm_Awake_<sage>_Get), hos_text_aloud is 1 and the letters' block of f_80b1e140 leaves its time as it is.

   HOS_TEXT_ALOUD_PACE=0 (or off, false, no): the Text speed for these too, as before. */
#include "hos.h"
#include "../gpu/vk/compat/hyrule_env.h"
#include <stdlib.h>
#include <string.h>

volatile int hos_text_aloud = 0;   /* (the lifted code reads it: nx2/oot_patches.py TEXT_ADD) */

/* Whether the message file holds a full-screen text read aloud: the sages' last words */
static int text_read_aloud(const char *file) {
    static const char head[] = "EventFlowMsg/Dm_Awake_", tail[] = "_Get";
    if (strncmp(file, head, sizeof head - 1)) return 0;
    const char *rest = file + sizeof head - 1;
    const size_t n = strnlen(rest, 256);
    return n < 256 && n >= sizeof tail - 1 && !strcmp(rest + n - (sizeof tail - 1), tail);
}

void hos_oot_text_opened(Ctx *c, uint32_t answer, uint64_t file) {
    static int on = -1;
    if (on < 0) {
        const char *e = getenv("HOS_TEXT_ALOUD_PACE");
        on = !(e && env_value_off(e));
    }
    if (!on || answer) return;   /* (a text not found leaves the one on the screen) */
    const uint64_t name = file ? recomp_load64(c, file) : 0;
    hos_text_aloud = name ? text_read_aloud((const char *)GP(name)) : 0;
}
