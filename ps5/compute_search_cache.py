"""Append genuine, cold-verified compute search twins to a sealed PS5 shader package.

The PS5 runtime asks for a program's bound-buffer search twin (variant ^ TWIN) whenever the global page table
does not cover a dispatch's live buffers (gpu/vk/vk_draw.cpp global_table_program). The seed producer made
twins for graphics programs only, and package b112 exited on PS5 when compute key 5b9ba94d1c822e80 needed one.

This composer translates the twin of every reachable compute base (gpu/vk/global_table_eligibility.h) with
gpu/compute_search_twins.cpp. Each base is translated again first and must reproduce its stored record byte
for byte. The twins are compiled by the pinned driver frontend and ICD, verified in a separate cold process,
appended to the sealed base, and the package is sealed again with the schema 2 selection coverage proof.

The base's own records, driver products and any strict-binding layer are kept byte for byte as the prefix of
each appended file. That prefix is verified against the base completion embedded in compute-search-proof.json.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STRICT = runpy.run_path(str(ROOT / 'ps5/strict_binding_cache.py'))
MERGE = STRICT['MERGE']
BANK, INDEX, PACK, CATALOG, KNOWN = STRICT['BANK'], STRICT['INDEX'], STRICT['PACK'], STRICT['CATALOG'], STRICT['KNOWN']
META, META_INDEX = 'hyrule_programs.meta.bin', 'hyrule_programs.meta.idx'
PROOF = 'compute-search-proof.json'
MARKER = 'compute_search_composition'
POLICY = 'compute-search-twins-v1'
TWIN = STRICT['TWIN']
PROGRAM_ROW = STRICT['PROGRAM_ROW']
DRIVER_ROW = STRICT['DRIVER_ROW']
PACK_HEADER = 40
require, digest, file_record, run = STRICT['require'], STRICT['digest'], STRICT['file_record'], STRICT['run']
catalog_rows, catalog_bytes, write_json = STRICT['catalog_rows'], STRICT['catalog_bytes'], STRICT['write_json']


def program_rows(index, stamp):
    data = Path(index).read_bytes()
    require(data[:16] == struct.pack('<IIQ', 0x58495048, 1, stamp) and (len(data) - 16) % 20 == 0, 'invalid program index')
    return list(PROGRAM_ROW.iter_unpack(data[16:]))


def generate(tool, base, work, env, seed, parts, *, fresh=True):
    """Run every part of the twin preparer in parallel; each part writes its own bank.

    fresh: the base must have no compute twins yet (a sealed package being repaired)."""
    roots, procs = [], []
    for part in range(parts):
        root = work / f'part-{part}'
        root.mkdir()
        (root / 'hyrule_shaders.bin').symlink_to(seed)
        log = (root / 'twins.log').open('w')
        procs.append((subprocess.Popen([str(tool), str(root), str(base), str(part), str(parts)], env=env,
                                       stdout=subprocess.PIPE, stderr=log, text=True), log))
        roots.append(root)
    reports = []
    for (proc, log), root in zip(procs, roots):
        out, _ = proc.communicate()
        log.close()
        lines = [line for line in out.splitlines() if line.startswith('{')]
        require(proc.returncode == 0 and lines, f'compute twin part failed ({proc.returncode}); inspect {root}/twins.log')
        report = json.loads(lines[-1])
        require(report['failed'] == 0 and (report['present'] == 0 or not fresh) and
                report['made'] + report['present'] == report['eligible'], 'compute twin part is incomplete')
        reports.append(report)
    return roots, reports


def merged_delta(roots, stamp, destination):
    """One delta bank in (key, variant) order, independent of how the work was split."""
    found = {}
    for root in roots:
        cache = root / 'cache'
        keys = {key for key, _, _ in program_rows(cache / INDEX, stamp)}
        for ident, location in STRICT['locations'](cache / BANK, cache / INDEX, stamp, keys, all_rows=True).items():
            require(ident not in found, 'duplicate compute twin across parts')
            found[ident] = (cache / BANK, location)
    order = sorted(found)
    destination.mkdir()
    with (destination / BANK).open('wb') as bank, (destination / INDEX).open('wb') as index:
        header = struct.pack('<IIQ', 0x32505348, 0, stamp)
        bank.write(header)
        index.write(struct.pack('<IIQ', 0x58495048, 1, stamp))
        for ident in order:
            path, (at, size, kind) = found[ident]
            with path.open('rb') as source:
                source.seek(at - 20)
                head = source.read(20)
                require(head == PROGRAM_ROW.pack(ident[0], size, kind), 'twin record head differs')
                bank.write(head + source.read(size))
            index.write(head)
    return order


def twin_classes(bank, index, stamp, order):
    """Every delta record is a compute search twin, in the order named."""
    rows = program_rows(index, stamp)
    require(len(rows) == len(order), 'compute twin count differs')
    with Path(bank).open('rb') as stream:
        require(stream.read(16) == struct.pack('<IIQ', 0x32505348, 0, stamp), 'invalid compute twin bank')
        for (key, size, kind), ident in zip(rows, order):
            require(stream.read(20) == PROGRAM_ROW.pack(key, size, kind) and kind & ~16 == 33, 'delta record is not a compute twin')
            data = MERGE['payload'](stream.read(size), kind)
            require((key, MERGE['variant'](data)) == tuple(ident), 'compute twin identity differs from its order')
        require(not stream.read(1), 'unindexed compute twin data')


def parallel(commands, envs):
    """Run commands at once; each must succeed. Returns their combined output."""
    procs = [subprocess.Popen(list(map(str, command)), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
             for command, env in zip(commands, envs)]
    outputs = [proc.communicate()[0] for proc in procs]
    for command, proc, output in zip(commands, procs, outputs):
        if proc.returncode:
            raise ValueError(f'{Path(command[0]).name} failed ({proc.returncode}): ' + output[-1500:])
    return outputs


def tail(log, lines=6):
    return '\n'.join(log.splitlines()[-lines:]) + '\n'


def driver_inputs(delta, order, stamp, work, parts, seed):
    """Contiguous runs of the ordered delta, one driver frontend input each."""
    keys = {key for key, _ in order}
    found = STRICT['locations'](delta / BANK, delta / INDEX, stamp, keys, all_rows=True)
    parts = max(1, min(parts, len(order)))
    bounds = [len(order) * n // parts for n in range(parts + 1)]
    roots = []
    with (delta / BANK).open('rb') as source:
        for n in range(parts):
            root = work / f'driver-{n}'
            (root / 'cache').mkdir(parents=True)
            (root / 'prepared').mkdir()
            (root / 'hyrule_shaders.bin').symlink_to(seed)
            with (root / 'cache' / BANK).open('wb') as bank, (root / 'cache' / INDEX).open('wb') as index:
                bank.write(struct.pack('<IIQ', 0x32505348, 0, stamp))
                index.write(struct.pack('<IIQ', 0x58495048, 1, stamp))
                for ident in order[bounds[n]:bounds[n + 1]]:
                    at, size, kind = found[ident]
                    source.seek(at - 20)
                    record = source.read(20 + size)
                    bank.write(record)
                    index.write(record[:20])
            roots.append(root)
    return roots


def cold_parts(driver_parts, count):
    """The parts' compilation totals, each cold-verified fresh with nothing reused."""
    total = None
    require(sum(part['records'] for part in driver_parts) == count, 'driver parts do not cover the compute twins')
    for part in driver_parts:
        n, compiled, log = part['records'], part['compiled'], part['cold_log']
        cold = json.loads(log.splitlines()[-1])
        require(n > 0 and f'driver cache proof reused=0 freshly_checked={n}\n' in log, 'cold verification was incomplete or reused')
        require({k: v for k, v in cold.items() if not k.endswith('_calls')} == {k: v for k, v in compiled.items() if not k.endswith('_calls')},
                'cold verification differs from compilation')
        if total is None:
            total = dict(compiled)
        else:
            require(compiled['stamp'] == total['stamp'], 'driver parts target different stamps')
            for key, value in compiled.items():
                if key != 'stamp':
                    total[key] += value
    return total


