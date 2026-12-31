"""Compiler, build and run helpers for game-free tests that build the vendored a64-kit translator (tests/test_cmpflags.py).

(Longshot Plus's test_cmpflags imports these from a tests/test_fpx_sticky.py that is not in its tree or Project Hyrule's.)"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "nx2"))
import kit  # noqa: E402,F401  (puts the a64-kit's lift on sys.path)

KIT = os.path.join(ROOT, "third_party", "a64-kit")


def skip(why):
    print("SKIP: " + why)
    sys.exit(0)


def compiler(given, env, names, default):
    """the compiler named on the command line, then by the environment, then the first of names on PATH"""
    for name in (given, os.environ.get(env)) + tuple(names):
        if name and shutil.which(name):
            return shutil.which(name)
    return None


def target_flags(tool, tmp):
    return []   # (the host's own target: x86-64 Linux)


def build(command, what):
    r = subprocess.run(command, capture_output=True, text=True)
    if r.returncode:
        print("FAIL: building %s: %s" % (what, (r.stderr or r.stdout)[-3000:]))
        sys.exit(1)


def run(command, timeout=None):
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout)
