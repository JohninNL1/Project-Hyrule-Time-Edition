"""Attest the source of shipped PS5 graphics-state requests."""
import argparse
from dataclasses import dataclass
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
RECIPE = 'contrib/pmwork-personal-fritchii-recipe-plain.bin.xz'
# Upstream #2134 documents these records as deliberately unbound plain recipes.
RECIPE_ARCHIVE_SHA256 = '6e10a1842d2d63bbb730e12f27b95d7b07322bbd0ce1e4925f897a0782b7b2b6'
RECIPE_NOTE_SHA256 = '7280d4ca88e83ecb8aa28c379e89ab475a2631d084d13919fffdc979ecd9d54e'
HEADER = struct.Struct('<8sQ')
REQUEST_SIZE = 528


def require(condition, reason):
    if not condition:
        raise ValueError('state provenance: ' + reason)


def record(data):
    return {'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def file_record(path):
    with Path(path).open('rb') as stream:
        size = os.fstat(stream.fileno()).st_size
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        return {'size': size, 'sha256': digest}


def normalized(data):
    return data.replace(b'\r\n', b'\n')


@dataclass(frozen=True)
class Product:
    merged: bytes
    graphics: list
    flags: bytes
    identity: dict


def shipped_product(root):
    root = Path(root)
    script = root / 'nx2/pipeline_states.py'
    script_bytes = normalized(script.read_bytes())
    pipeline = {'__file__': str(script), '__name__': 'state_provenance_pipeline'}
    exec(compile(script_bytes, str(script), 'exec'), pipeline)
    directory = root / 'assets/pipeline_states'
    names, lists, archives = [], [], {}
    source_identity = hashlib.sha256()
    recipe = None
    for path in map(Path, pipeline['sources'](str(directory))):
        name = path.relative_to(directory).as_posix()
        contents = path.read_bytes()
        entry = record(contents)
        if name == RECIPE:
            note = Path(pipeline['note_path'](str(path)))
            require(note.is_file(), 'missing plain recipe provenance note')
            note_entry = record(normalized(note.read_bytes()))
            require(entry['sha256'] == RECIPE_ARCHIVE_SHA256 and note_entry['sha256'] == RECIPE_NOTE_SHA256,
                    'plain recipe provenance differs from the reviewed source')
            recipe = {'archive': name, 'note': note.relative_to(directory).as_posix(), **note_entry}
        archives[name] = entry
        # Match prepared_cache.known_state_identity using the same bytes as the merge.
        source_identity.update(name.encode())
        source_identity.update(bytes.fromhex(entry['sha256']))
        try:
            source = lzma.decompress(contents) if contents.startswith(pipeline['XZ_MAGIC']) else contents
        except lzma.LZMAError as error:
            raise ValueError('state provenance: damaged state archive ' + name) from error
        names.append(name)
        lists.append(pipeline['parse'](source, str(path), strict=True))

    source_identity.update(script_bytes)
    lists, lost = pipeline['as_v2'](lists)
    merged, graphics, kinds = [], [], bytearray()
    seen = set()
    for name, rows in zip(names, lists):
        for row in rows:
            if row in seen:
                continue
            seen.add(row)
            merged.append(row)
            if pipeline['kind'](row) != 0:
                continue
            graphics.append(row)
            plain = name == RECIPE
            if plain:
                require(struct.unpack_from('<Q', row, 32)[0] == 0 and
                        struct.unpack_from('<II', row, 408) == (0, 0), 'plain recipe contains a binding variant')
            kinds.append(int(plain))
    packed = pipeline['pack'](merged)
    require(packed.startswith(pipeline['MAGIC2']) and 0 < len(graphics) <= 1000000,
            'expected a complete HKSTATE2 graphics inventory')
    flags = HEADER.pack(b'OBPROV01', len(graphics)) + kinds
    count = kinds.count(1)
    identity = {
        'schema': 1,
        'known_state_sources_sha256': source_identity.hexdigest(),
        'classifier_sha256': record(normalized(Path(__file__).read_bytes()))['sha256'],
        'merge_script_sha256': record(script_bytes)['sha256'],
        'archives': archives,
        'plain_recipe': recipe,
        'merged': record(packed),
        'flags': record(flags),
        'coverage': {'states': len(graphics), 'plain_recipe': count, 'captured_or_unknown': len(graphics) - count},
        'legacy_rows_dropped_by_merge': lost,
    }
    return Product(packed, graphics, flags, identity)


def check_order(requests, graphics):
    count = len(graphics)
    require(requests[:HEADER.size] == HEADER.pack(b'OBSTATE1', count) and
            len(requests) == HEADER.size + REQUEST_SIZE * count, 'request inventory differs from the shipped merge')
    for ordinal, source in enumerate(graphics):
        at = HEADER.size + REQUEST_SIZE * ordinal
        row = requests[at:at + REQUEST_SIZE]
        # The device exporter resolves formats. The other typed fields keep
        # their source bytes even where their offsets move around those formats.
        require(row[:48] == source[:48] and row[104:384] == source[128:408] and
                row[388:524] == source[408:544], f'request source order or static fields differ at row {ordinal}')


def export_states(exporter, icd, source, output, env):
    clean = runpy.run_path(str(ROOT / 'ps5/offline_driver.py'))['clean_environment'](env)
    clean.update(RADV_DEBUG='nongg', MESA_SHADER_CACHE_DISABLE='true',
                 MESA_SHADER_CACHE_DIR=str(output.parent / 'mesa'))
    subprocess.run([str(exporter), str(icd), str(output.parent), '--export-states', str(source), str(output)],
                   env=clean, check=True)


def atomic_write(path, data):
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix='.state-provenance-', dir=path.parent) as temp:
        candidate = Path(temp) / path.name
        candidate.write_bytes(data)
        candidate.replace(path)