def concatenated_driver(roots, stamp, pack, catalog):
    """One delta pack and catalog from the parts, in order; offsets as in a single pack."""
    pack.parent.mkdir(exist_ok=True)
    rows, header = [], None
    with pack.open('wb') as out:
        for root in roots:
            part_pack = root / 'prepared' / PACK
            with part_pack.open('rb') as source:
                head = source.read(PACK_HEADER)
                require(header in (None, head), 'driver parts have different pack headers')
                if header is None:
                    header = head
                    out.write(head)
                at = out.tell()
                shutil.copyfileobj(source, out, 4 << 20)
            shifted, end = appended_catalog([], catalog_rows(root / 'prepared' / CATALOG, stamp), at)
            require(end == part_pack.stat().st_size, 'driver part pack has unindexed data')
            rows += shifted
    catalog.write_bytes(catalog_bytes(rows, stamp))
    return rows


def prefix_and_suffix(path, prefix_size, header_size):
    """sha256 of the first prefix_size bytes, and of the first header_size bytes followed by the rest."""
    with Path(path).open('rb') as stream:
        header = stream.read(header_size)
        prefix = hashlib.sha256(header)
        remaining = prefix_size - len(header)
        require(remaining >= 0, 'short base input')
        while remaining:
            chunk = stream.read(min(4 << 20, remaining))
            require(chunk, 'truncated base input')
            prefix.update(chunk)
            remaining -= len(chunk)
        suffix, size = hashlib.sha256(header), header_size
        for block in iter(lambda: stream.read(4 << 20), b''):
            suffix.update(block)
            size += len(block)
    return prefix.hexdigest(), {'sha256': suffix.hexdigest(), 'size': size}


