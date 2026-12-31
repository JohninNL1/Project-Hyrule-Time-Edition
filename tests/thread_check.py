"""For tests with threads: the compiler's thread checker where it can run, else its memory checker (Docker's Intel emulation on a Mac, and some Linux kernels,
leave the thread checker no room)."""
from pathlib import Path
import subprocess


def flags(folder):
    source, exe = Path(folder) / "thread_check.c", Path(folder) / "thread_check"
    source.write_text("int main(void) { return 0; }\n")
    for sanitizer in ("-fsanitize=thread", "-fsanitize=address,undefined"):
        built = subprocess.run(["cc", sanitizer, str(source), "-o", str(exe)], capture_output=True)
        if built.returncode == 0 and subprocess.run([str(exe)], capture_output=True).returncode == 0:
            print("checked with", sanitizer)
            return [sanitizer]
    print("checked without a sanitizer: none runs here")
    return []
