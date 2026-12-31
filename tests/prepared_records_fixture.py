"""Source banks and I/O accounting shared by the native prepared-cache fixtures."""
import hashlib
from pathlib import Path
import runpy
import struct

ROOT = Path(__file__).resolve().parents[1]
STAMP = 0x1234
UUID = bytes(range(16))
VULKAN_HEADER = struct.pack('<IIII16s', 32, 1, 0x1002, 0, UUID)
LARGE_PAYLOAD = b'x' * (2 << 20)
DRIVER_PAYLOADS = (VULKAN_HEADER + b'prepared machine code', VULKAN_HEADER + LARGE_PAYLOAD)
PROGRAM_PAYLOAD = b'program code' + LARGE_PAYLOAD
PROGRAM_BANK = struct.pack('<IIQQQI', 0x32505348, 0, STAMP, 123, len(PROGRAM_PAYLOAD), 0) + PROGRAM_PAYLOAD
PROGRAM_INDEX = struct.pack('<IIQQQI', 0x58495048, 1, STAMP, 123, len(PROGRAM_PAYLOAD), 0)
SEED = b'HKSEED01' + struct.pack('<II', 1, 1) + LARGE_PAYLOAD
DRIVER_PACK = struct.pack('<8sQII16s', b'OBDRV001', STAMP, 0x1002, 0, UUID) + b''.join(DRIVER_PAYLOADS)
DRIVER_ROWS = [(8, 9, 40, len(DRIVER_PAYLOADS[0]), 2),
               (7, 9, 40 + len(DRIVER_PAYLOADS[0]), len(DRIVER_PAYLOADS[1]), 1)]

IO_COUNTER = r'''
#include <fstream>
uint64_t read_bytes() {
 std::ifstream counters("/proc/self/io");std::string key;uint64_t value=0;
 while(counters>>key>>value)if(key=="rchar:")return value;
 std::abort();
}
'''


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_driver_sources(directory, pack=DRIVER_PACK, rows=DRIVER_ROWS):
    index = struct.pack('<8sQQ', b'OBDIX001', STAMP, len(rows)) + b''.join(struct.pack('<5Q', *row) for row in rows)
    program_hash = sha((directory / 'programs.manifest').read_bytes())
    (directory / 'hyrule_driver.pack').write_bytes(pack)
    (directory / 'hyrule_driver.pack.idx').write_bytes(index)
    (directory / 'driver.manifest').write_text(
        f'HYRULE_DRIVER_CACHE_1\nprogram_stamp {STAMP:016x}\n'
        'archive_sha256 621fbc738e6726737d1e6f72211a245f5434ddac74881e6ff1ca752ac6df0b1e\n'
        f'recipe_sha256 {"a"*64}\nprogram_manifest_sha256 {program_hash}\n'
        f'pack_sha256 {sha(pack)}\nindex_sha256 {sha(index)}\n'
        'libraries_expected 1\nlibraries_completed 1\ncompute_expected 1\ncompute_completed 1\n'
        'failed 0\nskipped 0\ncapped 0\ncomplete 1\n'
    )


def seal(directory):
    runpy.run_path(str(ROOT / 'ps5/record_hashes.py'))['generate'](directory, directory / 'hyrule_shaders.bin')


def create(directory):
    (directory / 'hyrule_shaders.bin').write_bytes(SEED)
    (directory / 'hyrule_programs.zst.bin').write_bytes(PROGRAM_BANK)
    (directory / 'hyrule_programs.zst.idx').write_bytes(PROGRAM_INDEX)
    metadata = b'OBMETA02' + struct.pack('<Q', STAMP)
    metadata_index = b'OBMIDX02' + struct.pack('<QQ', STAMP, 0)
    (directory / 'hyrule_programs.meta.bin').write_bytes(metadata)
    (directory / 'hyrule_programs.meta.idx').write_bytes(metadata_index)
    (directory / 'programs.manifest').write_text(
        f'HYRULE_PROGRAM_BANK_2\ncache_stamp {STAMP:016x}\nseed_programs 1\nseed_stages 1\n'
        f'seed_sha256 {sha(SEED)}\nrecords 1\nfailed 0\nskipped 0\ncapped 0\n'
        f'bank_sha256 {sha(PROGRAM_BANK)}\nindex_sha256 {sha(PROGRAM_INDEX)}\n'
        f'metadata_sha256 {sha(metadata)}\nmetadata_index_sha256 {sha(metadata_index)}\ncomplete 1\n'
    )
    write_driver_sources(directory)
    seal(directory)


def set_manifest_field(directory, field, value):
    path = directory / 'records.manifest'
    lines = path.read_text().splitlines(keepends=True)
    path.write_text(''.join(f'{field} {value}\n' if line.startswith(field + ' ') else line for line in lines))
