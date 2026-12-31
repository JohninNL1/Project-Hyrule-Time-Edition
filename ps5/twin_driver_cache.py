"""Complete the driver records of search twins with their base's known graphics states, in a sealed PS5 package.

A search twin (variant ^ TWIN) is used in place of its base whenever the global page table refuses a draw's live
buffers (gpu/vk/vk_draw.cpp global_table_program), at whatever state the base is drawn with. The driver frontend
compiles known states for the (key, variant) rows of known_states.bin only, which name base variants, so every
twin record lacked its base's known-state pipelines. On PS5 the first such draw exited with "prepared shader
recipe is not a cache hit" (key da7a7ab28b8e73d9, twin dcc76a404afaa0e6, 7 of its base's 19 pipelines).

The composer gives each affected twin its base's known states in a private driver input, seeded with the twin's
existing record so its libraries are cache hits, compiles in parallel parts and cold-checks each part in a new
process with compilation forbidden. The pack is then rewritten in its original record order with those twin
records replaced; every other record is byte for byte the base's. known_states.bin, the program bank and its
metadata are unchanged. The base's driver catalog and record digest table are kept as proof inputs, bound by the
base completion embedded in twin-driver-proof.json, so validation can show which records changed.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import tempfile

ROOT = Path(__file__).resolve().parents[1]
COMPUTE = runpy.run_path(str(ROOT / 'ps5/compute_search_cache.py'))
STRICT = COMPUTE['STRICT']
MERGE = STRICT['MERGE']
BANK, INDEX, PACK, CATALOG, KNOWN = STRICT['BANK'], STRICT['INDEX'], STRICT['PACK'], STRICT['CATALOG'], STRICT['KNOWN']
META, META_INDEX = COMPUTE['META'], COMPUTE['META_INDEX']
TWIN = STRICT['TWIN']
PROOF = 'twin-driver-proof.json'
MARKER = 'twin_driver_composition'
POLICY = 'search-twin-known-states-v1'
BASE_CATALOG, BASE_HASHES = 'twin-driver-base.pack.idx', 'twin-driver-base.records.sha256'
DRIVER_HASHES = 'hyrule_driver.records.sha256'
PACK_HEADER = COMPUTE['PACK_HEADER']
KNOWN_ROW = struct.Struct('<QQ528s')
HASH_HEADER = struct.Struct('<8sQQQ32s')
HASH_ROW = struct.Struct('<QQ32s')
require, digest, file_record, write_json = STRICT['require'], STRICT['digest'], STRICT['file_record'], STRICT['write_json']
catalog_rows, catalog_bytes, parallel, tail = STRICT['catalog_rows'], STRICT['catalog_bytes'], COMPUTE['parallel'], COMPUTE['tail']


def known_rows(path):
    data = Path(path).read_bytes()
    require(data[:8] == b'OBKNOWN1' and len(data) == 16 + KNOWN_ROW.size * struct.unpack_from('<Q', data, 8)[0],
            'invalid known state inventory')
    rows = {}
    for key, variant, request in KNOWN_ROW.iter_unpack(data[16:]):
        rows.setdefault((key, variant), []).append(request)
    return rows


def record_digests(path, stamp):
    """offset -> (size, digest) from a driver record digest table."""
    data = Path(path).read_bytes()
    magic, kept, _, count, _ = HASH_HEADER.unpack_from(data)
    require(magic == b'OBRHASH1' and kept == stamp and len(data) == HASH_HEADER.size + count * HASH_ROW.size,
            'invalid driver record digest table')
    return {offset: (size, value) for offset, size, value in HASH_ROW.iter_unpack(data[HASH_HEADER.size:])}


def repairs(catalog, known):
    """The twin records lacking their base's known states: (key, twin) -> (base pipelines, base variant)."""
    pipelines = {(k, v): n for k, v, _, _, n in catalog}
    found = {}
    for (key, variant), count in pipelines.items():
        base = (key, variant ^ TWIN)
        if base not in pipelines or base not in known or (key, variant) in known:
            continue
        if count == pipelines[base]:
            continue
        require(count == pipelines[base] - len(known[base]), 'search twin driver record has unexpected pipelines')
        found[(key, variant)] = (pipelines[base], base[1])
    return found


