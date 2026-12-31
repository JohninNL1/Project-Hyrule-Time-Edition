"""Append PC-replayed, cold-verified strict graphics variants to a sealed program bank."""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BANK, INDEX = 'hyrule_programs.zst.bin', 'hyrule_programs.zst.idx'
PACK, CATALOG, KNOWN = 'hyrule_driver.pack', 'hyrule_driver.pack.idx', 'known_states.bin'
PROOF = 'strict-binding-proof.json'
MARKER = 'strict_binding_composition'
TWIN = 0x6770736561726368
PROGRAM_ROW = struct.Struct('<QQI')
DRIVER_ROW = struct.Struct('<5Q')
KNOWN_ROW = struct.Struct('<QQ528s')
ANSWER = struct.Struct('<HHBB')
MERGE = runpy.run_path(str(ROOT / 'nx2/merge_program_banks.py'))
CLEAN_ENVIRONMENT = runpy.run_path(str(ROOT / 'ps5/offline_driver.py'))['clean_environment']


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_record(path):
    with path.open('rb') as stream:
        return {'size': os.fstat(stream.fileno()).st_size, 'sha256': hashlib.file_digest(stream, 'sha256').hexdigest()}


def known_bytes(rows):
    return struct.pack('<8sQ', b'OBKNOWN1', len(rows)) + b''.join(KNOWN_ROW.pack(*r) for r in rows)


def known_rows(path):
    data = path.read_bytes()
    require(len(data) >= 16 and data[:8] == b'OBKNOWN1', 'invalid known-state header')
    count, = struct.unpack_from('<Q', data, 8)
    require(0 < count <= 1000000 and len(data) == 16 + count * KNOWN_ROW.size, 'invalid known-state count')
    return list(KNOWN_ROW.iter_unpack(data[16:]))


def catalog_bytes(rows, stamp):
    return struct.pack('<8sQQ', b'OBDIX001', stamp, len(rows)) + b''.join(DRIVER_ROW.pack(*r) for r in rows)


def catalog_rows(path, stamp):
    data = path.read_bytes()
    require(len(data) >= 24 and (len(data)-24) % 40 == 0, 'invalid driver catalog size')
    rows = list(DRIVER_ROW.iter_unpack(data[24:]))
    require(data[:24] == struct.pack('<8sQQ', b'OBDIX001', stamp, len(rows)), 'invalid driver catalog identity')
    return rows


def request_fallback_stage(raw):
    mesh, = struct.unpack_from('<I', raw, 40)
    require(mesh in (0, 1), 'invalid captured mesh flag')
    task_code, = struct.unpack_from('<Q', raw, 16)
    return 1 + bool(task_code) if mesh else None


def answers_hash(answers):
    head = struct.pack('<IQ', 0, len(answers))
    return MERGE['variant'](head + b''.join(ANSWER.pack(*answer) for answer in answers))


def validate_requested_variant(raw, local_variant):
    requested, = struct.unpack_from('<Q', raw, 32)
    nanswers, nquestions = struct.unpack_from('<II', raw, 388)
    require(0 < nanswers <= 24 and 0 < nquestions <= 32, 'captured request lacks recorded bindings')
    words = struct.unpack_from(f'<{nanswers}I', raw, 396)
    portable = [(w >> 28, (w >> 12) & 65535, w & 255, (w >> 8) & 1) for w in words]
    require(answers_hash(portable) == requested, 'captured portable variant disagrees with its answers')
    generated = request_fallback_stage(raw)
    local = [(stage + (generated is not None and stage >= generated), desc, dim, image)
             for stage, desc, dim, image in portable]
    require(answers_hash(local) == local_variant, 'local variant disagrees with captured answers')


def expected_flags(selected):
    flags = {}
    for key, variant, raw in selected:
        generated = request_fallback_stage(raw)
        kind = {None:0, 1:4, 2:12}[generated]
        for mask, search in ((0,0), (TWIN,32)):
            record_flags = kind | search
            require(flags.setdefault((key, variant ^ mask), record_flags) == record_flags, 'ambiguous strict program class')
    return flags


