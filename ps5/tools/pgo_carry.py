"""Carry a recorded compiler profile over to a changed translation or renderer, without a console; and say what a profile fits.

    python3 -I ps5/tools/pgo_carry.py --check [--tree TREE] [--profile P] [--renderer] [--at-least 60]
    python3 -I ps5/tools/pgo_carry.py --old TREE --profile P --tree TREE --out NEW.profdata [--renderer]

clang gives a function its recorded counts only when the function's name and a hash of its control flow are those of the build that
counted. The counts themselves stay true for the guest's blocks when the translator writes the same code another way. So this asks
clang which piece of the source each counter covers (its coverage regions), in the text the profile was recorded with (--old) and in
the text to be built (--tree), and gives each new counter the count of the same place:

  block     a label, a jump to a label, a switch case, the entry: found by the guest's own addresses, so exact
  form      a test inside an instruction (a flag, a lane loop, a select): the same test, in order, between the same two block marks;
            its share of the times it is reached is kept
  learned   no such test there: the share the same test had elsewhere (first in this function, then in all of them)
  guess     a test the old text did not have at all: a stated guess (GUESS below, or half)

A wrong count can only make the code slower, never wrong. The tables printed say how much was carried in each way.
--renderer does the same for the functions of the renderer that the profile no longer fits; there the source's own lines, matched in
order, take the place of the guest's addresses, so more of it is learned or guessed.

TREE is a copy of this repository with its translation in work/lift (nx2/lift.py, nx2/split_hot.py, nx2/oot_patches.py ran there);
the flags of every file come from that tree's own ps5/build.py. Needs clang and llvm-profdata 18 (PS5_CLANG), the payload SDK
(PS5_PAYLOAD_SDK), PS5_Vulkan (PS5_VULKAN) and, for --renderer, the libraries (PS5_DEPS), as the build does. Nothing of the game's text
is written: a profile holds names, hashes and counts.
"""
import argparse
import bisect
import collections
import difflib
import json
import multiprocessing
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOT = re.compile(r"code_hot\w*\.c$")
LIFTED = re.compile(r"f_[0-9a-f]{8}$")

# The files a build compiles with the profile, with their flags, from the tree's own ps5/build.py
JOBS = r"""
import importlib.util, json, os, sys
tree, out = sys.argv[1:3]
sys.path.insert(0, os.path.join(tree, "ps5"))
s = importlib.util.spec_from_file_location("ps5_build", os.path.join(tree, "ps5", "build.py"))
b = importlib.util.module_from_spec(s); s.loader.exec_module(b)
jobs = []
for j in b.jobs_for(b.rtgen.write(os.path.join(b.OUT, "rt64")), os.path.join(b.OUT, "gen")):
    if any(a.startswith("-fprofile-instr-use=") for a in j[2]):
        flags = [a for a in j[2] if not a.startswith(("-fprofile-instr-use=", "-flto")) and "_PROFILE_SHA1=" not in a]
        jobs.append((os.path.normpath(j[0]), b.cc_wrapper(j[0].endswith(".cpp")) + flags))
json.dump(dict(jobs=jobs, sdk=b.SDK), open(out, "w"))
"""


def say(*a):
    print("pgo_carry:", *a, flush=True)


# ---- clang ------------------------------------------------------------------------------------------------------------------------
def tool(name):
    """clang or an LLVM tool, version 18 (the console's)"""
    have = os.environ.get("PS5_CLANG")
    dirs = ([os.path.dirname(os.path.realpath(have)), os.path.dirname(have)] if have else []) + \
        [os.path.join(os.environ.get("PS5_DEPS") or os.path.join(ROOT, "deps"), "llvm", "bin"),
         "/opt/homebrew/opt/llvm@18/bin", "/usr/lib/llvm-18/bin", "/usr/local/opt/llvm@18/bin"]
    for p in [have if name == "clang" else None] + [os.path.join(d, name) for d in dirs] + [shutil.which(name + "-18"), shutil.which(name)]:
        if p and os.path.exists(p):
            try:
                out = subprocess.run([p, "--version"], capture_output=True, text=True).stdout
            except OSError:   # (the bundle's Linux programs on a Mac)
                continue
            if re.search(r"version 18\.", out):
                return p
    sys.exit("pgo_carry: %s 18 was not found (PS5_CLANG)" % name)


FP_NATIVE = re.compile(r"RX_FP_NATIVE=\"\$\{RX_FP_NATIVE-(\d*)\}\"")