def twin_records(base, stamp, wanted):
    """The serialized program records of the named (key, variant) twins, by sequential bank position."""
    index = (base / INDEX).read_bytes()
    require(index[:16] == struct.pack('<IIQ', 0x58495048, 1, stamp), 'invalid program index')
    keys = {key for key, _ in wanted}
    found, at = {}, 16
    with (base / BANK).open('rb') as bank:
        for key, size, kind in struct.iter_unpack('<QQI', index[16:]):
            if key in keys and kind & 32 and not kind & 64:
                bank.seek(at)
                record = bank.read(20 + size)
                require(record[:20] == struct.pack('<QQI', key, size, kind), 'program record head differs')
                variant = MERGE['variant'](MERGE['payload'](record[20:], kind))
                if (key, variant) in wanted:
                    require((key, variant) not in found, 'duplicate search twin record')
                    found[(key, variant)] = record
            at += 20 + size
    require(set(found) == set(wanted), 'search twin program record missing')
    return found


def preparation_known_rows(prepared):
    """For a full preparation's driver compile: (key, twin variant, request) rows giving every search twin in the program bank
    its base's known states, so its driver record holds every pipeline of its base's (the selection check requires it). The
    package's known_states.bin keeps naming base variants only."""
    prepared = Path(prepared)
    index = (prepared / INDEX).read_bytes()
    magic, version, stamp = struct.unpack_from('<IIQ', index)
    require((magic, version) == (0x58495048, 1), 'invalid program index')
    known = known_rows(prepared / KNOWN)
    wanted = {(key, variant ^ TWIN) for key, variant in known} - set(known)
    keys = {key for key, _ in wanted}
    found, at = set(), 16
    with (prepared / BANK).open('rb') as bank:
        for key, size, kind in struct.iter_unpack('<QQI', index[16:]):
            if key in keys and kind & 32 and not kind & 64:
                bank.seek(at)
                record = bank.read(20 + size)
                require(record[:20] == struct.pack('<QQI', key, size, kind), 'program record head differs')
                variant = MERGE['variant'](MERGE['payload'](record[20:], kind))
                if (key, variant) in wanted:
                    found.add((key, variant))
            at += 20 + size
    return [(key, twin, request) for key, twin in sorted(found) for request in known[(key, twin ^ TWIN)]]


def driver_inputs(base, stamp, order, records, known, blobs, work, parts, seed):
    """Parts balanced by pipelines: each with its twins, their base's known states as their own, and their old record."""
    loads = [0] * parts
    assigned = [[] for _ in range(parts)]
    for ident in sorted(order, key=lambda i: -order[i][0]):
        n = loads.index(min(loads))
        assigned[n].append(ident)
        loads[n] += order[ident][0]
    roots = []
    for n, idents in enumerate(assigned):
        idents.sort()
        root = work / f'driver-{n}'
        pool = root / 'pool' / f'{stamp:016x}'
        for folder in (root / 'cache', root / 'prepared', pool):
            folder.mkdir(parents=True)
        (root / 'hyrule_shaders.bin').symlink_to(seed)
        states = [(key, variant, request) for key, variant in idents for request in known[(key, order[(key, variant)][1])]]
        (root / 'prepared' / KNOWN).write_bytes(b'OBKNOWN1' + struct.pack('<Q', len(states)) +
                                                b''.join(KNOWN_ROW.pack(*row) for row in states))
        with (root / 'cache' / BANK).open('wb') as bank, (root / 'cache' / INDEX).open('wb') as index:
            bank.write(struct.pack('<IIQ', 0x32505348, 0, stamp))
            index.write(struct.pack('<IIQ', 0x58495048, 1, stamp))
            for ident in idents:
                bank.write(records[ident])
                index.write(records[ident][:20])
        with (base / PACK).open('rb') as pack:
            for key, variant in idents:
                offset, size = blobs[(key, variant)]
                pack.seek(offset)
                blob = pack.read(size)
                name = pool / f'{key:016x}-{variant:016x}.cache'
                name.write_bytes(blob)
                Path(str(name) + '.sha256').write_text(hashlib.sha256(blob).hexdigest())
        roots.append((root, idents, len(states)))
    return roots


