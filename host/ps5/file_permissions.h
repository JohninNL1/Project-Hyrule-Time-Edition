/* PS5 title data is public to the console's other users and FTP servers. */
#ifndef HOS_PS5_FILE_PERMISSIONS_H
#define HOS_PS5_FILE_PERMISSIONS_H
#ifdef __cplusplus
extern "C" {
#endif
/* Select an owned title data root before writes. Ensures the root is public,
 * without scanning or changing existing contents. Returns -1/errno on an unsafe
 * root or permission failure. Only data_dir.c may select an owned title root. */
int hos_ps5_permissions_prepare(const char *root, int create);
void hos_ps5_permissions_init(void);
/* The folder the console gives this title alone, and the title's own (read-only in a package: nothing is made, renamed or removed
 * there). A test names others. */
#ifndef HOS_PS5_PRIVATE_ROOT
#define HOS_PS5_PRIVATE_ROOT "/download0"
#endif
#ifndef HOS_PS5_TITLE_ROOT
#define HOS_PS5_TITLE_ROOT "/app0"
#endif
#ifdef __cplusplus
}
#endif
#endif