def jobs_of(tree, work, renderer, profile, recorded=False):
    """[(source, command)] of the files that are built with the profile: the hot chunks, or the renderer's own files. recorded: the tree
    of the recorded profile, whose float headers are always those of its own build script; RX_FP_NATIVE is for the tree to be built"""
    if not os.path.isdir(os.path.join(tree, "work", "lift", "sa", "gen")):
        sys.exit("pgo_carry: %s has no translation in work/lift: build it, or run its translation, first" % tree)
    env = {k: v for k, v in os.environ.items() if k != "PS5_VK_LTO"}
    if recorded or "RX_FP_NATIVE" not in env:
        with open(os.path.join(tree, "ps5", "build_linux.sh"), encoding="utf-8") as f:
            m = FP_NATIVE.search(f.read())
        if not m:
            sys.exit("pgo_carry: %s: ps5/build_linux.sh does not say its RX_FP_NATIVE: set it" % tree)
        env["RX_FP_NATIVE"] = m[1]
    env.update(PS5_PGO=os.path.abspath(profile), PS5_VK_PGO=os.path.abspath(profile),
               OOT_WORK=os.path.join(tree, "work", "lift"), PS5_BUILD_DIR=work, PS5_CLANG=tool("clang"), PYTHONDONTWRITEBYTECODE="1")
    deps = [d for d in (os.path.join(t, *p) for t in (tree, ROOT) for p in ((".local", "ps5-deps"), ("deps",))) if os.path.isdir(os.path.join(d, "cpm"))]
    if deps:
        env.setdefault("PS5_DEPS", deps[0])
    for key, name in (("PS5_VULKAN", "PS5_Vulkan"), ("PS5_PAYLOAD_SDK", "ps5-payload-sdk")):   # (the bundle of ps5/build_linux.sh has both)
        if os.path.isdir(os.path.join(env.get("PS5_DEPS", ""), name)):
            env.setdefault(key, os.path.join(env["PS5_DEPS"], name))
    env.setdefault("PS5_VULKAN", os.path.join(ROOT, "..", "PS5_Vulkan"))
    sdk = os.path.join(env["PS5_VULKAN"], ".deps", "native", "ps5-payload-sdk")
    if os.path.isdir(sdk):
        env.setdefault("PS5_PAYLOAD_SDK", sdk)
    os.makedirs(work, exist_ok=True)
    out = os.path.join(work, "jobs.json")
    r = subprocess.run([sys.executable, "-c", JOBS, tree, out], env=env, cwd=tree, capture_output=True, text=True)
    if r.returncode:
        sys.exit("pgo_carry: %s: ps5/build.py gave no list of files:\n%s" % (tree, r.stderr[-1500:]))
    with open(out) as f:
        d = json.load(f)
    env.setdefault("PS5_PAYLOAD_SDK", d["sdk"])
    keep = [(s, c) for s, c in d["jobs"] if bool(HOT.match(os.path.basename(s))) != renderer]
    if not keep:
        sys.exit("pgo_carry: %s has no %s" % (tree, "renderer files" if renderer else "code_hot_*.c: translate the game there first"))
    return keep, env


# (the macro taken back: the text as the build that uses the profile sees it. nx2/rtgen.py leaves the small functions out of a counting one)
COUNT = ["-fprofile-instr-generate", "-mllvm", "-disable-vp=true", "-U__LLVM_INSTR_PROFILE_GENERATE"]
INC = re.compile(rb'@llvm\.instrprof\.increment(?:\.step)?\(ptr (@"[^"]+"|@[\w.$]+), i64 (-?\d+), i32 (\d+), i32 0[,)]')
NAME = re.compile(rb'^(@"?__profn_[^\n]*?) = [^\n]*? c"((?:[^"\\]|\\.)*)"', re.M)
REGION = re.compile(r"^  (?:(\w+),)?File (\d+), (\d+):(\d+) -> (\d+):(\d+) = (.*?)(?: \(Expanded file = (\d+)\))?$")


def read_hashes(path, got):
    """name -> (hash, counters) out of the instrumented IR that comes through the pipe"""
    use, names, tail = {}, {}, b""
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 25)
            text = tail + b
            cut = text.rfind(b"\n") + 1 if b else len(text)
            text, tail = text[:cut], text[cut:]
            for m in NAME.finditer(text):
                names[m[1]] = re.sub(rb"\\([0-9A-F]{2})", lambda q: bytes([int(q[1], 16)]), m[2]).decode("utf-8", "replace")
            for m in INC.finditer(text):
                use[m[1]] = (int(m[2]) & (1 << 64) - 1, int(m[3]))
            if not b:
                break
    got.update((names[g], v) for g, v in use.items() if g in names)


def compiled(src, cmd, env, tree, work, regions):
    """name -> [hash, counters, regions] of every function clang gives counters in this file"""
    base = os.path.join(work, os.path.basename(src))
    pipe, cov = base + ".pipe", base + ".regions"
    if os.path.exists(pipe):
        os.remove(pipe)
    os.mkfifo(pipe)
    got = {}
    t = threading.Thread(target=read_hashes, args=(pipe, got))
    t.start()
    extra = ["-fcoverage-mapping", "-Xclang", "-dump-coverage-mapping"] if regions else []
    with open(cov, "w") as f:
        r = subprocess.run(cmd + COUNT + extra + ["-Xclang", "-disable-llvm-passes", "-S", "-emit-llvm", "-c", src, "-o", pipe],
                           stdout=f, stderr=subprocess.PIPE, text=True, cwd=tree, env=env)
    if r.returncode:   # (nothing opened the pipe, perhaps: let the reader go)
        try:
            os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
        raise RuntimeError("%s does not compile:\n%s" % (src, r.stderr[:1500]))
    t.join()
    os.remove(pipe)
    out = {n: [h, k, []] for n, (h, k) in got.items()}
    regs = None
    with open(cov) as f:
        for line in f:
            if line[0] != " ":
                regs = out[line.rstrip()[:-1]][2] if line.rstrip()[:-1] in out else None
            elif regs is not None:
                m = REGION.match(line.rstrip("\n"))
                if m:
                    regs.append((m[1] or "", int(m[2]), int(m[3]), int(m[4]), int(m[5]), int(m[6]), m[7], int(m[8] or 0)))
    os.remove(cov)
    return out


# ---- what each counter covers -----------------------------------------------------------------------------------------------------
TERM = re.compile(r"#(\d+)|([()+\-])")


def terms(e):
    """'((#0 - #1) + #2)' as ((0, 1), (1, -1), (2, 1))"""
    out, group, sign = [], [1], 1
    for m in TERM.finditer(e):
        if m[1] is not None:
            out.append((int(m[1]), sign))
            sign = group[-1]
        elif m[2] == "(":
            group.append(sign)
        elif m[2] == ")":
            group.pop()
            sign = group[-1]
        else:
            sign = group[-1] if m[2] == "+" else -group[-1]
    return tuple(out)


def value(ts, counts):
    return sum(counts[i] * s for i, s in ts)


def two(e):
    """a branch region's two expressions: taken, not taken"""
    depth = 0
    for i, ch in enumerate(e):
        depth += (ch == "(") - (ch == ")")
        if ch == "," and not depth:
            return e[:i], e[i + 2:]
    return e, "0"


