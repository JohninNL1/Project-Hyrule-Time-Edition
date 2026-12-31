"""The lift is made again when anything it reads changes, on both builders (ps5/build_linux.sh, ps5/win_build.py).

Its result is kept in work/lift with a stamp of its inputs. A file missing from the stamp is a change that never reaches the game:
nx2/oot_site_fixes.py was missing on Windows, the translator (third_party/a64-kit) and the names of the host's hooks on both.

  - both builders list the same files, in the same order, and each is there;
  - the list holds every module nx2/lift.py, nx2/split_hot.py and nx2/oot_patches.py import, themselves or through another, and
    the translator's own sources;
  - both make the same stamp of the same tree; a changed file, a changed list of hooks and a renamed hook each change it, and
    host code that is no hook does not.

python -I -B tests/test_lift_stamp.py
"""
import ast
import hashlib
import re
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KIT = "third_party/a64-kit"


def linux_part(text):
    """ps5/build_linux.sh's list and the function that reads it"""
    start = text.index("lift_files=(")
    return text[start:text.index("lift_mark=", start)]


def linux_files(text):
    return re.search(r"lift_files=\((.*?)\)", text, re.S).group(1).split()


def imported(starts):
    """The files of this tree the given ones import, with themselves"""
    where = {}
    for folder in ("nx2", KIT + "/lift", KIT + "/tools", KIT + "/hos"):
        for path in sorted((ROOT / folder).glob("*.py")):
            where.setdefault(path.stem, folder + "/" + path.name)
    seen, todo = set(), list(starts)
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for node in ast.walk(ast.parse((ROOT / name).read_text(encoding="utf-8"))):
            modules = ([a.name for a in node.names] if isinstance(node, ast.Import) else
                       [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            todo += [where[m.split(".")[0]] for m in modules if m.split(".")[0] in where]
    return seen


class LiftStamp(unittest.TestCase):
    def setUp(self):
        self.windows = runpy.run_path(str(ROOT / "ps5/win_build.py"), run_name="win_build")
        self.linux = linux_part((ROOT / "ps5/build_linux.sh").read_text(encoding="utf-8"))

    def test_both_builders_list_the_same_files(self):
        files = linux_files(self.linux)
        self.assertEqual(files, list(self.windows["LIFT_FILES"]))
        self.assertEqual(len(files), len(set(files)))
        self.assertEqual([f for f in files if not (ROOT / f).is_file()], [])

    def test_the_list_holds_what_the_lift_reads(self):
        needed = imported(("nx2/lift.py", "nx2/split_hot.py", "nx2/oot_patches.py"))
        self.assertIn("nx2/poll.py", needed)
        needed |= {KIT + "/lift/a64emit.cpp", KIT + "/lift/suyu/arm64_to_c.h", "nx2/ran_funcs.txt",
                   "ps5/profiles/hot_funcs_hyrule_v3.txt"}
        self.assertEqual(sorted(needed - set(self.windows["LIFT_FILES"])), [])

    def stamps(self, tree):
        """(Linux's inputs, Windows's), each hashed"""
        bash = shutil.which("bash")
        if not bash or not shutil.which("sha256sum"):
            self.skipTest("no bash with sha256sum")
        out = subprocess.run([bash, "-c", "set -euo pipefail\n" + self.linux + "lift_inputs"], cwd=tree, check=True,
                             capture_output=True).stdout
        return tuple(hashlib.sha256(t).hexdigest() for t in (out, self.windows["lift_inputs"](str(tree)).encode()))

    def test_stamp_follows_the_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            tree = Path(folder)
            for name in self.windows["LIFT_FILES"]:
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                (tree / name).write_text("# " + name + "\n", encoding="utf-8", newline="\n")
            (tree / "host").mkdir()
            hooks = tree / "host/nn_a.c"
            hooks.write_text("HLE(_ZN2nn1aEv) { RET(0); }\nENTRY_HOOK_SYM_FROM(memset, 8) {\nvoid imp_b(Ctx *c) {\n",
                             encoding="utf-8", newline="\n")
            seen = [self.stamps(tree)]
            self.assertEqual(*seen[0])

            def changed():
                now = self.stamps(tree)
                self.assertEqual(*now)
                self.assertNotIn(now, seen)
                seen.append(now)

            for name in ("nx2/oot_site_fixes.py", "nx2/poll.py", KIT + "/lift/suyu/arm64_to_c.h"):
                (tree / name).write_text("changed\n", encoding="utf-8", newline="\n")
                changed()
            (tree / "nx2/oot_fov.py").unlink()
            changed()
            with hooks.open("a", encoding="utf-8", newline="\n") as f:
                f.write("ENTRY_HOOK_SYM(_ZN2nn1cEv) {\n")
            changed()
            hooks.write_text(hooks.read_text(encoding="utf-8").replace("_ZN2nn1aEv", "_ZN2nn1dEv"), encoding="utf-8", newline="\n")
            changed()
            with hooks.open("a", encoding="utf-8", newline="\n") as f:
                f.write("static int helper(void) { return 1; }\n    HLE(not_at_the_start)\n")
            self.assertEqual(self.stamps(tree), seen[-1])


if __name__ == "__main__":
    unittest.main()