def remap(original, selected):
    positions = defaultdict(deque)
    for i, (key, _, raw) in enumerate(original):
        positions[key, raw].append(i)
    final = list(original)
    replaced, parents = [], {}
    for key, new, raw in selected:
        validate_requested_variant(raw, new)
        require(positions[key, raw], 'unknown or excess duplicate strict request')
        pos = positions[key, raw].popleft()
        old = original[pos][1]
        require(new != old, 'strict request already uses this variant')
        for mask in (0, TWIN):
            ident = (key, new ^ mask)
            require(parents.setdefault(ident, old ^ mask) == old ^ mask, 'ambiguous canonical variant')
        final[pos] = (key, new, raw)
        replaced.append(pos)
    require(parents, 'empty strict delta')
    return final, replaced, parents


def catalog(original, original_known, selected, parents, order):
    entries = {(r[0], r[1]): r for r in original}
    require(len(entries) == len(original) and not entries.keys() & parents.keys(), 'duplicate driver variant')
    require(set(order) == set(parents) and len(order) == len(parents), 'missing or duplicate strict base/search record')
    old_counts = Counter((k, v) for k, v, _ in original_known)
    selected_counts = Counter((k, v) for k, v, _ in selected)
    removed = Counter()
    for (key, variant), count in selected_counts.items():
        removed[key, parents[key, variant]] += count
    amended = [(k, v, at, size, n - removed[k, v]) for k, v, at, size, n in original]
    for key, variant in order:
        owner = key, parents[key, variant]
        require(owner in entries, 'missing canonical driver variant')
        _, _, offset, size, pipelines = entries[owner]
        shader_pipelines = pipelines - old_counts[owner]
        require(shader_pipelines > 0, 'canonical graphics cache lacks proven pipelines')
        amended.append((key, variant, offset, size, shader_pipelines + selected_counts[key, variant]))
    return amended


def answer_data(payload):
    require(len(payload) >= 12, 'truncated program head')
    flags, count = struct.unpack_from('<IQ', payload)
    end = 12 + count * ANSWER.size
    require(flags in (0, 4, 12, 32, 36, 44) and 0 < count <= 1024 and end <= len(payload), 'invalid graphics or mesh fallback record')
    return flags, list(ANSWER.iter_unpack(payload[12:end])), end


def equivalent(old, new):
    flags, before, end = answer_data(old)
    other_flags, after, other_end = answer_data(new)
    require(flags == other_flags and end == other_end and old[end:] == new[other_end:],
            'shader flags, questions, stages or metadata differ')
    changes = []
    for (stage, desc, a, image), (stage2, desc2, b, image2) in zip(before, after):
        require((stage, desc, image) == (stage2, desc2, image2), 'answer coordinates differ')
        if a != b:
            require(not image and (a ^ b) & 128 == 0 and max(a & 127, b & 127) <= 6,
                    'strict variant changes a material binding')
            changes.append((stage, desc, a & 127))
    require(changes, 'no strict binding change')
    return changes


def generated_vertex(flags, stages):
    if not flags & 4:
        return None
    # translate_mesh_into emits task (optional), mesh, generated vertex, then optional fragment.
    tags = [vk for vk, _ in stages]
    compute = [32,32] if flags & 8 else [32]
    require(tags in (compute + [1], compute + [1,16]), 'invalid mesh fallback stage inventory')
    return tags.index(1)


def check_request(payload, raw, stages=None):
    flags, answers, end = answer_data(payload)
    if stages is None:
        stages = list(stage_records(payload))
    generated = generated_vertex(flags, stages)
    require(request_fallback_stage(raw) == generated, 'record class disagrees with captured mesh/task request')
    nanswers, nquestions = struct.unpack_from('<II', raw, 388)
    require(0 < nanswers <= 24 and 0 < nquestions <= 32, 'invalid captured binding counts')
    portable = []
    for stage, desc, dim, image in answers:
        require(stage != generated, 'generated fallback vertex cannot own an answer')
        require(stage < len(stages), 'answer exceeds its stage inventory')
        portable.append((stage - (generated is not None and stage > generated), desc, dim, image))
    requested, = struct.unpack_from('<Q', raw, 32)
    require(answers_hash(portable) == requested, 'record disagrees with captured portable variant')
    encoded = [stage << 28 | desc << 12 | image << 8 | dim for stage, desc, dim, image in portable]
    require(tuple(encoded) == struct.unpack_from(f'<{nanswers}I', raw, 396), 'record disagrees with captured answers')
    require(payload[end:end+8+nquestions] == struct.pack('<Q', nquestions) + raw[492:492+nquestions],
            'record disagrees with captured questions')