LOCAL_X, LOCAL_F = re.compile(r"\bx(\d+)_\b"), re.compile(r"\bf([nzcv])_\b")
SPACE, TIGHT = re.compile(r"\s+"), re.compile(r"\s*([^\w\s])\s*")
MARK = re.compile(r"^\s*(L_\w+)\s*:|goto (L_[0-9a-f]\w+)|(?:c->x\[30\]|x30_) ?= ?0x(\w+?)ULL")
LEAVES = re.compile(r"(?:goto L_\w+|return);[ }]*$")
WORD = re.compile(r"\b([A-Za-z_]\w*)\s*\(")


def norm(t):
    """the text with the guest's registers and flags named one way (nx2/guest_locals.py keeps some in C locals)"""
    return SPACE.sub(" ", TIGHT.sub(r"\1", LOCAL_F.sub(r"c->\1", LOCAL_X.sub(r"c->x[\1]", t)))).strip()


def loose(sig):
    """a test's name without its operands: a call by its function, an expression with its numbers and registers taken out"""
    m = re.match(r"(\w\|!?\w+\()", sig)
    return m[1] if m else re.sub(r"\d+", "0", sig)


def piece(lines, a, b, c, d):
    if a == c:
        return lines[a - 1][b - 1:d - 1]
    return " ".join([lines[a - 1][b - 1:]] + lines[a:c - 1] + [lines[c - 1][:d - 1]])


def condition(lines, a, b, c, d):
    """a condition's text. Where a macro ends it, clang's region ends at the macro's name: its arguments are read too, so that a test is
    the same one whether its function is a function or a macro (nx2/fp_native.py HOST makes macros of many)"""
    t, rest = piece(lines, a, b, c, d), lines[c - 1][d - 1:]
    if rest[:1] == "(" and re.search(r"[A-Za-z_]\w*$", t):
        depth = 0
        for i, ch in enumerate(rest):
            depth += (ch == "(") - (ch == ")")
            if not depth:
                return t + rest[:i + 1]
    return t


def before(lines, a, b):
    """what a then-part follows: the condition in the parentheses that end just before it"""
    t = lines[a - 1][:b - 1].rstrip()
    if not t and a > 1:
        t = lines[a - 2].rstrip()
    if t.endswith("?"):
        t = t[:-1].rstrip()
    if not t.endswith(")"):
        return ""
    depth = 0
    for i in range(len(t) - 1, -1, -1):
        depth += (t[i] == ")") - (t[i] == "(")
        if not depth:
            return norm(t[i:])
    return ""