def generate(requests, flags, proof, *, exporter, icd, env=None, root=ROOT):
    product = shipped_product(root)
    exporter, icd = Path(exporter).resolve(strict=True), Path(icd).resolve(strict=True)
    requests, flags, proof = (Path(path).resolve() for path in (requests, flags, proof))
    root = Path(root).resolve()
    directory = root / 'assets/pipeline_states'
    sources = {requests, exporter, icd, root / 'nx2/pipeline_states.py'}
    sources.update((directory / name).resolve() for name in product.identity['archives'])
    if recipe := product.identity['plain_recipe']:
        sources.add((directory / recipe['note']).resolve())
    require(flags != proof and flags not in sources and proof not in sources,
            'provenance outputs must be distinct from each other and their inputs')
    captured = requests.read_bytes()
    check_order(captured, product.graphics)
    tools = {'exporter': file_record(exporter), 'icd': file_record(icd)}
    with tempfile.TemporaryDirectory(prefix='state-provenance-export-') as temp:
        folder = Path(temp)
        merged, resolved = folder / 'merged.bin', folder / 'resolved.bin'
        merged.write_bytes(product.merged)
        export_states(exporter, icd, merged, resolved, env)
        require(resolved.read_bytes() == captured, 'requests differ from the full native export')
        require(tools == {'exporter': file_record(exporter), 'icd': file_record(icd)},
                'native exporter or pinned ICD changed')
    data = dict(product.identity, requests=record(captured), **tools)
    atomic_write(flags, product.flags)
    atomic_write(proof, (json.dumps(data, sort_keys=True, indent=2) + '\n').encode())
    return data


def validate_sealed(flags, proof, *, requests_sha256, count, root=ROOT):
    """Revalidate the archive derivation against the earlier exact native export."""
    product = shipped_product(root)
    require(Path(flags).read_bytes() == product.flags, 'derived source flags differ')
    require(type(count) is int and count == len(product.graphics) and isinstance(requests_sha256, str) and
            re.fullmatch('[0-9a-f]{64}', requests_sha256), 'sealed request identity differs')
    data = json.loads(Path(proof).read_text())
    require(isinstance(data, dict), 'invalid sealed provenance report')
    expected = dict(product.identity, requests={'size': HEADER.size + REQUEST_SIZE * count, 'sha256': requests_sha256})
    for name in ('exporter', 'icd'):
        tool = data.get(name)
        require(isinstance(tool, dict) and type(tool.get('size')) is int and tool['size'] > 0 and
                isinstance(tool.get('sha256'), str) and re.fullmatch('[0-9a-f]{64}', tool['sha256']),
                'native export tool identity is incomplete')
        expected[name] = tool
    require(data == expected, 'sealed provenance differs from the shipped archives or exported requests')
    return data


def validate(requests, flags, proof, *, root=ROOT):
    data = Path(requests).read_bytes()
    require(len(data) >= HEADER.size and data.startswith(b'OBSTATE1') and
            (len(data) - HEADER.size) % REQUEST_SIZE == 0, 'invalid exported request file')
    _, count = HEADER.unpack_from(data)
    require(len(data) == HEADER.size + REQUEST_SIZE * count, 'truncated exported requests')
    return validate_sealed(flags, proof, requests_sha256=record(data)['sha256'], count=count, root=root)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('requests', 'flags', 'proof', 'exporter', 'icd'):
        parser.add_argument('--' + name, type=Path, required=True)
    data = generate(**vars(parser.parse_args()))
    print(json.dumps(data['coverage'], sort_keys=True))


if __name__ == '__main__':
    main()