def stage_records(payload):
    _, _, pos = answer_data(payload)
    def take(count):
        nonlocal pos
        require(count <= len(payload) - pos, 'truncated stage data')
        start = pos
        pos += count
        return payload[start:pos]
    def length():
        return struct.unpack('<Q', take(8))[0]
    take(length())
    take(36)
    stages = length()
    require(0 < stages <= 8, 'invalid stage count')
    for _ in range(stages):
        _, vk = struct.unpack('<II', take(8))
        take(length() * 4)
        take(length())
        yield vk, take(length())
    require(pos == len(payload), 'unexpected stage tail')


def infos(payload):
    return (info for _, info in stage_records(payload))


# Decode opaque shader Info bytes using the public codec that writes the actual cache.
# The batch input contains just the descriptors whose dimensions would be aliased.
CHECK_FIXED = r'''
#include "program_info_wire.h"
#include <cstdio>
int main() {
    uint32_t head[3];
    while (std::fread(head, sizeof(uint32_t), 3, stdin) == 3) {
        if (!head[0] || head[0] > (256u << 20)) return 1;
        std::vector<uint8_t> bytes(head[0]);
        Shader::Info info;
        if (std::fread(bytes.data(), 1, bytes.size(), stdin) != bytes.size() ||
            !mkwvk::info_wire::read(bytes.data(), bytes.size(), info) ||
            head[1] >= info.texture_descriptors.size()) return 1;
        const auto& d = info.texture_descriptors[head[1]];
        if (d.count != 1 || !d.type_fixed || unsigned(d.type) != head[2]) return 1;
    }
    return std::ferror(stdin) ? 1 : 0;
}
'''


def verify_fixed(work, evidence):
    checker = work / 'check-fixed'
    flags = ['-I' + str(ROOT / folder) for folder in ('gpu/vk', 'gpu/compat', 'gpu/vk/compat', 'gpu/vk/eden')]
    subprocess.run(['clang++', '-std=c++23', '-w', *flags, '-x', 'c++', '-', '-o', str(checker)],
                   input=CHECK_FIXED.encode(), env=CLEAN_ENVIRONMENT(), check=True)
    evidence.seek(0)
    require(subprocess.run([str(checker)], stdin=evidence, env=CLEAN_ENVIRONMENT()).returncode == 0, 'invalid or non-fixed texture descriptor')


def locations(bank, index, stamp, keys, *, all_rows=False, identical_duplicates=False):
    indices = index.read_bytes()
    require(indices[:16] == struct.pack('<IIQ', 0x58495048, 1, stamp) and (len(indices)-16) % 20 == 0,
            'invalid program index')
    found = {}
    with bank.open('rb') as stream:
        require(stream.read(16) == struct.pack('<IIQ', 0x32505348, 0, stamp), 'invalid program bank')
        at = 16
        for key, size, kind in PROGRAM_ROW.iter_unpack(indices[16:]):
            require(0 < size <= 256 << 20, 'invalid program size')
            if all_rows or key in keys:
                require(key in keys, 'unexpected delta shader key')
                stream.seek(at)
                require(stream.read(20) == PROGRAM_ROW.pack(key, size, kind), 'program header differs from index')
                stored = stream.read(size)
                require(len(stored) == size, 'short program record')
                payload = MERGE['payload'](stored, kind)
                flags, = struct.unpack_from('<I', payload)
                require(flags == kind & ~16, 'program flags differ from index')
                ident = key, MERGE['variant'](payload)
                if ident in found:
                    require(identical_duplicates and read_plain(stream, found[ident]) == payload, 'conflicting shader variant')
                else:
                    found[ident] = (at + 20, size, kind)
            at += 20 + size
        require(at == os.fstat(stream.fileno()).st_size, 'incomplete program index')
    return found