class Fn:
    """A function's counters: site[i] = (line, column, kind, signature, parent, own) for counter i. kind: L a label, C a case, D a do
    body, T / F a condition's true / false side, R another region. parent: the terms whose sum is how often the site is reached; own:
    the site's own counter is part of that sum (a loop). marks: [(key, line, column, terms)], calls: {name: {terms: times}}"""

    def __init__(self, name, hash_, n, regs, lines, lifted, callees=None):
        self.name, self.hash, self.n = name, hash_, n
        self.site, self.dead = [None] * n, set()
        self.marks, self.hops, self.calls = [], [], {}
        if not regs:
            return
        cache = {}

        def ts(e):
            r = cache.get(e)
            if r is None:
                r = cache[e] = terms(e)
            return r
        inside, first, part, side = {}, {}, {}, {}   # macro file -> its place in file 0; counter -> the region that has it
        for r in regs:
            k, f, a, b, c, d, e, x = r
            if k == "Expansion":
                inside[x] = inside.get(f, (a, b)) if f else (a, b)
            elif k == "Branch":
                yes, no = two(e)
                if yes[0] == "#":
                    side.setdefault(int(yes[1:]), ("T", r, ts(yes) + ts(no)))
                elif no[0] == "#":   # (a loop's two sides are both counters: the false one is that of the code around it)
                    side.setdefault(int(no[1:]), ("F", r, ts(yes) + ts(no)))
            elif e[0] == "#":
                first.setdefault(int(e[1:]), r)
            elif "+" in e:
                for i, _ in ts(e):
                    part.setdefault(i, r)

        def macro(f, b):
            line, col = inside[f]
            m = re.match(r"\w+", lines[line - 1][col - 1:])
            return line, col, "!%s:%d" % (m[0] if m else "", b)
        raw = [None] * n
        for i in range(1, n):
            r = first.get(i)
            if i in side and not (r and not r[1] and r[0] == "" and re.match(r"(L_\w+|case [^:]*|default)\s*:", lines[r[2] - 1][r[3] - 1:])):
                s, (_, f, a, b, c, d, _, _), both = side[i]
                if f:
                    line, col, sig = macro(f, b)
                else:
                    line, col, sig = a, b, "|" + norm(condition(lines, a, b, c, d))
                raw[i] = (line, col, s, s + sig, both)
            elif i in first or i in part:
                k, f, a, b, c, d, _, _ = first.get(i) or part[i]
                kind = "R" if i in first else "D"
                if f:
                    line, col, sig = macro(f, b)
                    raw[i] = (line, col, kind, kind + sig, None)
                    continue
                t = lines[a - 1][b - 1:]
                label, case = re.match(r"(L_\w+)\s*:", t), re.match(r"(case [^:]*|default)\s*:", t)
                if label:
                    raw[i] = (a, b, "L", label[1], None)
                elif case:
                    raw[i] = (a, b, "C", case[1], None)
                else:
                    raw[i] = (a, b, kind, kind + "|" + (before(lines, a, b) or norm(t)[:24]), None)
        body = next((r for r in regs if not r[0] and r[1] == 0), regs[0])
        spots = []
        for line in range(body[2], body[4] + 1):
            t = lines[line - 1]
            if lifted:
                if "L_" in t or "30" in t:
                    for m in MARK.finditer(t):
                        if m[1]:
                            self.marks.append(["L" + m[1], line, m.start(1) + 1, None])
                        elif (m[2] or "").startswith("L_ff"):
                            self.hops.append([m[2], line, m.start() + 1, None])
                        else:
                            self.marks.append(["J" + m[2] if m[2] else "R" + m[3], line, m.start() + 1, None])
            elif t.strip():   # (any other source: the lines themselves are the marks)
                self.marks.append(["=" + norm(t), line, 1, None])
            if callees is not None:
                spots += [(line, m.start() + 1, m[1]) for m in WORD.finditer(t) if m[1] in callees]
        self.regions_at(regs, raw, spots, ts)
        gap = {(r[4], r[5]): r[6] for r in regs if r[0] == "Gap" and r[1] == 0}
        for i, s in enumerate(raw):
            if not s:
                continue
            line, col, kind, sig, both = s
            if kind == "L":
                up = line - 1
                while up > body[2] and not lines[up - 1].strip():
                    up -= 1
                if LEAVES.search(lines[up - 1]) and not re.search(r"\bif ?\(", lines[up - 1]):
                    self.dead.add(i)   # (nothing falls into it: a jump or a return stands before)
                above = re.match(r"\s*(L_\w+)\s*:;[ }]*$", lines[up - 1])
                parent = ts(gap[(line, col)]) if (line, col) in gap else self.around[i]
                if above:   # (one label under another: what reaches the first falls into the second)
                    parent = tuple((j, 1) for j, q in enumerate(raw) if q and q[2] == "L" and q[3] == above[1])
            else:
                parent = both if both is not None else self.around[i]
            own = sum(c for x, c in parent if x == i)
            self.site[i] = (line, col, kind, sig, tuple(t for t in parent if t[0] != i), own > 0)
        del self.around

    def regions_at(self, regs, raw, spots, ts):
        """The expression of the innermost region at each mark, each call and around each site (the site's own region left out)"""
        code = sorted((r[2], r[3], -r[4], -r[5], r[6]) for r in regs if not r[0] and r[1] == 0)
        ask = [(m[1], m[2], 0, i) for i, m in enumerate(self.marks)] + [(s[0], s[1], 1, i) for i, s in enumerate(raw) if s] + \
            [(s[0], s[1], 2, i) for i, s in enumerate(spots)] + [(h[1], h[2], 3, i) for i, h in enumerate(self.hops)]
        ask.sort()
        self.around, open_, j = [()] * self.n, [], 0
        for line, col, what, i in ask:
            while j < len(code) and code[j][:2] <= (line, col):
                r = code[j]
                j += 1
                while open_ and (-open_[-1][2], -open_[-1][3]) <= r[:2]:
                    open_.pop()
                open_.append(r)
            while open_ and (-open_[-1][2], -open_[-1][3]) <= (line, col):
                open_.pop()
            if what == 1:
                for r in reversed(open_):
                    if all(x != i for x, _ in ts(r[4])):
                        self.around[i] = ts(r[4])
                        break
                continue
            e = ts(open_[-1][4]) if open_ else ()
            if what != 2:
                (self.marks if what == 0 else self.hops)[i][3] = e
            else:
                d = self.calls.setdefault(spots[i][2], collections.Counter())
                d[e] += 1

    def reached(self, i, counts):
        """how often site i was reached"""
        s = self.site[i]
        return value(s[4], counts) + (counts[i] if s[5] else 0)

    def balance(self, counts):
        """(label, what comes in, its count) of each guest label"""
        come = collections.Counter()
        for key, _, _, e in self.marks:
            if key[0] == "J":
                come[key[1:]] += value(e, counts)
        return [(s[3], come[s[3]] + (0 if i in self.dead else value(s[4], counts)), counts[i])
                for i, s in enumerate(self.site) if s and s[2] == "L" and not s[3].startswith("L_ff")]


# ---- one tree ---------------------------------------------------------------------------------------------------------------------
_job = None


def _one(i):
    keep, env, tree, work, regions, renderer = _job
    src, cmd = keep[i]
    try:
        got = compiled(src, cmd, env, tree, work, regions)
    except RuntimeError as e:
        return os.path.basename(src), str(e)
    if not regions:
        return os.path.basename(src), {n: Fn(n, h, k, None, None, False) for n, (h, k, _) in got.items()}
    texts = {}

    def lines_of(p):
        if p not in texts:
            with open(p, encoding="utf-8", errors="replace") as f:
                texts[p] = f.read().split("\n")
        return texts[p]
    # (a function's regions do not say which file they are in: its own source, or the header that has its name there)
    dirs = [c[2:] for c in cmd if c.startswith("-I")]
    near = [src] + [os.path.join(d, f) for d in (dirs if not renderer else [os.path.dirname(src)]) if os.path.isdir(d)
                    for f in sorted(os.listdir(d)) if f.endswith(".h")]
    short = {n: re.sub(r"^.*[:;]", "", n) for n in got}
    callees = None if renderer else {s for s in short.values() if not LIFTED.match(s)}
    out = {}
    for n, (h, k, regs) in got.items():
        lifted = bool(LIFTED.match(n))
        lines = None
        if regs:
            at, col = regs[0][2:4]
            last = max(r[4] for r in regs if not r[1])
            names = names_in(short[n])[:2] if renderer else [short[n]]
            for p in ([src] if lifted else near):
                t = lines_of(p)
                if lifted or (last <= len(t) and t[at - 1][col - 1:col] == "{" and
                              any(re.search(r"\b%s\b" % re.escape(w), " ".join(t[max(0, at - 4):at])) for w in names)):
                    lines = t
                    break
        out[n] = Fn(n, h, k, regs if lines else None, lines, lifted, callees)
    return os.path.basename(src), out


def names_in(mangled):
    """the plain names an Itanium-mangled one holds, the last first"""
    out, i = [], 0
    while i < len(mangled):
        m = re.compile(r"\d+").match(mangled, i)
        if not m:
            i += 1
            continue
        n, j = int(m[0]), m.end()
        w = mangled[j:j + n]
        if len(w) == n and re.match(r"[A-Za-z_]\w*$", w) and w not in ("std", "__1", "mkwvk"):
            out.append(w)
            i = j + n
        else:
            i = j
    return out[::-1]