def appended_catalog(base_rows, delta_rows, base_pack_size):
    shifted = []
    expected = PACK_HEADER
    for key, variant, offset, size, pipelines in delta_rows:
        require(offset == expected and size > 0 and pipelines > 0, 'delta driver pack is not contiguous')
        shifted.append((key, variant, base_pack_size + offset - PACK_HEADER, size, pipelines))
        expected += size
    return list(base_rows) + shifted, expected


def manifest_with(text, values):
    lines = []
    for line in text.splitlines(keepends=True):
        name = line.split()[0]
        lines.append(f'{name} {values[name]}\n' if name in values else line)
    return ''.join(lines)


def combined_stats(base, compiled, count):
    require(compiled['programs'] == count and compiled['compute_expected'] == compiled['compute_completed'] == count and
            compiled['libraries_expected'] == compiled['libraries_completed'] and compiled['known_expected'] == 0 and
            compiled['known_completed'] == 0 and compiled['failed'] == compiled['cache_misses'] == 0 and
            compiled['substituted_networks'] == 0 and compiled['stamp'] == base['stamp'] and compiled['pipelines'] >= count,
            'incomplete compute twin driver preparation')
    result = dict(base)
    for name in ('programs', 'pipelines', 'libraries_expected', 'libraries_completed', 'compute_expected', 'compute_completed'):
        result[name] += compiled[name]
    return result


def tool_identity(tool):
    tool = Path(tool).resolve()
    build = json.loads((tool.parent / 'frontend-build.json').read_bytes())
    sha = file_record(tool)['sha256']
    require(build.get('executable_sha256') == sha, 'compute twin preparer differs from its build proof')
    return {'executable_sha256': sha, 'sources_sha256': build['sources_sha256']}