def read_plain(stream, location):
    at, size, kind = location
    stream.seek(at)
    return MERGE['payload'](stream.read(size), kind)


def identity_env(environment):
    require(isinstance(environment, dict) and all(isinstance(k, str) and isinstance(v, str)
            and (k.startswith(('RX_VK_', 'HOS_', 'EDEN_')) or (k == 'RADV_DEBUG' and v == 'nongg'))
            for k, v in environment.items()), 'invalid target environment')
    require(environment.get('RX_VK_CAPTURE') == '0' and environment.get('RX_VK_GP_LAYOUT') == 'ps5'
            and environment.get('RX_VK_PROGRAM_CACHE_ZSTD') == '1', 'strict PS5 replay environment required')
    env = {k:v for k,v in CLEAN_ENVIRONMENT().items() if not k.startswith(('RX_', 'EDEN_', 'HOS_', 'HYRULE_'))}
    return dict(env, **environment)


def proof_environments(settings, completion, compiler):
    env = identity_env(settings)
    for name, value in completion['source_identity'].get('translation_options', {}).items():
        require(env.get(name) == value, 'strict replay translation option differs: ' + name)
    require(compiler['runtime_environment'] == {'RADV_DEBUG':'nongg'}, 'base compiler environment differs from pinned host ICD')
    driver_env = {**env, **compiler['runtime_environment'], **settings, 'RX_VK_LAZY_MODULES':'0',
                  'RX_VK_PIPELINE_PACK':'0', 'MESA_SHADER_CACHE_DISABLE':'true'}
    profile_tools = runpy.run_path(str(ROOT/'ps5/driver_profile.py'))
    require(profile_tools['from_environment'](driver_env) == compiler['pipeline_profile'], 'strict driver profile differs')
    return env, driver_env