def written(keep):
    """when each source was last written, and its size (None: not there just now)"""
    out = []
    for src, _ in keep:
        try:
            st = os.stat(src)
            out.append((st.st_mtime_ns, st.st_size, st.st_ino))
        except OSError:
            out.append(None)
    return out


def tree_of(tree, work, jobs, profile, regions=True, renderer=False, recorded=False):
    """file -> {name: Fn}"""
    global _job
    tree = os.path.realpath(tree)
    keep, env = jobs_of(tree, work, renderer, profile, recorded)
    _job = (keep, env, tree, work, regions, renderer)
    order = sorted(range(len(keep)), key=lambda i: -os.path.getsize(keep[i][0]))
    was = written(keep)
    with multiprocessing.get_context("fork").Pool(min(jobs, len(keep))) as pool:
        got = dict(pool.imap_unordered(_one, order, chunksize=1))
    if written(keep) != was:   # (clang and this read the text one after the other: places from one, words from the other)
        sys.exit("pgo_carry: %s was written while it was read (is a translation running?): run this again when it is done" % tree)
    bad = [v for v in got.values() if isinstance(v, str)]
    if bad:
        sys.exit("pgo_carry: " + bad[0])
    return got


# ---- a profile --------------------------------------------------------------------------------------------------------------------
def read_profile(path):
    """[(name, hash, counts)]"""
    text = subprocess.run([tool("llvm-profdata"), "merge", "-text", path, "-o", "-"], capture_output=True, text=True)
    if text.returncode:
        sys.exit("pgo_carry: %s: %s" % (path, text.stderr[:300]))
    lines, out, i = text.stdout.split("\n"), [], 0
    while i < len(lines):
        if not lines[i] or lines[i][0] == ":":
            i += 1
            continue
        if lines[i + 1] != "# Func Hash:" or lines[i + 3] != "# Num Counters:" or lines[i + 5] != "# Counter Values:":
            sys.exit("pgo_carry: %s holds more than counters (line %d)" % (path, i + 1))
        n = int(lines[i + 4])
        out.append((lines[i], int(lines[i + 2]), [int(x) for x in lines[i + 6:i + 6 + n]]))
        i += 6 + n
    return out


def write_profile(records, path, work):
    text = os.path.join(work, "carried.proftext")
    with open(text, "w") as f:
        for n, h, c in records:
            f.write("%s\n# Func Hash:\n%d\n# Num Counters:\n%d\n# Counter Values:\n%s\n\n" % (n, h, len(c), "\n".join(map(str, c))))
    subprocess.run([tool("llvm-profdata"), "merge", text, "-o", path], check=True)
    os.remove(text)


# ---- the carrying -----------------------------------------------------------------------------------------------------------------
def pairs(a, b):
    """(i, j) of an in-order match of two lists of keys"""
    n, x, y, end = 0, len(a), len(b), []
    while n < x and n < y and a[n] == b[n]:
        n += 1
    while x > n and y > n and a[x - 1] == b[y - 1]:
        x, y = x - 1, y - 1
        end.append((x, y))
    out = [(i, i) for i in range(n)]
    if x > n and y > n:
        for u, v, s in difflib.SequenceMatcher(None, a[n:x], b[n:y], autojunk=False).get_matching_blocks():
            out += [(n + u + i, n + v + i) for i in range(s)]
    return out + end[::-1]


# One test under two names: (pattern, name, this one's other side counts?). The compares answered at once before, too
SAME = ((re.compile(r"T\|!a64_fcmp(32|64)\("), "quick compare", True), (re.compile(r"T\|_fk$"), "quick compare", False))


def key_of(sig):
    for pat, name, _ in SAME:
        if pat.match(sig):
            return name
    return sig


def other_side(sig):
    return any(o for pat, _, o in SAME if pat.match(sig))


# Tests the old text did not have, by their signature: (pattern, the known test it stands for, that one's other side?, why)
GUESS = (
    (re.compile(r"T\|!RECOMP_FPX_OPEN\("), "T|!a64_vfcmp(", False, "floats run natively unless the game asks for traps"),
    (re.compile(r"T\|(?:!a64_vx_none|__builtin_isunordered)\("), "T|!a64_vfcmp(", False, "inside those forms: the same fall-back"),
    (re.compile(r"T\|_fk$"), "T|!a64_fcmp32(", True, "the one-instruction compare answers unless the old quick compare would not have"),
    (re.compile(r"T\|!a64_(?:vfpx|ff)_\w+\("), "T|!a64_vfcmp(", False, "a vector form falls back to its lanes as often as the old vector compare did"),
)


ROUNDS = re.compile(r"T\|_\w+<(\d+)$")


class Shares:
    """How often a test went the way its counter counts, by its signature: over all functions, and without its operands"""

    def __init__(self):
        self.by = collections.defaultdict(lambda: [0, 0])

    def add(self, f, counts):
        for i in range(1, f.n):
            s = f.site[i]
            if s and s[2] != "L":
                a, b = counts[i], f.reached(i, counts)
                if b > 0:
                    for key in (s[3], loose(s[3])):
                        t = self.by[key]
                        t[0] += a
                        t[1] += b

    def get(self, key):
        t = self.by.get(key)
        return t[0] / t[1] if t and t[1] else None