def compose(base, out, seed, profile, environment, twin_tool, program_tool, driver_tool, icd, *, coverage_inputs, parts=4):
    api = runpy.run_path(str(ROOT / 'ps5/prepared_cache.py'))
    base, out, seed = (Path(p).resolve() for p in (base, out, seed))
    twin_tool, program_tool, driver_tool, icd = (Path(p).resolve() for p in (twin_tool, program_tool, driver_tool, icd))
    require(not out.exists() and not out.is_relative_to(base), 'select a fresh independent output directory')
    require(isinstance(coverage_inputs, dict) and set(coverage_inputs) == {'requests', 'plans', 'rows'},
            'full selection requests, plans and rows are required')
    coverage_inputs = {name: Path(path).resolve() for name, path in coverage_inputs.items()}
    require(all(path.is_file() for path in coverage_inputs.values()), 'complete selection input files are missing')
    require(parts >= 1, 'at least one preparation part is required')
    seal_bytes = (base / 'completion.json').read_bytes()
    driver_bytes = (base / 'driver.manifest.json').read_bytes()
    # Full validation of the base, including any strict-binding composition proof over its exact files.
    completion = api['validate_inputs'](base, seed, profile)
    require(json.loads(seal_bytes) == completion and digest(driver_bytes) == completion['files']['driver.manifest.json']['sha256'],
            'base manifests changed during validation')
    base_driver = json.loads(driver_bytes)
    compiler = base_driver['compiler']
    require(MARKER not in compiler and PROOF not in completion['files'], 'base already carries compute search twins')
    stamp = int(completion['programs']['stamp'], 16)
    settings = json.loads(Path(environment).read_bytes())
    env, driver_env = STRICT['proof_environments'](settings, completion, compiler)
    profile_values = {}
    for line in Path(profile).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            profile_values[key] = value
    require(profile_values.get('RX_VK_CAPTURE', '0') == '0', 'profile requests incompatible capture behavior')
    profile_values.setdefault('RX_VK_GP_TABLE', '1')
    profile_values.update(RX_VK_GP_LAYOUT='ps5', RX_VK_PROGRAM_CACHE_ZSTD='1', RX_VK_GPL='1', RX_VK_CAPTURE='0')
    require(all(profile_values.get(k) == v for k, v in settings.items()), 'replay environment differs from selected profile')
    twins = tool_identity(twin_tool)
    program_sha = file_record(program_tool)['sha256']
    for tool in (twin_tool, program_tool):
        target = json.loads(run([tool, '--identity'], env).splitlines()[-1])
        require(target == completion['target_identity'], 'preparation target differs from sealed base: ' + tool.name)
    require(file_record(icd)['sha256'] == compiler['library_sha256'], 'driver library differs from sealed base')
    driver_build = json.loads((driver_tool.parent / 'frontend-build.json').read_bytes())
    driver_sha = file_record(driver_tool)['sha256']
    require(driver_build['executable_sha256'] == driver_sha and driver_build['recipe_sha256'] == base_driver['recipe_sha256'],
            'driver frontend differs from build proof')
    require(not any(kind & 33 == 33 and not kind & 64 for _, _, kind in program_rows(base / INDEX, stamp)),
            'base already has compute search records')

    with tempfile.TemporaryDirectory(prefix='.compute-search-', dir=out.parent) as temp:
        work = Path(temp)
        roots, reports = generate(twin_tool, base, work, env, seed, parts)
        replay = work / 'replay'
        (replay / 'cache').mkdir(parents=True)
        (replay / 'hyrule_shaders.bin').symlink_to(seed)
        order = merged_delta(roots, stamp, work / 'delta')
        count = len(order)
        require(count == sum(r['made'] for r in reports) and count > 0, 'compute twin inventory differs from its parts')
        twin_classes(work / 'delta' / BANK, work / 'delta' / INDEX, stamp, order)
        base_catalog = catalog_rows(base / CATALOG, stamp)
        base_drivers = {(k, v) for k, v, *_ in base_catalog}
        require(all((key, variant ^ TWIN) in base_drivers for key, variant in order), 'compute twin has no prepared base')
        for name in (BANK, INDEX):
            shutil.copyfile(work / 'delta' / name, replay / 'cache' / name)
        read_log = run([program_tool, '--verify', replay], env)
        require(f'VERIFY records={count} ' in read_log and 'failed=0' in read_log, 'incomplete native program proof')

        driver_env.pop('HYRULE_DRIVER_POOL', None)
        driver_env.pop('HYRULE_DRIVER_PROGRAM_ROOT', None)
        driver_roots = driver_inputs(work / 'delta', order, stamp, work, parts, seed)
        compile_logs = parallel([[driver_tool, icd, root, '--sample', '0'] for root in driver_roots],
                                [dict(driver_env, MESA_SHADER_CACHE_DIR=str(root / 'compile-cache')) for root in driver_roots])
        # Each part again in a separate process, with an empty cache: every pipeline must come from the new pack.
        cold_logs = parallel([[driver_tool, icd, root, '--verify-sample', '0'] for root in driver_roots],
                             [dict(driver_env, MESA_SHADER_CACHE_DIR=str(root / 'cold-cache')) for root in driver_roots])
        driver_parts = [{'records': sum(1 for _ in program_rows(root / 'cache' / INDEX, stamp)),
                         'compiled': json.loads(compiled.splitlines()[-1]), 'cold_log': tail(cold)}
                        for root, compiled, cold in zip(driver_roots, compile_logs, cold_logs)]
        compiled = cold_parts(driver_parts, count)
        delta_pack, delta_catalog = work / 'delta-driver' / PACK, work / 'delta-driver' / CATALOG
        delta_rows = concatenated_driver(driver_roots, stamp, delta_pack, delta_catalog)
        require(sorted((k, v) for k, v, *_ in delta_rows) == order, 'driver records differ from compute twins')
        require(file_record(twin_tool)['sha256'] == twins['executable_sha256'] and file_record(program_tool)['sha256'] == program_sha
                and file_record(driver_tool)['sha256'] == driver_sha and file_record(icd)['sha256'] == compiler['library_sha256'],
                'tool or ICD changed during preparation')

        stage = work / 'package'
        stage.mkdir()
        for name in completion['files']:
            shutil.copyfile(base / name, stage / name)
        with (base / PACK).open('rb') as a, delta_pack.open('rb') as b:
            require(a.read(PACK_HEADER) == b.read(PACK_HEADER), 'delta driver pack targets another device or stamp')
        base_pack_size = (stage / PACK).stat().st_size
        rows, end = appended_catalog(base_catalog, delta_rows, base_pack_size)
        require(end == delta_pack.stat().st_size, 'delta driver pack has unindexed data')
        for name in (BANK, INDEX):
            STRICT['copied_without_header'](work / 'delta' / name, stage / name)
        with delta_pack.open('rb') as src, (stage / PACK).open('ab') as dst:
            src.seek(PACK_HEADER)
            shutil.copyfileobj(src, dst, 4 << 20)
        (stage / CATALOG).write_bytes(catalog_bytes(rows, stamp))
        sys.path.insert(0, str(ROOT / 'nx2'))
        try:
            metadata = runpy.run_path(str(ROOT / 'nx2/program_bank_metadata.py'))['build'](stage)
        finally:
            sys.path.remove(str(ROOT / 'nx2'))
        stats = combined_stats(base_driver['statistics'], compiled, count)
        (stage / 'programs.manifest').write_text(manifest_with((stage / 'programs.manifest').read_text(), {
            'records': str(stats['programs']), 'bank_sha256': file_record(stage / BANK)['sha256'],
            'index_sha256': file_record(stage / INDEX)['sha256'], 'metadata_sha256': metadata['metadata_sha256'],
            'metadata_index_sha256': metadata['metadata_index_sha256']}))
        require(sum(r[-1] for r in rows) == stats['pipelines'], 'driver catalog pipelines differ from statistics')
        proof = {
            'schema': 1, 'policy': POLICY,
            'base_completion': seal_bytes.decode(), 'base_driver': driver_bytes.decode(),
            'base_completion_sha256': digest(seal_bytes),
            'environment': settings, 'target_identity': completion['target_identity'],
            'twin_frontend': twins, 'program_frontend_sha256': program_sha, 'driver_frontend_sha256': driver_sha,
            'library_sha256': compiler['library_sha256'], 'recipe_sha256': driver_build['recipe_sha256'],
            'parts': reports, 'records': count,
            'delta_files': {name: file_record(work / 'delta' / name) for name in (BANK, INDEX)},
            'delta_pack': file_record(delta_pack), 'delta_catalog_sha256': digest(catalog_bytes(delta_rows, stamp)),
            'compiled': compiled, 'driver_parts': driver_parts, 'read_log': read_log,
            'composed_inputs': {name: file_record(stage / name) for name in (BANK, INDEX, KNOWN, CATALOG, PACK, META, META_INDEX, 'programs.manifest')},
        }
        write_json(stage / PROOF, proof)
        carried = {name: record for name, record in base_driver['files'].items() if name not in ('driver.manifest', KNOWN, PACK, CATALOG)}
        runpy.run_path(str(ROOT / 'ps5/offline_cache.py'))['publish'](stage, stats, dict(compiler, **{MARKER: file_record(stage / PROOF)['sha256']}))
        drv = json.loads((stage / 'driver.manifest.json').read_bytes())
        for name in carried:
            drv['files'][name] = file_record(stage / name)
        drv['files'][PROOF] = file_record(stage / PROOF)
        drv['verification'] = (base_driver['verification'] + ' Compute search twins: genuine translations, compiled and cold-verified '
                               'separately; see ' + PROOF + '.')
        write_json(stage / 'driver.manifest.json', drv)
        for stale in ('completion.json', 'selection-coverage.json'):
            (stage / stale).unlink(missing_ok=True)
        api['seal'](stage, seed, profile, completion['target_identity'], coverage_inputs=coverage_inputs)
        for item in stage.iterdir():
            item.chmod(0o666)
        stage.chmod(0o777)
        require(not out.exists(), 'output already exists')
        stage.rename(out)
    return dict(stats, compute_search_twins=count)


