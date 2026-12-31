"""Build and verify the on-demand SHA-256 tables for prepared PS5 caches."""
import hashlib
import os
from pathlib import Path
import re
import struct
import tempfile


FILES = ('records.manifest', 'hyrule_programs.records.sha256', 'hyrule_driver.records.sha256')
TABLE_HEADER = struct.Struct('<8sQQQ32s')
TABLE_RECORD = struct.Struct('<QQ32s')
PROGRAM_HEADER = struct.Struct('<IIQ')
PROGRAM_RECORD = struct.Struct('<QQI')
DRIVER_HEADER = struct.Struct('<8sQII16s')
DRIVER_INDEX_HEADER = struct.Struct('<8sQQ')
DRIVER_RECORD = struct.Struct('<5Q')
MAX_RECORDS = 1_000_000
CHUNK_BYTES = 4 << 20

PROGRAM_MANIFEST = re.compile(
    rb'HYRULE_PROGRAM_BANK_2\ncache_stamp ([0-9a-f]{16})\n'
    rb'seed_programs ([0-9]+)\nseed_stages ([0-9]+)\nseed_sha256 ([0-9a-f]{64})\n'
    rb'records ([0-9]+)\nfailed 0\nskipped 0\ncapped 0\n'
    rb'bank_sha256 ([0-9a-f]{64})\nindex_sha256 ([0-9a-f]{64})\n'
    rb'metadata_sha256 [0-9a-f]{64}\nmetadata_index_sha256 [0-9a-f]{64}\ncomplete 1\n'
)
DRIVER_MANIFEST = re.compile(
    rb'HYRULE_DRIVER_CACHE_1\nprogram_stamp ([0-9a-f]{16})\n'
    rb'archive_sha256 [0-9a-f]{64}\nrecipe_sha256 [0-9a-f]{64}\n'
    rb'program_manifest_sha256 ([0-9a-f]{64})\n'
    rb'pack_sha256 ([0-9a-f]{64})\nindex_sha256 ([0-9a-f]{64})\n'
    rb'libraries_expected ([0-9]+)\nlibraries_completed ([0-9]+)\n'
    rb'compute_expected ([0-9]+)\ncompute_completed ([0-9]+)\n'
    rb'failed 0\nskipped 0\ncapped 0\ncomplete 1\n'
)


def _read_at_most(path, size):
    with path.open('rb') as stream:
        return stream.read(size + 1)


def _seed_size(seed, programs, stages, expected_digest):
    with seed.open('rb') as stream:
        header = stream.read(16)
        if len(header) != 16 or header[:8] != b'HKSEED01' or struct.unpack('<II', header[8:]) != (programs, stages):
            raise ValueError('owner seed inventory differs')
        digest = hashlib.sha256(header)
        for block in iter(lambda: stream.read(CHUNK_BYTES), b''):
            digest.update(block)
        if digest.hexdigest().encode() != expected_digest:
            raise ValueError('owner seed content differs')
        return stream.tell()


def _payload_hash(stream, remaining, full_digest, first=b''):
    digest = hashlib.sha256(first)
    full_digest.update(first)
    while remaining:
        block = stream.read(min(CHUNK_BYTES, remaining))
        if not block:
            raise ValueError('prepared record is truncated')
        digest.update(block)
        full_digest.update(block)
        remaining -= len(block)
    return digest.digest()


def _program_table(directory, stamp, count, bank_digest, index_digest):
    index_size = PROGRAM_HEADER.size + count * PROGRAM_RECORD.size
    index = _read_at_most(directory / 'hyrule_programs.zst.idx', index_size)
    if len(index) != index_size or index[:PROGRAM_HEADER.size] != PROGRAM_HEADER.pack(0x58495048, 1, stamp):
        raise ValueError('program index header or count differs')
    if hashlib.sha256(index).hexdigest().encode() != index_digest:
        raise ValueError('program index content differs')
    with (directory / 'hyrule_programs.zst.bin').open('rb') as bank:
        bank_size = os.fstat(bank.fileno()).st_size
        header = bank.read(PROGRAM_HEADER.size)
        if header != PROGRAM_HEADER.pack(0x32505348, 0, stamp):
            raise ValueError('program bank header differs')
        digest = hashlib.sha256(header)
        table = bytearray(TABLE_HEADER.pack(b'OBRHASH1', stamp, bank_size, count, bytes.fromhex(bank_digest.decode())))
        for index_offset in range(PROGRAM_HEADER.size, index_size, PROGRAM_RECORD.size):
            indexed = index[index_offset:index_offset + PROGRAM_RECORD.size]
            record = bank.read(PROGRAM_RECORD.size)
            if record != indexed:
                raise ValueError('program index names a different record')
            _, size, kind = PROGRAM_RECORD.unpack(record)
            offset = bank.tell()
            if not 0 < size <= 256 << 20 or kind & ~127 or size > bank_size - offset:
                raise ValueError('invalid program record bounds')
            digest.update(record)
            table.extend(TABLE_RECORD.pack(offset, size, _payload_hash(bank, size, digest)))
        if bank.tell() != bank_size or bank.read(1):
            raise ValueError('program index does not cover the whole bank')
        if digest.hexdigest().encode() != bank_digest:
            raise ValueError('program bank content differs')
    return table