def carry(o, f, old, shares, own=None):
    """(counts, ways) for Fn f, from Fn o with its recorded counts"""
    m = pairs([k[0] for k in o.marks], [k[0] for k in f.marks])

    def groups(fn, marks):
        at, out = [(fn.marks[i][1], fn.marks[i][2]) for i in marks], [[] for _ in range(len(marks) + 1)]
        for i, s in enumerate(fn.site):
            if s and s[2] != "L":
                out[bisect.bisect_right(at, (s[0], s[1]))].append(i)
        return out
    src = [None] * f.n
    for a, b in zip(groups(o, [x for x, _ in m]), groups(f, [y for _, y in m])):
        for x, y in pairs([key_of(o.site[i][3]) for i in a], [key_of(f.site[i][3]) for i in b]):
            src[b[y]] = a[x]
    labels = {s[3]: old[i] for i, s in enumerate(o.site) if s and s[2] == "L"}
    fixed = {0: old[0]}
    for i, s in enumerate(f.site):
        if s and s[2] == "L" and s[3] in labels:
            fixed[i] = labels[s[3]]
    for x, y in m:
        e = f.marks[y][3]
        if f.marks[y][0][0] == "J" and len(e) == 1 and e[0][1] == 1 and f.site[e[0][0]] and f.site[e[0][0]][2] != "L":
            fixed[e[0][0]] = max(0, value(o.marks[x][3], old))
    if own is None:
        own = Shares()
        own.add(o, old)
    new = [0 if x is None else old[x] for x in src]   # (where the rounds below start: a loop left only by a return has no other hold)
    how, share = ["block"] * f.n, [None] * f.n
    for i, s in enumerate(f.site):
        if i in fixed:
            new[i] = fixed[i]
        elif not s:
            how[i] = "none"      # (code clang found unreachable)
        elif s[2] == "L":
            how[i] = "sum"       # (a label the translator made: what falls into it and what jumps to it)
        elif src[i] is not None:
            how[i] = "form"
            r = o.reached(src[i], old)
            c = r - old[src[i]] if other_side(o.site[src[i]][3]) != other_side(s[3]) else old[src[i]]
            share[i] = (max(0, c), r) if r > 0 else None
        if i not in fixed and s and s[2] != "L" and share[i] is None:
            way, rounds = "learned", ROUNDS.match(s[3]) if s[5] else None
            r = int(rounds[1]) / (int(rounds[1]) + 1) if rounds else own.get(s[3])   # (a loop of so many rounds; or as here)
            if r is None:
                r = shares.get(s[3])
            if r is None:
                r = own.get(loose(s[3]))
            if r is None:
                r = shares.get(loose(s[3]))
            if s[2] == "D" and "!" in s[3]:
                way, r = "none", 0.0   # (a do body's counter counts its repeats: a macro's while (0) has none)
            if r is None:
                way = "guess"
                for pat, known, other, _ in GUESS:
                    if pat.match(s[3]) and shares.get(known) is not None:
                        r = 1 - shares.get(known) if other else shares.get(known)
                        break
                else:
                    r = 0.99 if "expect" in s[3] and s[3].rstrip(" )").endswith("1") else 0.01 if "expect" in s[3] else 0.5
            share[i], how[i] = (r, 1), way if how[i] != "form" else "unseen"   # (unseen: the same test, never reached when counted)
    into = collections.defaultdict(list)
    for key, _, _, e in f.hops + [[k[1:], a, b, e] for k, a, b, e in f.marks if k[0] == "J"]:
        into[key].append(e)
    for _ in range(40):   # (a share is of the times its test is reached, which other counters say: the outer ones come first)
        was = list(new)
        for i, s in enumerate(f.site):
            if i in fixed or not s:
                continue
            if how[i] == "sum":
                new[i] = max(0, sum(value(e, new) for e in into[s[3]]) + (0 if i in f.dead else value(s[4], new)))
                continue
            a, b = share[i]
            p = value(s[4], new)
            if src[i] is not None and p == value(o.site[src[i]][4], old) and other_side(o.site[src[i]][3]) == other_side(s[3]):
                new[i] = old[src[i]]   # (reached as often as before: the count itself)
                continue
            p = max(0, p)
            if s[5]:    # (a loop: its own rounds are among the times it is reached)
                a, b = a, max(b - a, 0)
                p = p if b > 0 else 0
            new[i] = a * p // b if b > 0 and isinstance(a, int) and isinstance(b, int) else int(round(a / b * p)) if b > 0 else 0
        if new == was:
            break
    return new, how


def short_of(name):
    return re.sub(r"^.*?[:;]", "", name)


def entries(tree, lifted, body):
    """chunk -> {short name: how often it is entered}, from the calls in the text: the lifted functions' (lifted: name -> counts), then
    those of the small functions themselves (body(short, Fn): the counts of one entry), callers first"""
    out = {}
    for chunk, fns in tree.items():
        mine = {short_of(n): f for n, f in fns.items() if n.startswith("code_hot")}
        enter, order, seen = collections.Counter(), [], set()
        for n, f in fns.items():
            if n in lifted:
                for callee, at in f.calls.items():
                    enter[callee] += sum(max(0, value(e, lifted[n])) * k for e, k in at.items())

        def visit(short):
            if short in mine and short not in seen:
                seen.add(short)
                for callee in mine[short].calls:
                    visit(callee)
                order.append(short)
        for short in sorted(mine):
            visit(short)
        for short in reversed(order):
            for callee, at in mine[short].calls.items():
                if callee != short:
                    enter[callee] += int(enter[short] * sum(max(0, value(e, body(short, mine[short]))) * k for e, k in at.items()))
        out[chunk] = enter
    return out


