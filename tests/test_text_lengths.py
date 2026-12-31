"""A text compared with a length written as a number: the number is the text's own length. The title's new name was two letters shorter than the
old one, so "hyrule_vk." was compared over 12 letters, the renderer was never found and the title stayed black on the console (2026-12-31).
And the PS5's stand-in for dlopen takes the names the program asks for: the real function, compiled here."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CALL = re.compile(r'\b(_?strn?i?(?:case)?n?cmp|_strnicmp|memcmp|memcpy)\s*\(((?:[^;"]|"(?:\\.|[^"\\\n])*")*?)"((?:\\.|[^"\\\n])*)"\s*,\s*(\d+)\s*\)')
ESCAPE = re.compile(r"\\(?:x[0-9a-fA-F]+|[0-7]{1,3}|.)")


def wrong(text):
    """(line, text, number) where the number is neither the text's length nor that with its end"""
    for m in CALL.finditer(text):
        size, n = len(ESCAPE.sub("x", m[3]).encode()), int(m[4])
        if n not in (size, size + 1):
            yield text.count("\n", 0, m.start(4)) + 1, m[3], n


def main():
    assert list(wrong('x = strncasecmp(base, "hyrule_vk.", 12);')) == [(1, "hyrule_vk.", 12)]
    assert not list(wrong('strncasecmp(a, "hyrule_vk.", 10) || memcmp(m, "one\\n", 5) || strncmp(b,\n "two", 3)'))
    found, seen = [], 0
    for folder in ("host", "gpu"):
        for p in sorted((ROOT / folder).rglob("*")):
            if p.suffix in (".c", ".cpp", ".h", ".inc") and "third_party" not in p.parts:
                text = p.read_text(encoding="utf-8", errors="replace")
                seen += len(CALL.findall(text))
                found += [f"{p.relative_to(ROOT)}:{line}: \"{t}\" is not {n} long" for line, t, n in wrong(text)]
    assert seen > 50, seen
    assert not found, "\n".join(found)

    source = (ROOT / "host/ps5/win32_ps5.c").read_text()
    body = re.search(r"^void \*hos_ps5_dlopen\(.*?^}\n", source, re.M | re.S)[0]
    asked = sorted(set(re.findall(r'"([\w-]+\.dll)"', (ROOT / "host/rx_backend.c").read_text())))
    assert asked == ["hyrule_vk.dll"], asked
    cc = os.environ.get("CC") or shutil.which("clang") or shutil.which("cc")
    with tempfile.TemporaryDirectory() as td:
        (Path(td) / "t.c").write_text(f"""#include <string.h>
#include <strings.h>
#define MOD_VK ((void *)1)
#define MOD_VULKAN ((void *)2)
#define MOD_SELF ((void *)3)
{body}
int main(void) {{
    const char *vk[] = {{"{asked[0]}", "/app0/{asked[0][:-4]}.so", "/app0/{asked[0]}"}};
    for (int i = 0; i < 3; i++) if (hos_ps5_dlopen(vk[i], 0) != MOD_VK) return 1 + i;
    if (hos_ps5_dlopen("vulkan-1.dll", 0) != MOD_VULKAN || hos_ps5_dlopen("/x/libvulkan.so.1", 0) != MOD_VULKAN) return 4;
    if (hos_ps5_dlopen("libSDL2-2.0.so.0", 0) || hos_ps5_dlopen("hyrule_v", 0) || hos_ps5_dlopen(0, 0) != MOD_SELF) return 5;
    return 0;
}}
""")
        subprocess.run([cc, "-std=gnu11", "-Wall", "-Werror", "-o", f"{td}/t", f"{td}/t.c"], check=True)
        code = subprocess.run([f"{td}/t"]).returncode
        assert code == 0, f"the console's dlopen: case {code}"
    print(f"PASS: {seen} texts compared over their own length; the console finds the renderer by the name the program asks for")


if __name__ == "__main__":
    main()