def run(command, env):
    proc = subprocess.run(list(map(str, command)), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if proc.returncode:
        raise ValueError(f'{Path(command[0]).name} failed ({proc.returncode}): '+proc.stdout[-1500:])
    return proc.stdout


def combined_stats(base, cold, count, new_known, computes):
    require(cold['programs'] == count and cold['known_expected'] == cold['known_completed'] == new_known
            and cold['stamp'] == base['stamp'] and cold['compute_expected'] == cold['compute_completed'] == computes
            and cold['substituted_networks'] == cold['failed'] == cold['cache_misses'] == 0
            and cold['libraries_expected'] == cold['libraries_completed'] > 0
            and cold['pipelines'] == cold['libraries_completed'] + computes + new_known, 'incomplete strict driver cold proof')
    result = dict(base)
    for name in ['programs', 'libraries_expected', 'libraries_completed', 'compute_expected', 'compute_completed']:
        result[name] += cold[name]
    result['pipelines'] += cold['pipelines'] - new_known
    return result


def copied_without_header(source, destination):
    with source.open('rb') as src, destination.open('ab') as dst:
        src.seek(16)
        shutil.copyfileobj(src, dst, 4 << 20)


def write_json(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + '\n')
    path.chmod(0o666)


def program_manifest(text, size, bank, index):
    values = {'records': str(size), 'bank_sha256': bank, 'index_sha256': index}
    return ''.join(f'{line.split()[0]} {values[line.split()[0]]}\n' if line.split()[0] in values else line
                   for line in text.splitlines(keepends=True))


def compose(base, out, seed, profile, delta, requests, environment, program_tool, driver_tool, icd, *, coverage_inputs):
    api = runpy.run_path(str(ROOT / 'ps5/prepared_cache.py'))
    base, out, seed, delta = (Path(p).resolve() for p in (base, out, seed, delta))
    program_tool, driver_tool, icd = (Path(p).resolve() for p in (program_tool, driver_tool, icd))
    require(not out.exists() and not out.is_relative_to(base) and not out.is_relative_to(delta),
            'select a fresh independent output directory')
    require(isinstance(coverage_inputs, dict) and set(coverage_inputs) == {'requests','plans','rows'},
            'full selection requests, plans and rows are required')
    coverage_inputs = {name:Path(path).resolve() for name,path in coverage_inputs.items()}
    require(all(path.is_file() for path in coverage_inputs.values()), 'complete selection input files are missing')
    seal_bytes = (base/'completion.json').read_bytes()
    driver_bytes = (base/'driver.manifest.json').read_bytes()
    completion = api['validate_inputs'](base, seed, profile)
    require(json.loads(seal_bytes) == completion and digest(driver_bytes) == completion['files']['driver.manifest.json']['sha256'],
            'base manifests changed during validation')
    base_driver = json.loads(driver_bytes)
    compiler = base_driver['compiler']
    require(MARKER not in compiler and PROOF not in completion['files'], 'supply original single-producer base')
    stamp = int(completion['programs']['stamp'], 16)
    settings = json.loads(Path(environment).read_bytes())
    env, driver_env = proof_environments(settings, completion, compiler)
    profile_values = {}
    for line in Path(profile).read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            profile_values[key] = value
    require(profile_values.get('RX_VK_CAPTURE', '0') == '0', 'profile requests incompatible capture behavior')
    profile_values.setdefault('RX_VK_GP_TABLE','1')
    profile_values.update(RX_VK_GP_LAYOUT='ps5', RX_VK_PROGRAM_CACHE_ZSTD='1', RX_VK_GPL='1', RX_VK_CAPTURE='0')
    require(all(profile_values.get(k) == v for k,v in settings.items()), 'replay environment differs from selected profile')
    program_sha = file_record(program_tool)['sha256']
    target = json.loads(run([program_tool, '--identity'], env).splitlines()[-1])
    require(target == completion['target_identity'], 'program compiler target differs from sealed base')
    require(file_record(icd)['sha256'] == compiler['library_sha256'], 'driver library differs from sealed base')
    driver_build = json.loads((driver_tool.parent/'frontend-build.json').read_bytes())
    driver_sha = file_record(driver_tool)['sha256']
    require(driver_build['executable_sha256'] == driver_sha and driver_build['recipe_sha256'] == base_driver['recipe_sha256'],
            'driver frontend differs from build proof')

    original = known_rows(base/KNOWN)
    selected = known_rows(delta/KNOWN)
    new_known, positions, parents = remap(original, selected)
    request_data = struct.pack('<8sQ', b'OBSTATE1', len(selected)) + b''.join(r[2] for r in selected)
    require(Path(requests).read_bytes() == request_data, 'request input does not match mapped strict states')
    keys = {key for key, _ in parents}
    with tempfile.TemporaryDirectory(prefix='.strict-binding-', dir=out.parent) as temp:
        work = Path(temp)
        snapshot = work/'delta-cache'
        snapshot.mkdir()
        for name in (BANK, INDEX):
            shutil.copyfile(delta/'cache'/name, snapshot/name)
        delta_bank, delta_index = snapshot/BANK, snapshot/INDEX
        additional = locations(delta_bank, delta_index, stamp, keys, all_rows=True)
        require(additional.keys() == parents.keys(), 'strict records missing or duplicate')
        old_rows = catalog_rows(base/CATALOG, stamp)
        rows = catalog(old_rows, original, selected, parents, list(additional))
        additions = rows[len(old_rows):]
        old = base_driver['statistics']
        require(sum(r[-1] for r in old_rows) == old['pipelines'], 'base catalog pipeline total differs')

        replay = work/'replay'
        replay.mkdir()
        (replay/'cache').mkdir()
        (replay/'hyrule_shaders.bin').symlink_to(seed)
        source = work/'requests.bin'
        source.write_bytes(request_data)
        run([program_tool, '--states', replay, source], env)
        require(known_rows(replay/KNOWN) == selected, 'native replay differs from supplied request mappings')
        emitted = locations(replay/'cache'/BANK, replay/'cache'/INDEX, stamp, keys, all_rows=True, identical_duplicates=True)
        require(emitted.keys() == additional.keys(), 'native replay shader IDs differ from supplied delta')
        stage = work/'package'
        stage.mkdir()
        for name in (*api['PROGRAM_FILES'], PACK):
            shutil.copyfile(base/name, stage/name)
        original_programs = locations(stage/BANK, stage/INDEX, stamp, keys)
        require(not original_programs.keys() & parents.keys(), 'strict variant already in original bank')
        classes = expected_flags(selected)
        compute_stages = 0
        states = defaultdict(list)
        for k, v, raw in selected:
            states[k, v].append(raw)
        with (stage/BANK).open('rb') as old_stream, delta_bank.open('rb') as new_stream, \
             (replay/'cache'/BANK).open('rb') as emitted_stream, tempfile.TemporaryFile() as evidence:
            for (key, variant), loc in additional.items():
                parent = key, parents[key, variant]
                require(parent in original_programs, 'canonical program missing')
                actual = read_plain(new_stream, loc)
                require(actual == read_plain(emitted_stream, emitted[key, variant]), 'delta differs from actual target translation')
                changes = equivalent(read_plain(old_stream, original_programs[parent]), actual)
                flags, _, _ = answer_data(actual)
                require(flags == classes[key, variant], 'strict variant class differs from captured requests')
                stages = list(stage_records(actual))
                compute_stages += generated_vertex(flags, stages) or 0
                for stage_index, desc, dimension in changes:
                    require(stage_index < len(stages), 'answer stage exceeds inventory')
                    info = stages[stage_index][1]
                    evidence.write(struct.pack('<III',len(info),desc,dimension))
                    evidence.write(info)
                for raw in states[key, variant ^ (TWIN if flags & 32 else 0)]:
                    check_request(actual, raw, stages)
            verify_fixed(work, evidence)
        # Verify exactly the unique records which will be appended, including their stored headers.
        for name in (BANK, INDEX):
            shutil.copyfile(snapshot/name, replay/'cache'/name)
        read_log = run([program_tool, '--verify', replay], env)
        require(f'VERIFY records={len(additional)} ' in read_log and 'failed=0' in read_log, 'incomplete native program proof')
        probe = replay/'prepared'
        probe.mkdir()
        (probe/PACK).symlink_to(stage/PACK)
        (probe/KNOWN).write_bytes(known_bytes(selected))
        cold_index = catalog_bytes(additions, stamp)
        (probe/CATALOG).write_bytes(cold_index)
        (work/'cold').mkdir()
        driver_env['MESA_SHADER_CACHE_DIR'] = str(work/'cold')
        driver_env.pop('HYRULE_DRIVER_POOL', None)
        driver_env.pop('HYRULE_DRIVER_PROGRAM_ROOT', None)
        cold_log = run([driver_tool, icd, replay, '--verify-sample', '0'], driver_env)
        cold = json.loads(cold_log.splitlines()[-1])
        require(f'driver cache proof reused=0 freshly_checked={len(additional)}\n' in cold_log, 'cold verification was incomplete or reused')
        require(file_record(program_tool)['sha256'] == program_sha and file_record(driver_tool)['sha256'] == driver_sha
                and file_record(icd)['sha256'] == compiler['library_sha256'], 'tool or ICD changed during replay')
        stats = combined_stats(old, cold, len(additions), len(selected), compute_stages)
        require(sum(r[-1] for r in rows) == stats['pipelines'], 'cold pipeline coverage disagrees with catalog')

        for name in (BANK, INDEX):
            copied_without_header(snapshot/name, stage/name)
        (stage/'programs.manifest').write_text(program_manifest((stage/'programs.manifest').read_text(),
            stats['programs'], file_record(stage/BANK)['sha256'], file_record(stage/INDEX)['sha256']))
        (stage/KNOWN).write_bytes(known_bytes(new_known))
        (stage/CATALOG).write_bytes(catalog_bytes(rows, stamp))
        proof = {
            'schema': 2 if compute_stages else 1,
            'policy': 'strict-fixed-dimension-fallback-v2' if compute_stages else 'strict-fixed-dimension-graphics-v1',
            'base_completion': seal_bytes.decode(),
            'base_driver': driver_bytes.decode(),
            'base_completion_sha256': digest(seal_bytes),
            'rows': [[pos, original[pos][1]] for pos in positions],
            'source_requests_sha256': digest(request_data),
            'delta_files': {name:file_record(snapshot/name) for name in (BANK, INDEX)},
            'delta_known_sha256': digest(known_bytes(selected)), 'cold_catalog_sha256': digest(cold_index),
            'environment': settings, 'target_identity':target, 'program_frontend_sha256':program_sha,
            'driver_frontend_sha256':driver_sha, 'library_sha256':compiler['library_sha256'],
            'recipe_sha256':driver_build['recipe_sha256'], 'cold_log':cold_log, 'read_log':read_log,
            'composed_inputs': {name:file_record(stage/name) for name in (BANK, INDEX, KNOWN, CATALOG, PACK, 'programs.manifest')},
        }
        write_json(stage/PROOF, proof)
        publish = runpy.run_path(str(ROOT/'ps5/offline_cache.py'))['publish']
        publish(stage, stats, dict(compiler, **{MARKER:file_record(stage/PROOF)['sha256']}))
        drv = json.loads((stage/'driver.manifest.json').read_bytes())
        drv['files'][PROOF] = file_record(stage/PROOF)
        drv['verification'] = 'Original sealed compiler proof plus separate strict graphics replay and cold driver proof in '+PROOF
        write_json(stage/'driver.manifest.json', drv)
        api['seal'](stage, seed, profile, target, coverage_inputs=coverage_inputs)
        for item in stage.iterdir():
            item.chmod(0o666)
        stage.chmod(0o777)
        require(not out.exists(), 'output already exists')
        stage.rename(out)
    return stats


def verify_composition(directory, driver):
    """Check that the proof describes these exact installed artifacts and historical requests."""
    compiler = driver['compiler']
    proof_path = directory/PROOF
    require(PROOF in driver['files'] and proof_path.is_file() and compiler.get(MARKER) == file_record(proof_path)['sha256'],
            'strict composition proof is absent or mismatched')
    proof = json.loads(proof_path.read_bytes())
    require((proof['schema'],proof['policy']) in ((1,'strict-fixed-dimension-graphics-v1'),(2,'strict-fixed-dimension-fallback-v2')),
            'unknown strict composition policy')
    base = json.loads(proof['base_completion'])
    previous = json.loads(proof['base_driver'])
    proof_environments(proof['environment'], base, previous['compiler'])
    files = base['files']
    require(digest(proof['base_completion'].encode()) == proof['base_completion_sha256'] and
            digest(proof['base_driver'].encode()) == files['driver.manifest.json']['sha256'] and
            MARKER not in previous['compiler'], 'invalid original driver proof')
    require(proof['target_identity'] == base['target_identity'] and
            proof['target_identity']['cache_stamp'] == driver['program_stamp'] == previous['program_stamp'] and
            proof['recipe_sha256'] == previous['recipe_sha256'] == driver['recipe_sha256'] and
            proof['library_sha256'] == previous['compiler']['library_sha256'], 'mixed strict target identity')
    for name in ('program_frontend_sha256','driver_frontend_sha256'):
        value = proof[name]
        require(isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value),
                'invalid strict frontend identity')
    expect_compiler = dict(previous['compiler'])
    expect_compiler[MARKER] = compiler[MARKER]
    inputs = proof['composed_inputs']
    for name in (BANK, INDEX, KNOWN, CATALOG, PACK, 'programs.manifest'):
        require(inputs[name] == file_record(directory/name), 'composed input differs: '+name)
    require(inputs[PACK] == files[PACK], 'original packed driver data changed')
    original_manifest = program_manifest((directory/'programs.manifest').read_text(), previous['statistics']['programs'],
                                         files[BANK]['sha256'], files[INDEX]['sha256'])
    require(digest(original_manifest.encode()) == previous['program_manifest_sha256'] == files['programs.manifest']['sha256'],
            'original program manifest differs')
    for name in ('hyrule_programs.meta.bin','hyrule_programs.meta.idx'):
        require(file_record(directory/name) == files[name], 'original compute metadata changed')
    expect_compiler['program_inputs'] = {name:(inputs[name] if name in inputs else files[name])['sha256']
                                        for name in (BANK,INDEX,'hyrule_programs.meta.bin','hyrule_programs.meta.idx',KNOWN)}
    require(expect_compiler == compiler, 'base compiler proof or composed input inventory differs')
    for name in (BANK, INDEX):
        with (directory/name).open('rb') as src:
            header = src.read(16)
            base_hash = hashlib.sha256(header)
            remaining = files[name]['size'] - len(header)
            require(remaining >= 0, 'short base input')
            while remaining:
                chunk = src.read(min(4 << 20, remaining))
                require(chunk, 'truncated base input')
                base_hash.update(chunk)
                remaining -= len(chunk)
            suffix_hash = hashlib.sha256(header)
            for block in iter(lambda:src.read(4 << 20), b''):
                suffix_hash.update(block)
        require(base_hash.hexdigest() == files[name]['sha256'] and
                proof['delta_files'][name] == {'sha256':suffix_hash.hexdigest(),'size':16+inputs[name]['size']-files[name]['size']},
                'base prefix or strict delta differs')
    stamp = int(driver['program_stamp'], 16)
    known = known_rows(directory/KNOWN)
    original = list(known)
    selected, positions = [], set()
    for pos, old in proof['rows']:
        require(type(pos) is int and 0 <= pos < len(known) and pos not in positions, 'invalid original state mapping')
        positions.add(pos)
        key, new, raw = known[pos]
        original[pos] = key, old, raw
        selected.append((key, new, raw))
    require(digest(known_bytes(original)) == files[KNOWN]['sha256'] and digest(known_bytes(selected)) == proof['delta_known_sha256'],
            'original or selected state mappings differ')
    require(digest(struct.pack('<8sQ', b'OBSTATE1', len(selected)) + b''.join(r[2] for r in selected)) ==
            proof['source_requests_sha256'], 'captured request inventory changed')
    final_known, _, parents = remap(original, selected)
    require(final_known == known, 'strict state mapping changed')
    rows = catalog_rows(directory/CATALOG, stamp)
    count = len(parents)
    require(0 < count < len(rows), 'invalid alias count')
    removed = Counter((k, parents[k, v]) for k, v, _ in selected)
    original_rows = [(k, v, at, size, n + removed[k, v]) for k, v, at, size, n in rows[:-count]]
    require(digest(catalog_bytes(original_rows, stamp)) == files[CATALOG]['sha256'], 'original driver catalog changed')
    order = [(r[0],r[1]) for r in rows[-count:]]
    require(catalog(original_rows, original, selected, parents, order) == rows and
            digest(catalog_bytes(rows[-count:], stamp)) == proof['cold_catalog_sha256'], 'strict driver aliases differ from proof')
    require(f'driver cache proof reused=0 freshly_checked={count}\n' in proof['cold_log'] and
            f'VERIFY records={count} ' in proof['read_log'] and 'failed=0' in proof['read_log'], 'missing fresh native checks')
    classes = expected_flags(selected)
    with (directory/INDEX).open('rb') as index:
        index.seek(files[INDEX]['size'])
        delta_rows = list(PROGRAM_ROW.iter_unpack(index.read()))
    require(len(delta_rows) == count, 'strict program count differs')
    computes = 0
    for (key, _, kind), ident in zip(delta_rows, order):
        flags = kind & ~16
        require(ident[0] == key and classes[ident] == flags, 'strict program class differs from captured requests')
        if flags & 4:
            computes += 2 if flags & 8 else 1
    require(bool(computes) == (proof['schema'] == 2), 'strict composition policy differs from fallback inventory')
    stats = combined_stats(previous['statistics'], json.loads(proof['cold_log'].splitlines()[-1]), count, len(selected), computes)
    require(stats == driver['statistics'] and stats['pipelines'] == sum(r[-1] for r in rows)
            and all(value == stats.get(key, 0) for key,value in driver['coverage'].items()), 'composed coverage differs')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('base','out','seed','profile','delta','requests','environment','program-tool','driver-tool','icd'):
        parser.add_argument('--'+name, type=Path, required=True)
    for name in ('requests','plans','rows'):
        parser.add_argument('--coverage-'+name, type=Path, required=True, help='Full reference inventory for the selection check')
    args = vars(parser.parse_args())
    coverage = {name:args.pop('coverage_'+name) for name in ('requests','plans','rows')}
    print(json.dumps(compose(**args, coverage_inputs=coverage), sort_keys=True))


if __name__ == '__main__':
    main()
