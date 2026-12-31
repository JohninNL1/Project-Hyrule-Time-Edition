"""On PS5 a draw state the prepared package lacks a full pipeline for keeps its linked pipeline; it never ends the title.

401b661 + the twin repair exited in gameplay: "prepared driver cache rejected program 4e895b261802d394 variant
68c170f2f90117c0: prepared shader recipe is not a cache hit". The draw had a pipeline linked from the program's
prepared libraries; the worker's full build for that new state then asked the package with compilation allowed,
which the prepared path treats as fatal. Play's builds (the worker's full build, a cold library's build, the quick
build) are asked of the package only.
"""
from pathlib import Path
import re
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
draw = (ROOT / 'gpu/vk/vk_draw.cpp').read_text()
failures = []


def block(text, start):
    at = text.index(start)
    depth, i = 0, text.index('{', at)
    while True:
        depth += {'{': 1, '}': -1}.get(text[i], 0)
        i += 1
        if depth == 0:
            return text[at:i]


def check(condition, message):
    if not condition:
        failures.append(message)


helper = block(draw, 'VkPipeline play_build(')
prospero = helper[helper.index('#if defined(__PROSPERO__) && !defined(HYRULE_OFFLINE_DRIVER)'):helper.index('#else')]
check('build_graphics(p, s, at, topo, part, &not_held)' in prospero, 'PS5 play builds must ask without compiling (cold pointer)')
check('return build_graphics(p, s, at, topo, part);' in helper[helper.index('#else'):], 'other platforms keep their builds')

check('full = play_build(*job->p, job->s, job->at, job->topo);' in draw, "the worker's full build must use play_build")
check('full = build_graphics(' not in draw, "the worker's full build must not compile on PS5")
check('play_build(p, s, at, topo, part)' in block(draw, 'void gpl_build_cold('), 'a cold library build must use play_build')
quick = block(draw, 'bool quick_pipeline(')
check(re.search(r'quick_pipe::Raise quick\(quick_build\);\s*const VkPipeline pl = play_build\(p, s, at, topo\);', quick),
      'the quick build must use play_build')
# A failed full build keeps the linked pipeline the draw already has.
check('} else if (job->e->pipeline.load(std::memory_order_acquire)) {' in draw, 'a linked pipeline must survive a missing full build')

# Several recent prepared records per thread, each still read through the digest-checked catalog.
lease = block(draw, 'VkPipelineCache prepared_start_cache()')
check('std::array<Lease,16>' in lease and 'prepared_driver_catalog.read(' in lease, 'prepared records must be kept per thread')

# The stamped pipeline recipe and translator stay unchanged by these play-path changes.
recipe = runpy.run_path(str(ROOT / 'nx2/driver_recipe.py'))['stamp'](ROOT)
check(recipe == '40b4c3943f4b2d82d4f4455c943ebca6922e9f138feeff001bb4ef70ccc8809a', 'driver recipe stamp changed: ' + recipe)

if failures:
    print('\n'.join('FAIL: ' + f for f in failures))
    sys.exit(1)
print('PASS: play builds ask the prepared package only; a missing full pipeline keeps the linked one')