def helpers(old_tree, new_tree, records, old_lifted, new_lifted, shares):
    """[(name, hash, counts)] and [ways] of the small functions the hot chunks inline (code_hot_0.c:recomp_load64, ...). Each chunk has
    its own copy with its own counts, and the chunks are dealt out anew with every translation. So a copy's inside is that of the old
    copies together, and its entry is counted from the new text's calls, corrected by what the same count of the old text's calls gives
    against the recorded entries (calls inside macros are not seen, so some are short)"""
    rec = {n: (h, c) for n, h, c in records}
    was = collections.defaultdict(dict)   # short name -> shape -> the old copies' counts together
    for n, (h, c) in rec.items():
        if n.startswith("code_hot"):
            t = was[short_of(n)].get((h, len(c)))
            was[short_of(n)][h, len(c)] = [a + b for a, b in zip(t, c)] if t else c
    old_fn = {}
    for fns in old_tree.values():
        for n, f in fns.items():
            if n.startswith("code_hot") and any(f.site):
                old_fn.setdefault(short_of(n), f)
    empty, one, parts = Fn("", 0, 1, None, None, False), 1 << 20, {}

    def inside(short, f):
        """(the counts of one entry, their ways)"""
        key = (short, f.hash, f.n)
        if key not in parts:
            shapes, o = was.get(short, {}), old_fn.get(short)
            c, how = shapes.get((f.hash, f.n)), ["block"] * f.n
            if c is None and o and (o.hash, o.n) in shapes:
                c, how = carry(o, f, shapes[o.hash, o.n], shares)
            if c is None or c[0] <= 0:   # (new, or never entered when it was counted)
                c, how = carry(empty, f, [one], shares)
                how[0] = "calls"
            parts[key] = ([x / max(1, c[0]) for x in c], how)
        return parts[key]
    before_, now = (entries(t, lifted, lambda s, f: inside(s, f)[0]) for t, lifted in ((old_tree, old_lifted), (new_tree, new_lifted)))
    counted = {s: sum(c[0] for c in shapes.values()) for s, shapes in was.items()}
    guessed = collections.Counter()
    for enter in before_.values():
        guessed.update(enter)
    weight = {chunk: sum(sum(new_lifted.get(n, ())) for n in fns) for chunk, fns in new_tree.items()}
    whole = sum(weight.values()) or 1
    out, ways = [], []
    for chunk, fns in sorted(new_tree.items()):
        lifted = {n: f.hash for n, f in fns.items() if LIFTED.match(n)}
        same = lifted == {n: f.hash for n, f in old_tree.get(chunk, {}).items() if LIFTED.match(n)}
        for n, f in sorted(fns.items()):
            if not n.startswith("code_hot"):
                continue
            s = short_of(n)
            if same and n in rec and (f.hash, f.n) == (rec[n][0], len(rec[n][1])):   # (the chunk is what it was)
                out.append((n, f.hash, rec[n][1]))
                ways.append(["block"] * f.n)
                continue
            rel, how = inside(s, f)
            if s in counted and guessed[s] > counted[s] / 100:
                enter = now[chunk][s] * counted[s] / guessed[s]
            elif s in counted:
                enter = counted[s] * weight[chunk] / whole
            else:
                enter = now[chunk][s]
            out.append((n, f.hash, [int(enter * x) for x in rel]))
            ways.append(how)
    return out, ways


# ---- what is said about it --------------------------------------------------------------------------------------------------------
def fits(tree, records, what):
    """Prints how much of a tree's code a profile fits; returns the share of the counted work, in percent"""
    have = collections.defaultdict(list)
    for n, h, c in records:
        have[n].append((h, len(c), sum(c)))
    mine = {}
    for fns in tree.values():
        for n, f in fns.items():
            if what == "game" and not LIFTED.match(n):
                continue
            mine[n] = mine.get(n) or any((h, k) == (f.hash, f.n) for h, k, _ in have.get(n, ()))
    total = sum(w for n in mine for _, _, w in have.get(n, ()))
    good = sum(w for n, ok in mine.items() if ok for _, _, w in have[n])
    known = [n for n in mine if n in have]
    hot = sorted(known, key=lambda n: -max(w for _, _, w in have[n]))
    share = 100 * good / total if total else 0.0
    say("%s: the profile fits %d of %d functions, %.1f %% of the counted work; of the hottest 10 / 50 / 100: %d / %d / %d" % (
        "the game's hot functions" if what == "game" else "the renderer", sum(mine.values()), len(mine), share,
        *(sum(bool(mine[n]) for n in hot[:k]) for k in (10, 50, 100))))
    if len(known) < len(mine) and what == "game":
        say("  %d functions are not in the profile at all" % (len(mine) - len(known)))
    return share


def off_balance(f, counts):
    """(counts that miss, counts) over the guest labels: what comes into a block against its own count"""
    b = f.balance(counts)
    return sum(abs(x - y) for _, x, y in b), sum(y for _, _, y in b)


WAYS = (("block", "the guest's own block, jump or entry"), ("form", "the same test in the same block"), ("sum", "a translator's label, from its jumps"),
        ("unseen", "the same test, never reached when it was counted"), ("learned", "the share the same test has elsewhere"),
        ("guess", "a stated guess"), ("none", "unreachable code, and the macros' while (0)"), ("calls", "a new helper's entry, from its calls"))


class Tally:
    def __init__(self):
        self.n, self.reached, self.work = collections.Counter(), collections.Counter(), collections.Counter()

    def add(self, f, counts, how):
        for i, w in enumerate(how):
            self.n[w] += 1
            self.work[w] += counts[i]
            self.reached[w] += counts[i] if i == 0 or not f.site[i] or f.site[i][2] == "L" else max(0, f.reached(i, counts))

    def show(self, what):
        n, r, w = (sum(t.values()) or 1 for t in (self.n, self.reached, self.work))
        say("%s: %d counters" % (what, n))
        for k, text in WAYS:
            if self.n[k]:
                print("    %-8s %-50s %7d  %6.2f %% of the counters  %6.2f %% by how often reached  %6.2f %% of the counts" % (
                    k, text, self.n[k], 100 * self.n[k] / n, 100 * self.reached[k] / r, 100 * self.work[k] / w))