def _driver_intervals(directory, stamp, index_digest):
    with (directory / 'hyrule_driver.pack.idx').open('rb') as index:
        header = index.read(DRIVER_INDEX_HEADER.size)
        magic, kept, count = DRIVER_INDEX_HEADER.unpack(header)
        if magic != b'OBDIX001' or kept != stamp or not 0 < count <= MAX_RECORDS:
            raise ValueError('driver index header or count differs')
        size = count * DRIVER_RECORD.size
        records = index.read(size + 1)
        if len(records) != size:
            raise ValueError('driver index size differs')
        digest = hashlib.sha256(header)
        digest.update(records)
        if digest.hexdigest().encode() != index_digest:
            raise ValueError('driver index content differs')
    keys, intervals = set(), {}
    for key, variant, offset, size, pipelines in DRIVER_RECORD.iter_unpack(records):
        if not 32 <= size <= 64 << 20 or not pipelines or (key, variant) in keys:
            raise ValueError('invalid or duplicate driver record')
        keys.add((key, variant))
        if intervals.setdefault(offset, size) != size:
            raise ValueError('driver alias has different record bounds')
    return sorted(intervals.items())


def _driver_table(directory, stamp, pack_digest, index_digest):
    intervals = _driver_intervals(directory, stamp, index_digest)
    with (directory / 'hyrule_driver.pack').open('rb') as pack:
        pack_size = os.fstat(pack.fileno()).st_size
        header = pack.read(DRIVER_HEADER.size)
        magic, kept, vendor, device, uuid = DRIVER_HEADER.unpack(header)
        if magic != b'OBDRV001' or kept != stamp:
            raise ValueError('driver pack header differs')
        digest = hashlib.sha256(header)
        table = bytearray(TABLE_HEADER.pack(b'OBRHASH1', stamp, pack_size, len(intervals), bytes.fromhex(pack_digest.decode())))
        identity = struct.pack('<III16s', 1, vendor, device, uuid)
        for offset, size in intervals:
            if offset != pack.tell() or size > pack_size - offset:
                raise ValueError('driver records overlap, leave a gap or exceed the pack')
            blob_header = pack.read(32)
            if len(blob_header) != 32 or blob_header[4:] != identity or not 32 <= struct.unpack_from('<I', blob_header)[0] <= size:
                raise ValueError('driver Vulkan record identity differs')
            table.extend(TABLE_RECORD.pack(offset, size, _payload_hash(pack, size - 32, digest, blob_header)))
        if pack.tell() != pack_size or pack.read(1):
            raise ValueError('driver index does not cover the whole pack')
        if digest.hexdigest().encode() != pack_digest:
            raise ValueError('driver pack content differs')
    return table


def _expected_files(directory, seed):
    program_manifest = _read_at_most(directory / 'programs.manifest', 2048)
    driver_manifest = _read_at_most(directory / 'driver.manifest', 2048)
    program = PROGRAM_MANIFEST.fullmatch(program_manifest)
    driver = DRIVER_MANIFEST.fullmatch(driver_manifest)
    if program is None:
        raise ValueError('incomplete or malformed program manifest')
    if driver is None:
        raise ValueError('incomplete or malformed driver manifest')
    stamp_hex, programs, stages, seed_digest, count, bank_digest, program_index_digest = program.groups()
    driver_stamp, bound_program, pack_digest, driver_index_digest, le, lc, ce, cc = driver.groups()
    program_digest = hashlib.sha256(program_manifest).hexdigest()
    if driver_stamp != stamp_hex or bound_program != program_digest.encode():
        raise ValueError('driver manifest names a different program inventory')
    le, lc, ce, cc = map(int, (le, lc, ce, cc))
    if not le or not ce or le != lc or ce != cc:
        raise ValueError('incomplete driver coverage')
    stamp = int(stamp_hex, 16)
    programs, stages, count = map(int, (programs, stages, count))
    if not programs or not stages or not 0 < count <= MAX_RECORDS:
        raise ValueError('incomplete program inventory')

    seed_size = _seed_size(seed, programs, stages, seed_digest)
    program_table = _program_table(directory, stamp, count, bank_digest, program_index_digest)
    driver_table = _driver_table(directory, stamp, pack_digest, driver_index_digest)
    manifest = (
        'HYRULE_RECORD_HASHES_1\n'
        f'program_stamp {stamp:016x}\n'
        f'program_manifest_sha256 {program_digest}\n'
        f'driver_manifest_sha256 {hashlib.sha256(driver_manifest).hexdigest()}\n'
        f'seed_bytes {seed_size}\n'
        f'program_hashes_sha256 {hashlib.sha256(program_table).hexdigest()}\n'
        f'driver_hashes_sha256 {hashlib.sha256(driver_table).hexdigest()}\n'
        'complete 1\n'
    ).encode('ascii')
    return manifest, program_table, driver_table


def generate(directory, seed):
    """Verify the original bank and pack, then install the tables and their manifest."""
    directory = Path(directory)
    try:
        artifacts = _expected_files(directory, Path(seed))
        with tempfile.TemporaryDirectory(prefix='.record-hashes-', dir=directory) as temporary:
            staging = Path(temporary)
            for name, contents in zip(FILES, artifacts):
                path = staging / name
                path.write_bytes(contents)
                path.chmod(0o666)
            for name in (*FILES[1:], FILES[0]):
                (staging / name).replace(directory / name)
    except (OSError, struct.error) as error:
        raise ValueError(f'prepared record hashes could not be generated: {error}') from error


def validate(directory, seed):
    """Check every table entry against its original source bytes and manifest."""
    directory = Path(directory)
    try:
        for name, expected in zip(FILES, _expected_files(directory, Path(seed))):
            path = directory / name
            if path.is_symlink() or _read_at_most(path, len(expected)) != expected:
                raise ValueError('prepared record hash artifact differs: ' + name)
    except (OSError, struct.error) as error:
        raise ValueError(f'prepared record hashes are invalid: {error}') from error
