"""hyrule_env.txt: a comment after a value is not part of it (host/hos_main.c load_hyrule_env_file, run as it is).

python -I -B tests/test_env_file_comments.py [--cc clang]
"""
import argparse
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from srccut import block

ROOT = Path(__file__).resolve().parents[1]
CASES = [("RX_VK_A=1", "1"), ("RX_VK_B=1   # on", "1"), ("RX_VK_C=0\t# off, tab", "0"), ("RX_VK_D=a#b", "a#b"), ("RX_VK_E=   # nothing", ""),
         ("  RX_VK_F=4,8 # two", "4,8"), ("# RX_VK_G=1", None), ("RX_VK_H=12  ", "12"), ("RX_VK_I=#1", "#1")]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="clang" if platform.system() == "Darwin" else "gcc")
    a = p.parse_args()
    s = (ROOT / "host/hos_main.c").read_text(encoding="utf-8")
    checks = "".join('    { const char *v = getenv("%s"); if (%s) { printf("%s: %%s\\n", v ? v : "(unset)"); return 1; } }\n' % (
        n, ("!v || strcmp(v, \"%s\")" % want) if want is not None else "v", n)
        for n, want in ((line.lstrip("# ").split("=")[0], want) for line, want in CASES))
    source = '''#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define MAX_PATH 4096
typedef unsigned DWORD;
static const char *folder;
static DWORD hos_game_path_a(char *path, DWORD n) { return (DWORD)snprintf(path, n, "%s/game", folder); }
static int env_line_allowed(const char *name, const char *value) { (void)value; return !strncmp(name, "RX_", 3); }
static ''' + block(s, "void load_hyrule_env_file(void) {") + '''
int main(int argc, char **argv) {
    (void)argc, folder = argv[1];
    load_hyrule_env_file();
''' + checks + "    return 0;\n}\n"
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        (t / "hyrule_env.txt").write_text("\n".join(line for line, _ in CASES) + "\n", encoding="utf-8")
        (t / "env.c").write_text(source, encoding="utf-8")
        subprocess.run([a.cc, "-O1", "-w", str(t / "env.c"), "-o", str(t / "env")], check=True)
        subprocess.run([str(t / "env"), str(t)], check=True, timeout=20)
    print("PASS: comments after values")


if __name__ == "__main__":
    main()