def append_twins(prepared, seed, env, tool, parts):
    """Full PC preparation: add the missing compute twins to a freshly produced program bank, before its driver
    products are compiled and the package sealed. Returns the number of twins added."""
    prepared, seed, tool = Path(prepared), Path(seed).resolve(), Path(tool).resolve()
    tool_identity(tool)
    text = (prepared / 'programs.manifest').read_text()
    stamp = int(next(line.split()[1] for line in text.splitlines() if line.startswith('cache_stamp ')), 16)
    records = int(next(line.split()[1] for line in text.splitlines() if line.startswith('records ')))
    with tempfile.TemporaryDirectory(prefix='.compute-search-', dir=prepared.parent) as temp:
        work = Path(temp)
        roots, reports = generate(tool, prepared, work, env, seed, parts, fresh=False)
        made = sum(r['made'] for r in reports)
        if not made:
            return 0
        order = merged_delta(roots, stamp, work / 'delta')
        require(len(order) == made, 'compute twin inventory differs from its parts')
        twin_classes(work / 'delta' / BANK, work / 'delta' / INDEX, stamp, order)
        # The package is incomplete from here until its driver products are rebuilt and it is sealed again.
        (prepared / 'completion.json').unlink(missing_ok=True)
        (prepared / 'programs.manifest').unlink()
        for name in (BANK, INDEX):
            STRICT['copied_without_header'](work / 'delta' / name, prepared / name)
        sys.path.insert(0, str(ROOT / 'nx2'))
        try:
            metadata = runpy.run_path(str(ROOT / 'nx2/program_bank_metadata.py'))['build'](prepared)
        finally:
            sys.path.remove(str(ROOT / 'nx2'))
        temporary = prepared / 'programs.manifest.tmp'
        temporary.write_text(manifest_with(text, {
            'records': str(records + made), 'bank_sha256': file_record(prepared / BANK)['sha256'],
            'index_sha256': file_record(prepared / INDEX)['sha256'], 'metadata_sha256': metadata['metadata_sha256'],
            'metadata_index_sha256': metadata['metadata_index_sha256']}))
        temporary.replace(prepared / 'programs.manifest')
    return made


