"""Verify prepared record digests against their original binary inputs."""
import hashlib
from pathlib import Path
import runpy
import struct
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
TABLE = struct.Struct('<8sQQQ32s')
ROW = struct.Struct('<QQ32s')
FILES = ('records.manifest', 'hyrule_programs.records.sha256', 'hyrule_driver.records.sha256')
PROGRAM, DRIVER = FILES[1:]
sha256 = hashlib.sha256


class RecordHashesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        module = ROOT / 'ps5/record_hashes.py'
        if not module.is_file():
            raise AssertionError('Prepared record digest producer is missing')
        cls.api = runpy.run_path(str(module))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.bundle = Path(temporary.name)
        self.stamp = 0x12345678
        self.seed = self.bundle / 'seed.bin'
        self.seed.write_bytes(b'HKSEED01' + struct.pack('<II', 1, 2) + b'seed body')

        self.program_payloads = (b'program one', b'program number two')
        program_rows = [struct.pack('<QQI', key, len(payload), 0)
                        for key, payload in enumerate(self.program_payloads, 1)]
        bank = struct.pack('<IIQ', 0x32505348, 0, self.stamp)
        self.program_ranges = []
        for header, payload in zip(program_rows, self.program_payloads):
            self.program_ranges.append((len(bank) + len(header), len(payload)))
            bank += header + payload
        index = struct.pack('<IIQ', 0x58495048, 1, self.stamp) + b''.join(program_rows)
        self.write('hyrule_programs.zst.bin', bank)
        self.write('hyrule_programs.zst.idx', index)
        self.write('programs.manifest', (
            'HYRULE_PROGRAM_BANK_2\n'
            f'cache_stamp {self.stamp:016x}\nseed_programs 1\nseed_stages 2\n'
            f'seed_sha256 {sha256(self.seed.read_bytes()).hexdigest()}\nrecords 2\n'
            'failed 0\nskipped 0\ncapped 0\n'
            f'bank_sha256 {sha256(bank).hexdigest()}\nindex_sha256 {sha256(index).hexdigest()}\n'
            f'metadata_sha256 {"0"*64}\nmetadata_index_sha256 {"0"*64}\ncomplete 1\n'
        ).encode())

        vendor, device, uuid = 0x1002, 0x13e9, bytes(range(16))
        vk_header = struct.pack('<IIII16s', 32, 1, vendor, device, uuid)
        self.driver_payloads = (vk_header + b'first cache', vk_header + b'second cache')
        pack = struct.pack('<8sQII16s', b'OBDRV001', self.stamp, vendor, device, uuid)
        self.driver_ranges = []
        for payload in self.driver_payloads:
            self.driver_ranges.append((len(pack), len(payload)))
            pack += payload
        # Index order differs from disk order and two keys refer to the first blob.
        index = struct.pack('<8sQQ', b'OBDIX001', self.stamp, 3) + b''.join(
            struct.pack('<5Q', key, 0, *self.driver_ranges[slot], 1)
            for key, slot in enumerate((1, 0, 0), 1)
        )
        self.write('hyrule_driver.pack', pack)
        self.write('hyrule_driver.pack.idx', index)
        self.write('driver.manifest', (
            f'HYRULE_DRIVER_CACHE_1\nprogram_stamp {self.stamp:016x}\n'
            f'archive_sha256 {"0"*64}\nrecipe_sha256 {"0"*64}\n'
            f'program_manifest_sha256 {self.digest("programs.manifest")}\n'
            f'pack_sha256 {sha256(pack).hexdigest()}\nindex_sha256 {sha256(index).hexdigest()}\n'
            'libraries_expected 1\nlibraries_completed 1\ncompute_expected 1\ncompute_completed 1\n'
            'failed 0\nskipped 0\ncapped 0\ncomplete 1\n'
        ).encode())

    def write(self, name, data):
        (self.bundle / name).write_bytes(data)

    def read(self, name):
        return (self.bundle / name).read_bytes()

    def digest(self, name):
        return sha256(self.read(name)).hexdigest()

    def replace_manifest_field(self, manifest, field, value):
        prefix = field.encode() + b' '
        lines = self.read(manifest).splitlines(keepends=True)
        self.write(manifest, b''.join(prefix + value.encode() + b'\n' if line.startswith(prefix) else line
                                      for line in lines))

    def test_exact_wire_format_and_aliased_driver_ranges(self):
        self.api['generate'](self.bundle, self.seed)
        self.assertEqual(set(self.api['FILES']), set(FILES))
        for filename, source, ranges, payloads in (
            (PROGRAM, 'hyrule_programs.zst.bin', self.program_ranges, self.program_payloads),
            (DRIVER, 'hyrule_driver.pack', self.driver_ranges, self.driver_payloads),
        ):
            with self.subTest(filename=filename):
                bank = self.read(source)
                expected_header = TABLE.pack(b'OBRHASH1', self.stamp, len(bank), 2, sha256(bank).digest())
                expected_rows = b''.join(ROW.pack(*interval, sha256(payload).digest())
                                         for interval, payload in zip(ranges, payloads))
                self.assertEqual(self.read(filename), expected_header + expected_rows)
        self.assertEqual(self.read(FILES[0]), (
            'HYRULE_RECORD_HASHES_1\n'
            f'program_stamp {self.stamp:016x}\n'
            f'program_manifest_sha256 {self.digest("programs.manifest")}\n'
            f'driver_manifest_sha256 {self.digest("driver.manifest")}\n'
            f'seed_bytes {self.seed.stat().st_size}\n'
            f'program_hashes_sha256 {self.digest(PROGRAM)}\n'
            f'driver_hashes_sha256 {self.digest(DRIVER)}\n'
            'complete 1\n'
        ).encode())
        self.api['validate'](self.bundle, self.seed)

    def test_source_corruption_cannot_publish_new_sidecars(self):
        self.api['generate'](self.bundle, self.seed)
        previous = {name: self.read(name) for name in FILES}
        for source in ('hyrule_programs.zst.bin', 'hyrule_driver.pack'):
            with self.subTest(source=source):
                original = self.read(source)
                self.write(source, original[:-1] + bytes([original[-1] ^ 1]))
                with self.assertRaises(ValueError):
                    self.api['generate'](self.bundle, self.seed)
                self.assertEqual({name: self.read(name) for name in FILES}, previous)
                with self.assertRaises(ValueError):
                    self.api['validate'](self.bundle, self.seed)
                self.write(source, original)

    def test_table_hash_cannot_vouch_for_a_false_payload_digest(self):
        self.api['generate'](self.bundle, self.seed)
        table = self.read(PROGRAM)
        self.write(PROGRAM, table[:-1] + bytes([table[-1] ^ 1]))
        self.replace_manifest_field(FILES[0], 'program_hashes_sha256', self.digest(PROGRAM))
        with self.assertRaises(ValueError):
            self.api['validate'](self.bundle, self.seed)

    def test_original_manifest_binding_cannot_be_reused_after_revision(self):
        self.api['generate'](self.bundle, self.seed)
        self.replace_manifest_field('driver.manifest', 'recipe_sha256', '1' * 64)
        with self.assertRaises(ValueError):
            self.api['validate'](self.bundle, self.seed)

    def test_truthfully_hashed_program_index_must_name_original_records(self):
        name = 'hyrule_programs.zst.idx'
        self.write(name, self.read(name)[:16] + struct.pack('<Q', 42) + self.read(name)[24:])
        self.replace_manifest_field('programs.manifest', 'index_sha256', self.digest(name))
        self.replace_manifest_field('driver.manifest', 'program_manifest_sha256', self.digest('programs.manifest'))
        with self.assertRaisesRegex(ValueError, 'program.*record'):
            self.api['generate'](self.bundle, self.seed)
        self.assertFalse(any((self.bundle / name).exists() for name in FILES))

    def test_truthfully_hashed_driver_index_cannot_narrow_an_alias(self):
        name = 'hyrule_driver.pack.idx'
        index = bytearray(self.read(name))
        struct.pack_into('<Q', index, 24 + 2 * 40 + 24, self.driver_ranges[0][1] - 1)
        self.write(name, index)
        self.replace_manifest_field('driver.manifest', 'index_sha256', self.digest(name))
        with self.assertRaisesRegex(ValueError, 'driver.*alias'):
            self.api['generate'](self.bundle, self.seed)

    def test_truthfully_hashed_driver_pack_cannot_have_uncovered_bytes(self):
        name = 'hyrule_driver.pack'
        self.write(name, self.read(name) + b'unreferenced')
        self.replace_manifest_field('driver.manifest', 'pack_sha256', self.digest(name))
        with self.assertRaisesRegex(ValueError, 'driver.*cover'):
            self.api['generate'](self.bundle, self.seed)

    def test_seed_body_is_verified_even_if_header_and_size_are_unchanged(self):
        self.api['generate'](self.bundle, self.seed)
        seed = self.seed.read_bytes()
        self.seed.write_bytes(seed[:-1] + bytes([seed[-1] ^ 1]))
        for method in ('generate', 'validate'):
            with self.subTest(method=method), self.assertRaisesRegex(ValueError, 'seed'):
                self.api[method](self.bundle, self.seed)


if __name__ == '__main__':
    unittest.main()