def checked_parts(driver_parts, count, states):
    """Every part compiled its twins with all their known states and cold-checked each one freshly."""
    total = None
    require(sum(p['records'] for p in driver_parts) == count and sum(p['known'] for p in driver_parts) == states,
            'driver parts do not cover the twins')
    for part in driver_parts:
        compiled, log = part['compiled'], part['cold_log']
        cold = json.loads(log.splitlines()[-1])
        require(f'driver cache proof reused=0 freshly_checked={part["records"]}\n' in log, 'cold verification was incomplete or reused')
        require({k: v for k, v in cold.items() if not k.endswith('_calls')} == {k: v for k, v in compiled.items() if not k.endswith('_calls')},
                'cold verification differs from compilation')
        require(compiled['programs'] == part['records'] and compiled['known_expected'] == compiled['known_completed'] == part['known'] and
                compiled['failed'] == compiled['cache_misses'] == compiled['substituted_networks'] == 0 and
                compiled['libraries_expected'] == compiled['libraries_completed'] and
                compiled['compute_expected'] == compiled['compute_completed'], 'incomplete twin driver part')
        if total is None:
            total = dict(compiled)
        else:
            require(compiled['stamp'] == total['stamp'], 'driver parts target different stamps')
            for key, value in compiled.items():
                if key != 'stamp':
                    total[key] += value
    return total


def rewritten(base_rows, replaced, pack, delta_pack, out_pack):
    """The base pack in its record order with replaced records taken from the delta; returns the new catalog rows."""
    replace_at = {}
    for key, variant, at, size, n in base_rows:
        replace_at.setdefault(at, set()).add((key, variant) in replaced)
    # Identical driver records of different programs are stored once. A record that only replaced twins named is
    # dropped; one still named by another program is kept for it, and the twin gets its own new record.
    moved = {}
    with Path(pack).open('rb') as source, Path(delta_pack).open('rb') as delta, Path(out_pack).open('wb') as out:
        head = source.read(PACK_HEADER)
        require(delta.read(PACK_HEADER) == head, 'twin driver records target another device or stamp')
        out.write(head)
        for at, size in sorted({(at, size) for _, _, at, size, _ in base_rows}):
            moved[at] = out.tell()
            if replace_at[at] == {True}:
                continue
            source.seek(at)
            remaining = size
            while remaining:
                block = source.read(min(remaining, 4 << 20))
                require(block, 'base driver pack is truncated')
                out.write(block)
                remaining -= len(block)
        # The replacements follow, as the delta pack holds them: its bytes after the header, unchanged.
        start = out.tell()
        shutil.copyfileobj(delta, out, 4 << 20)
        rows = []
        for key, variant, at, size, n in base_rows:
            if (key, variant) in replaced:
                d_at, d_size, d_n = replaced[(key, variant)]
                rows.append((key, variant, start + d_at - PACK_HEADER, d_size, d_n))
            else:
                rows.append((key, variant, moved[at], size, n))
    return rows