def verify_composition(directory, driver):
    """Check the compute search layer against the base completion it names, and the base layers by their hashes."""
    directory = Path(directory)
    compiler = driver['compiler']
    proof_path = directory / PROOF
    require(PROOF in driver['files'] and proof_path.is_file() and compiler.get(MARKER) == file_record(proof_path)['sha256'],
            'compute search proof is absent or mismatched')
    proof = json.loads(proof_path.read_bytes())
    require((proof['schema'], proof['policy']) == (1, POLICY), 'unknown compute search policy')
    base = json.loads(proof['base_completion'])
    previous = json.loads(proof['base_driver'])
    files = base['files']
    require(digest(proof['base_completion'].encode()) == proof['base_completion_sha256'] and
            digest(proof['base_driver'].encode()) == files['driver.manifest.json']['sha256'] and
            MARKER not in previous['compiler'], 'invalid base driver proof')
    STRICT['proof_environments'](proof['environment'], base, previous['compiler'])
    stamp_text = driver['program_stamp']
    require(proof['target_identity'] == base['target_identity'] and proof['target_identity']['cache_stamp'] == stamp_text ==
            previous['program_stamp'] and proof['recipe_sha256'] == previous['recipe_sha256'] == driver['recipe_sha256'] and
            proof['library_sha256'] == previous['compiler']['library_sha256'], 'mixed compute search target identity')
    # Any strict-binding layer was fully verified over the exact base files when this layer was composed.
    strict = STRICT['PROOF']
    if STRICT['MARKER'] in previous['compiler']:
        require(strict in files and strict in previous['files'] and strict in driver['files'] and
                file_record(directory / strict) == files[strict] == previous['files'][strict] and
                previous['compiler'][STRICT['MARKER']] == files[strict]['sha256'], 'strict-binding layer differs from its base')
    inputs = proof['composed_inputs']
    for name in (BANK, INDEX, KNOWN, CATALOG, PACK, META, META_INDEX, 'programs.manifest'):
        require(inputs[name] == file_record(directory / name), 'composed input differs: ' + name)
    require(inputs[KNOWN] == files[KNOWN], 'known graphics states changed')
    expect = dict(previous['compiler'])
    expect[MARKER] = compiler[MARKER]
    expect['program_inputs'] = {name: inputs[name]['sha256'] for name in (BANK, INDEX, META, META_INDEX, KNOWN)}
    require(expect == compiler, 'base compiler proof or composed input inventory differs')
    for name, header in ((BANK, 16), (INDEX, 16), (PACK, PACK_HEADER)):
        prefix, suffix = prefix_and_suffix(directory / name, files[name]['size'], header)
        require(prefix == files[name]['sha256'], 'base prefix differs: ' + name)
        require(suffix == (proof['delta_pack'] if name == PACK else proof['delta_files'][name]), 'appended data differs: ' + name)
    stamp = int(stamp_text, 16)
    rows = catalog_rows(directory / CATALOG, stamp)
    count = proof['records']
    require(type(count) is int and 0 < count < len(rows), 'invalid compute twin count')
    base_rows = rows[:-count]
    require(digest(catalog_bytes(base_rows, stamp)) == files[CATALOG]['sha256'], 'base driver catalog changed')
    shifted = [(k, v, at - files[PACK]['size'] + PACK_HEADER, size, n) for k, v, at, size, n in rows[-count:]]
    require(digest(catalog_bytes(shifted, stamp)) == proof['delta_catalog_sha256'], 'compute twin driver catalog differs')
    require(appended_catalog(base_rows, shifted, files[PACK]['size']) == (rows, proof['delta_pack']['size']),
            'compute twin driver records are not the appended pack')
    with (directory / INDEX).open('rb') as index:
        index.seek(files[INDEX]['size'])
        delta_rows = list(PROGRAM_ROW.iter_unpack(index.read()))
    require(len(delta_rows) == count and all(kind & ~16 == 33 for _, _, kind in delta_rows), 'appended programs are not compute twins')
    base_drivers = {(k, v) for k, v, *_ in base_rows}
    require(all((k, v ^ TWIN) in base_drivers for k, v, *_ in shifted), 'compute twin has no prepared base')
    require(f'VERIFY records={count} ' in proof['read_log'] and 'failed=0' in proof['read_log'], 'missing fresh native program check')
    require(cold_parts(proof['driver_parts'], count) == proof['compiled'], 'cold driver proof differs from compilation')
    stats = combined_stats(previous['statistics'], proof['compiled'], count)
    require(stats == driver['statistics'] and stats['pipelines'] == sum(r[-1] for r in rows) and
            all(value == stats.get(key, 0) for key, value in driver['coverage'].items() if key not in ('skipped', 'capped')),
            'composed coverage differs')
    original = manifest_with((directory / 'programs.manifest').read_text(), {
        'records': str(previous['statistics']['programs']), 'bank_sha256': files[BANK]['sha256'],
        'index_sha256': files[INDEX]['sha256'], 'metadata_sha256': files[META]['sha256'],
        'metadata_index_sha256': files[META_INDEX]['sha256']})
    require(digest(original.encode()) == previous['program_manifest_sha256'] == files['programs.manifest']['sha256'],
            'base program manifest differs')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    for name in ('base', 'out', 'seed', 'profile', 'environment', 'twin-tool', 'program-tool', 'driver-tool', 'icd'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('requests', 'plans', 'rows'):
        parser.add_argument('--coverage-' + name, type=Path, required=True, help='Full reference inventory for the selection check')
    parser.add_argument('--parts', type=int, default=max(1, min(4, os.cpu_count() or 1)))
    args = vars(parser.parse_args())
    coverage = {name: args.pop('coverage_' + name) for name in ('requests', 'plans', 'rows')}
    print(json.dumps(compose(**args, coverage_inputs=coverage), sort_keys=True))


if __name__ == '__main__':
    main()