def carry_game(old_tree, new_tree, records, by_place=False):
    """The game's records for the new tree: the lifted functions and the helpers they inline"""
    rec = {n: (h, c) for n, h, c in records}
    old = {n: f for fns in old_tree.values() for n, f in fns.items() if LIFTED.match(n)}
    new = {n: f for fns in new_tree.values() for n, f in fns.items() if LIFTED.match(n)}
    usable = {n for n, f in old.items() if n in rec and rec[n][0] == f.hash and len(rec[n][1]) == f.n}
    say("the old text: the profile fits %d of its %d hot functions" % (len(usable), len(old)))
    shares = Shares()
    for n in usable:
        shares.add(old[n], rec[n][1])
    out, tally, same, lost, off = {}, Tally(), 0, [], []
    for n, f in sorted(new.items()):
        if n in rec and (f.hash, f.n) == (rec[n][0], len(rec[n][1])) and not (by_place and n in usable):
            out[n], how, same = rec[n][1], ["block"] * f.n, same + 1
        elif n in usable:
            out[n], how = carry(old[n], f, rec[n][1], shares)
        else:
            lost.append(n)
            continue
        tally.add(f, out[n], how)
        if n in usable:
            a, b = off_balance(old[n], rec[n][1]), off_balance(f, out[n])
            off.append((n, a, b))
    say("the new text: %d functions: %d the same as before, %d carried by place, %d without counts%s" % (
        len(new), same, len(out) - same, len(lost), (" (" + ", ".join(lost[:6]) + ")") if lost else ""))
    tally.show("the lifted functions")
    was, now = (100 * sum(x[k][0] for x in off) / max(1, sum(x[k][1] for x in off)) for k in (1, 2))
    worse = [n for n, a, b in off if b[0] > a[0] + 0.001 * b[1] + 1000]
    say("what comes into the guest's blocks against their own counts: %.2f %% apart in the old text, %.2f %% in the new; worse in %d functions%s" % (
        was, now, len(worse), (": " + ", ".join(worse[:6])) if worse else ""))
    if now > was + 0.5:
        say("WARNING: the new counts do not add up as well as the old ones did: do not use this before you know why")
    result = [(n, new[n].hash, c) for n, c in out.items()]
    small, ways = helpers(old_tree, new_tree, records, {n: rec[n][1] for n in usable}, out, shares)
    tally, by = Tally(), {n: f for fns in new_tree.values() for n, f in fns.items()}
    for (n, _, c), how in zip(small, ways):
        tally.add(by[n], c, how)
    tally.show("the small functions they inline")
    return result + small


def carry_renderer(old_tree, new_tree, records, by_place=False):
    """The renderer's records that no longer fit: the lines of the two sources, matched in order, are the block marks"""
    have = collections.defaultdict(list)
    for n, h, c in records:
        have[n].append((h, c))
    old = {n: f for fns in old_tree.values() for n, f in fns.items() if f.marks}
    shares, usable = Shares(), {}
    for n, f in old.items():
        c = next((c for h, c in have.get(n, ()) if h == f.hash and len(c) == f.n), None)
        if c:
            usable[n] = c
            shares.add(f, c)
    out, tally, seen = [], Tally(), set()
    for fns in new_tree.values():
        for n, f in fns.items():
            fit = any(h == f.hash and len(c) == f.n for h, c in have.get(n, ()))
            if n in seen or n not in usable or not f.marks or (fit and not by_place):
                continue
            seen.add(n)
            c, how = carry(old[n], f, usable[n], shares)
            out.append((n, f.hash, c))
            tally.add(f, c, how)
    say("the renderer: %d functions carried by their lines" % len(out))
    tally.show("those")
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--tree", default=ROOT, help="the tree to be built (this one)")
    p.add_argument("--profile", help="the recorded profile (the tree's ps5/profiles/vk.profdata)")
    p.add_argument("--old", help="the tree whose text the profile was recorded with")
    p.add_argument("--out", help="the carried profile to write")
    p.add_argument("--check", action="store_true", help="only say how much of the tree the profile fits")
    p.add_argument("--at-least", type=float, default=0, help="with --check: end with 1 below this share of the counted work, in percent")
    p.add_argument("--renderer", action="store_true", help="the renderer's own files too")
    p.add_argument("--no-game", action="store_true", help="leave the game's hot functions as they are")
    p.add_argument("--by-place", action="store_true", help="carry unchanged functions by place too (the tool's own proof)")
    p.add_argument("--jobs", type=int, default=max(1, min(8, (os.cpu_count() or 2) - 2)))
    a = p.parse_args()
    if not a.check and not (a.old and a.out):
        p.error("--check, or --old and --out")
    a.profile = a.profile or os.path.join(a.tree, "ps5", "profiles", "vk.profdata")
    records = read_profile(a.profile)
    kinds = ([] if a.no_game else ["game"]) + (["renderer"] if a.renderer else [])
    with tempfile.TemporaryDirectory(prefix="pgo_carry.") as work:
        low, done, gone = 100.0, [], set()
        for kind in kinds:
            new = tree_of(a.tree, os.path.join(work, "new"), a.jobs, a.profile, not a.check, kind == "renderer")
            low = min(low, fits(new, records, kind))
            if a.check:
                continue
            old = tree_of(a.old, os.path.join(work, "old"), a.jobs, a.profile, True, kind == "renderer", True)
            got = (carry_game if kind == "game" else carry_renderer)(old, new, records, a.by_place)
            if kind == "game":   # (the old copies of the small functions go: every chunk of the new text has its own again)
                gone |= {n for n, _, _ in records if LIFTED.match(n) or n.startswith("code_hot")}
            names = {n for n, _, _ in got}
            done += got
            gone |= names
            say("after:")
            fits(new, [r for r in records if r[0] not in gone] + done, kind)
        if a.check:
            if low < a.at_least:
                say("WARNING: under %.0f %%: the code changed since the profile was recorded or carried over (docs/building.md)" % a.at_least)
                return 1
            return 0
        write_profile([r for r in records if r[0] not in gone] + done, a.out, work)
        say("written: %s, %d bytes" % (a.out, os.path.getsize(a.out)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