def compose(base, out, seed, profile, environment, driver_tool, icd, *, coverage_inputs, parts=4):
    api = runpy.run_path(str(ROOT / 'ps5/prepared_cache.py'))
    base, out, seed = (Path(p).resolve() for p in (base, out, seed))
    driver_tool, icd = Path(driver_tool).resolve(), Path(icd).resolve()
    require(not out.exists() and not out.is_relative_to(base), 'select a fresh independent output directory')
    coverage_inputs = {name: Path(path).resolve() for name, path in coverage_inputs.items()}
    require(set(coverage_inputs) == {'requests', 'plans', 'rows'} and all(p.is_file() for p in coverage_inputs.values()),
            'full selection requests, plans and rows are required')
    seal_bytes = (base / 'completion.json').read_bytes()
    driver_bytes = (base / 'driver.manifest.json').read_bytes()
    completion = api['validate_inputs'](base, seed, profile)
    require(json.loads(seal_bytes) == completion and digest(driver_bytes) == completion['files']['driver.manifest.json']['sha256'],
            'base manifests changed during validation')
    base_driver = json.loads(driver_bytes)
    compiler = base_driver['compiler']
    require(MARKER not in compiler and PROOF not in completion['files'], 'base already carries completed twin driver records')
    stamp = int(completion['programs']['stamp'], 16)
    settings = json.loads(Path(environment).read_bytes())
    _, driver_env = STRICT['proof_environments'](settings, completion, compiler)
    for name in ('HYRULE_DRIVER_POOL', 'HYRULE_DRIVER_PROGRAM_ROOT', 'HYRULE_DRIVER_FRONTEND_SHA'):
        driver_env.pop(name, None)
    require(file_record(icd)['sha256'] == compiler['library_sha256'], 'driver library differs from sealed base')
    driver_build = json.loads((driver_tool.parent / 'frontend-build.json').read_bytes())
    driver_sha = file_record(driver_tool)['sha256']
    require(driver_build['executable_sha256'] == driver_sha and driver_build['recipe_sha256'] == base_driver['recipe_sha256'],
            'driver frontend differs from build proof')

    base_rows = catalog_rows(base / CATALOG, stamp)
    known = known_rows(base / KNOWN)
    order = repairs(base_rows, known)
    require(order, 'no search twin driver record lacks known states')
    blobs = {(k, v): (at, size) for k, v, at, size, _ in base_rows}
    records = twin_records(base, stamp, set(order))
    states = sum(len(known[(k, order[(k, v)][1])]) for k, v in order)
    # Kept on failure (its compiled parts are expensive); removed once the package is sealed.
    work = Path(tempfile.mkdtemp(prefix='.twin-driver-', dir=out.parent))
    roots = driver_inputs(base, stamp, order, records, known, blobs, work, max(1, min(parts, len(order))), seed)
    compile_logs = parallel([[driver_tool, icd, root, '--sample', '0'] for root, _, _ in roots],
                            [dict(driver_env, HYRULE_DRIVER_POOL=str(root / 'pool'), MESA_SHADER_CACHE_DIR=str(root / 'compile-cache'))
                             for root, _, _ in roots])
    cold_logs = parallel([[driver_tool, icd, root, '--verify-sample', '0'] for root, _, _ in roots],
                         [dict(driver_env, MESA_SHADER_CACHE_DIR=str(root / 'cold-cache')) for root, _, _ in roots])
    driver_parts = [{'records': len(idents), 'known': n, 'compiled': json.loads(compiled.splitlines()[-1]), 'cold_log': tail(cold)}
                    for (root, idents, n), compiled, cold in zip(roots, compile_logs, cold_logs)]
    compiled = checked_parts(driver_parts, len(order), states)
    delta_pack, delta_catalog = work / 'delta' / PACK, work / 'delta' / CATALOG
    delta_rows = COMPUTE['concatenated_driver']([root for root, _, _ in roots], stamp, delta_pack, delta_catalog)
    replaced = {(k, v): (at, size, n) for k, v, at, size, n in delta_rows}
    require(set(replaced) == set(order) and all(replaced[i][2] == order[i][0] for i in order),
            'twin driver records do not hold their base pipelines')
    require(file_record(driver_tool)['sha256'] == driver_sha and file_record(icd)['sha256'] == compiler['library_sha256'],
            'tool or ICD changed during preparation')

    stage = work / 'package'
    stage.mkdir()
    for name in completion['files']:
        if name not in (PACK, CATALOG):
            shutil.copyfile(base / name, stage / name)
    shutil.copyfile(base / CATALOG, stage / BASE_CATALOG)
    shutil.copyfile(base / DRIVER_HASHES, stage / BASE_HASHES)
    rows = rewritten(base_rows, replaced, base / PACK, delta_pack, stage / PACK)
    (stage / CATALOG).write_bytes(catalog_bytes(rows, stamp))
    added = compiled['pipelines'] - sum(n for k, v, _, _, n in base_rows if (k, v) in replaced)
    stats = dict(base_driver['statistics'], pipelines=base_driver['statistics']['pipelines'] + added)
    require(sum(r[-1] for r in rows) == stats['pipelines'], 'driver catalog pipelines differ from statistics')
    proof = {
        'schema': 1, 'policy': POLICY,
        'base_completion': seal_bytes.decode(), 'base_driver': driver_bytes.decode(),
        'base_completion_sha256': digest(seal_bytes), 'environment': settings,
        'target_identity': completion['target_identity'], 'driver_frontend_sha256': driver_sha,
        'library_sha256': compiler['library_sha256'], 'recipe_sha256': driver_build['recipe_sha256'],
        'records': len(order), 'known_states': states, 'added_pipelines': added,
        'delta_pack': file_record(delta_pack), 'delta_catalog_sha256': digest(catalog_bytes(delta_rows, stamp)),
        'compiled': compiled, 'driver_parts': driver_parts,
        'composed_inputs': {name: file_record(stage / name) for name in (CATALOG, PACK)},
    }
    write_json(stage / PROOF, proof)
    runpy.run_path(str(ROOT / 'ps5/offline_cache.py'))['publish'](stage, stats, dict(compiler, **{MARKER: file_record(stage / PROOF)['sha256']}))
    drv = json.loads((stage / 'driver.manifest.json').read_bytes())
    for name in base_driver['files']:
        if name not in ('driver.manifest', KNOWN, PACK, CATALOG):
            drv['files'][name] = file_record(stage / name)
    for name in (PROOF, BASE_CATALOG, BASE_HASHES):
        drv['files'][name] = file_record(stage / name)
    drv['verification'] = (base_driver['verification'] + ' Search twin driver records completed with their base known '
                           'states, compiled and cold-verified separately; see ' + PROOF + '.')
    write_json(stage / 'driver.manifest.json', drv)
    for stale in ('completion.json', 'selection-coverage.json'):
        (stage / stale).unlink(missing_ok=True)
    # The record digest tables of the new pack, which the verifier compares with the base's, before sealing.
    api['RECORD_HASHES']['generate'](stage, seed)
    api['seal'](stage, seed, profile, completion['target_identity'], coverage_inputs=coverage_inputs)
    for item in stage.iterdir():
        item.chmod(0o666)
    stage.chmod(0o777)
    require(not out.exists(), 'output already exists')
    stage.rename(out)
    shutil.rmtree(work)
    return dict(stats, twin_records=len(order), twin_known_states=states, added_pipelines=added)


def verify_composition(directory, driver):
    """The pack is the base's with the named twin records replaced by cold-proven ones holding their base pipelines."""
    directory = Path(directory)
    compiler = driver['compiler']
    proof_path = directory / PROOF
    require(PROOF in driver['files'] and proof_path.is_file() and compiler.get(MARKER) == file_record(proof_path)['sha256'],
            'twin driver proof is absent or mismatched')
    proof = json.loads(proof_path.read_bytes())
    require((proof['schema'], proof['policy']) == (1, POLICY), 'unknown twin driver policy')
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
            proof['library_sha256'] == previous['compiler']['library_sha256'], 'mixed twin driver target identity')
    # Programs, metadata, known states and the earlier layers' proofs are the base's, unchanged.
    for name in (BANK, INDEX, META, META_INDEX, KNOWN, 'programs.manifest', *(n for n in previous['files'] if n.endswith('-proof.json'))):
        require(name in files and file_record(directory / name) == files[name], 'base file changed: ' + name)
    require(file_record(directory / BASE_CATALOG) == files[CATALOG] and file_record(directory / BASE_HASHES) == files[DRIVER_HASHES],
            'base driver catalog or digest table differs')
    inputs = proof['composed_inputs']
    for name in (CATALOG, PACK):
        require(inputs[name] == file_record(directory / name), 'composed input differs: ' + name)
    expect = dict(previous['compiler'])
    expect[MARKER] = compiler[MARKER]
    require(expect == compiler, 'base compiler proof differs')
    stamp = int(stamp_text, 16)
    base_rows = catalog_rows(directory / BASE_CATALOG, stamp)
    rows = catalog_rows(directory / CATALOG, stamp)
    require([(k, v) for k, v, *_ in rows] == [(k, v) for k, v, *_ in base_rows], 'driver catalog order differs from its base')
    known = known_rows(directory / KNOWN)
    order = repairs(base_rows, known)
    require(len(order) == proof['records'] > 0, 'twin driver record inventory differs')
    old = record_digests(directory / BASE_HASHES, stamp)
    new = record_digests(directory / DRIVER_HASHES, stamp)
    delta = []
    for (key, variant, at, size, n), (_, _, b_at, b_size, b_n) in zip(rows, base_rows):
        if (key, variant) in order:
            require(n == order[(key, variant)][0], 'twin driver record lacks its base pipelines')
            delta.append((key, variant, at, size, n))
        else:
            require((size, n) == (b_size, b_n) and new[at] == old[b_at], 'base driver record changed')
    # The replacements are the cold-proven delta pack, appended after every kept base record.
    first = min(at for _, _, at, _, _ in delta)
    require(all(at < first for (k, v, at, _, _) in rows if (k, v) not in order), 'kept base record follows the replacements')
    shifted = [(k, v, at - first + PACK_HEADER, size, n) for k, v, at, size, n in sorted(delta, key=lambda r: r[2])]
    require(digest(catalog_bytes(shifted, stamp)) == proof['delta_catalog_sha256'], 'twin driver catalog differs from its proof')
    hasher = hashlib.sha256()
    with (directory / PACK).open('rb') as pack:
        hasher.update(pack.read(PACK_HEADER))
        pack.seek(first)
        for block in iter(lambda: pack.read(4 << 20), b''):
            hasher.update(block)
        size = pack.tell() - first + PACK_HEADER
    require({'size': size, 'sha256': hasher.hexdigest()} == proof['delta_pack'], 'twin driver records differ from their cold proof')
    states = sum(len(known[(k, order[(k, v)][1])]) for k, v in order)
    require(proof['known_states'] == states, 'twin known state inventory differs')
    compiled = checked_parts(proof['driver_parts'], len(order), states)
    require(compiled == proof['compiled'], 'cold driver proof differs from compilation')
    added = compiled['pipelines'] - sum(b_n for k, v, _, _, b_n in base_rows if (k, v) in order)
    stats = dict(previous['statistics'], pipelines=previous['statistics']['pipelines'] + added)
    require(added == proof['added_pipelines'] and stats == driver['statistics'] and stats['pipelines'] == sum(r[-1] for r in rows) and
            all(value == stats.get(key, 0) for key, value in driver['coverage'].items() if key not in ('skipped', 'capped')),
            'composed coverage differs')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    for name in ('base', 'out', 'seed', 'profile', 'environment', 'driver-tool', 'icd'):
        parser.add_argument('--' + name, type=Path, required=True)
    for name in ('requests', 'plans', 'rows'):
        parser.add_argument('--coverage-' + name, type=Path, required=True, help='Full reference inventory for the selection check')
    parser.add_argument('--parts', type=int, default=max(1, min(4, os.cpu_count() or 1)))
    args = vars(parser.parse_args())
    coverage = {name: args.pop('coverage_' + name) for name in ('requests', 'plans', 'rows')}
    print(json.dumps(compose(**args, coverage_inputs=coverage), sort_keys=True))


if __name__ == '__main__':
    main()
