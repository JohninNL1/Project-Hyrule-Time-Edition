"""The compute search composition proof binds the sealed base prefix and the appended twins."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
API = runpy.run_path(str(ROOT / 'ps5/compute_search_cache.py'))
STRICT = API['STRICT']
STAMP = 0xd90ba1249f949f3d
STAMP_TEXT = f'{STAMP:016x}'
TWIN = 0x6770736561726368
FILES = ('hyrule_programs.zst.bin', 'hyrule_programs.zst.idx', 'known_states.bin', 'hyrule_driver.pack.idx',
         'hyrule_driver.pack', 'hyrule_programs.meta.bin', 'hyrule_programs.meta.idx', 'programs.manifest')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def record(data):
    return {'size': len(data), 'sha256': sha(data)}


def bank(rows):
    data = struct.pack('<IIQ', 0x32505348, 0, STAMP)
    index = struct.pack('<IIQ', 0x58495048, 1, STAMP)
    for key, kind, body in rows:
        head = struct.pack('<QQI', key, len(body), kind)
        data += head + body
        index += head
    return data, index


def manifest(records, values):
    return ('HYRULE_PROGRAM_BANK_2\ncache_stamp %s\nseed_programs 1\nseed_stages 1\nseed_sha256 %s\nrecords %d\nfailed 0\n'
            'skipped 0\ncapped 0\nbank_sha256 %s\nindex_sha256 %s\nmetadata_sha256 %s\nmetadata_index_sha256 %s\ncomplete 1\n'
            % (STAMP_TEXT, 'a' * 64, records, values['bank'], values['index'], values['meta'], values['meta_index']))


class ComputeSearchComposition(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        header = struct.pack('<8sQII16s', b'OBDRV001', STAMP, 0x1002, 0, bytes(16))
        # Base: one graphics program and the b112 compute base 5b9ba94d1c822e80 (variant 0), no compute twin.
        base_bank, base_index = bank([(1, 16, b'graphics'), (0x5b9ba94d1c822e80, 17, b'compute base')])
        base_pack = header + b'G' * 10 + b'C' * 12
        base_rows = [(1, 7, 40, 10, 3), (0x5b9ba94d1c822e80, 0, 50, 12, 1)]
        base = {'hyrule_programs.zst.bin': base_bank, 'hyrule_programs.zst.idx': base_index, 'known_states.bin': b'OBKNOWN1' + bytes(8),
                'hyrule_driver.pack.idx': STRICT['catalog_bytes'](base_rows, STAMP), 'hyrule_driver.pack': base_pack,
                'hyrule_programs.meta.bin': b'old meta', 'hyrule_programs.meta.idx': b'old meta index'}
        base['programs.manifest'] = manifest(2, {'bank': sha(base_bank), 'index': sha(base_index), 'meta': sha(b'old meta'),
                                                 'meta_index': sha(b'old meta index')}).encode()
        statistics = {'programs': 2, 'pipelines': 4, 'libraries_expected': 1, 'libraries_completed': 1, 'compute_expected': 1,
                      'compute_completed': 1, 'known_expected': 0, 'known_completed': 0, 'failed': 0, 'cache_misses': 0,
                      'substituted_networks': 0, 'stamp': STAMP_TEXT}
        compiler = {'library_sha256': 'b' * 64, 'runtime_environment': {'RADV_DEBUG': 'nongg'}, 'program_inputs': {}}
        previous = {'program_stamp': STAMP_TEXT, 'recipe_sha256': 'c' * 64, 'compiler': compiler, 'statistics': statistics,
                    'program_manifest_sha256': sha(base['programs.manifest']),
                    'files': {name: record(base[name]) for name in ('known_states.bin', 'hyrule_driver.pack', 'hyrule_driver.pack.idx')}}
        base_driver = json.dumps(previous)
        completion = {'target_identity': {'cache_stamp': STAMP_TEXT}, 'files': {name: record(data) for name, data in base.items()}}
        completion['files']['driver.manifest.json'] = record(base_driver.encode())
        base_completion = json.dumps(completion)

        # The appended twin 5b9ba94d1c822e80 / 6770736561726368 with its own driver blob.
        twin_bank, twin_index = bank([(0x5b9ba94d1c822e80, 49, b'compute twin')])
        delta_pack = header + b'T' * 9
        delta_rows = [(0x5b9ba94d1c822e80, TWIN, 40, 9, 1)]
        files = dict(base)
        files['hyrule_programs.zst.bin'] = base_bank + twin_bank[16:]
        files['hyrule_programs.zst.idx'] = base_index + twin_index[16:]
        files['hyrule_driver.pack'] = base_pack + delta_pack[40:]
        rows, _ = API['appended_catalog'](base_rows, delta_rows, len(base_pack))
        files['hyrule_driver.pack.idx'] = STRICT['catalog_bytes'](rows, STAMP)
        files['hyrule_programs.meta.bin'], files['hyrule_programs.meta.idx'] = b'new meta', b'new meta index'
        files['programs.manifest'] = manifest(3, {'bank': sha(files['hyrule_programs.zst.bin']), 'index': sha(files['hyrule_programs.zst.idx']),
                                                  'meta': sha(b'new meta'), 'meta_index': sha(b'new meta index')}).encode()
        for name, data in files.items():
            (self.dir / name).write_bytes(data)
        compiled = {'programs': 1, 'pipelines': 1, 'graphics_calls': 0, 'compute_calls': 1, 'libraries_expected': 0,
                    'libraries_completed': 0, 'compute_expected': 1, 'compute_completed': 1, 'known_expected': 0,
                    'known_completed': 0, 'substituted_networks': 0, 'failed': 0, 'cache_misses': 0, 'stamp': STAMP_TEXT}
        cold = json.dumps(compiled)
        self.proof = {'schema': 1, 'policy': 'compute-search-twins-v1', 'base_completion': base_completion,
                      'base_driver': base_driver, 'base_completion_sha256': sha(base_completion.encode()), 'environment': {},
                      'target_identity': {'cache_stamp': STAMP_TEXT}, 'library_sha256': 'b' * 64, 'recipe_sha256': 'c' * 64,
                      'records': 1, 'delta_files': {'hyrule_programs.zst.bin': record(twin_bank), 'hyrule_programs.zst.idx': record(twin_index)},
                      'delta_pack': record(delta_pack), 'delta_catalog_sha256': sha(STRICT['catalog_bytes'](delta_rows, STAMP)),
                      'compiled': compiled,
                      'driver_parts': [{'records': 1, 'compiled': compiled, 'cold_log': 'driver cache proof reused=0 freshly_checked=1\n' + cold}],
                      'read_log': 'VERIFY records=1 light=0 completed=0 failed=0\n',
                      'composed_inputs': {name: record(data) for name, data in files.items()}}
        stats = API['combined_stats'](statistics, compiled, 1)
        self.driver = {'program_stamp': STAMP_TEXT, 'recipe_sha256': 'c' * 64, 'statistics': stats,
                       'coverage': {k: stats[k] for k in ('libraries_expected', 'libraries_completed', 'compute_expected',
                                                          'compute_completed', 'known_expected', 'known_completed', 'failed')},
                       'compiler': dict(compiler, program_inputs={name: sha(files[name]) for name in (
                           'hyrule_programs.zst.bin', 'hyrule_programs.zst.idx', 'hyrule_programs.meta.bin',
                           'hyrule_programs.meta.idx', 'known_states.bin')})}
        # The environment proof is the strict composer's, exercised by its own tests.
        self.addCleanup(STRICT.__setitem__, 'proof_environments', STRICT['proof_environments'])
        STRICT['proof_environments'] = lambda *args: ({}, {})

    def verify(self, proof=None, driver=None):
        proof = self.proof if proof is None else proof
        driver = copy.deepcopy(self.driver if driver is None else driver)
        data = json.dumps(proof).encode()
        (self.dir / 'compute-search-proof.json').write_bytes(data)
        driver['compiler']['compute_search_composition'] = sha(data)
        driver['files'] = {'compute-search-proof.json': record(data)}
        API['verify_composition'](self.dir, driver)

    def rejects(self, **kwargs):
        with self.assertRaises(ValueError):
            self.verify(**kwargs)

    def test_genuine_appended_twin_is_accepted(self):
        self.verify()

    def test_changed_base_prefix_or_appended_data_is_rejected(self):
        for name in ('hyrule_programs.zst.bin', 'hyrule_driver.pack'):
            for at in (20, -1):
                with self.subTest(name=name, at=at):
                    path = self.dir / name
                    original = path.read_bytes()
                    changed = bytearray(original)
                    changed[at] ^= 1
                    path.write_bytes(bytes(changed))
                    proof = copy.deepcopy(self.proof)
                    proof['composed_inputs'][name] = record(bytes(changed))
                    driver = copy.deepcopy(self.driver)
                    if name in driver['compiler']['program_inputs']:
                        driver['compiler']['program_inputs'][name] = sha(bytes(changed))
                    self.rejects(proof=proof, driver=driver)
                    path.write_bytes(original)
        self.verify()

    def test_proof_tampering_is_rejected(self):
        for change in (
            lambda p: p.update(policy='strict-fixed-dimension-graphics-v1'),
            lambda p: p.update(records=2),
            lambda p: p['driver_parts'][0].update(cold_log='driver cache proof reused=1 freshly_checked=0\n' + json.dumps(p['compiled'])),
            lambda p: p['driver_parts'][0].update(records=2),
            lambda p: p.update(read_log='VERIFY records=1 light=0 completed=0 failed=1\n'),
            lambda p: p['compiled'].update(cache_misses=1),
            lambda p: p.update(delta_catalog_sha256='0' * 64),
            lambda p: p.update(base_completion_sha256='0' * 64),
        ):
            with self.subTest(change=change):
                proof = copy.deepcopy(self.proof)
                change(proof)
                self.rejects(proof=proof)

    def test_appended_record_must_be_a_compute_twin_of_a_prepared_base(self):
        # An ordinary compute record (kind 17) appended in place of a twin.
        index = self.dir / 'hyrule_programs.zst.idx'
        data = bytearray(index.read_bytes())
        struct.pack_into('<I', data, len(data) - 4, 17)
        index.write_bytes(bytes(data))
        proof = copy.deepcopy(self.proof)
        proof['composed_inputs']['hyrule_programs.zst.idx'] = record(bytes(data))
        proof['delta_files']['hyrule_programs.zst.idx'] = record(bytes(data[:16] + data[-20:]))
        driver = copy.deepcopy(self.driver)
        driver['compiler']['program_inputs']['hyrule_programs.zst.idx'] = sha(bytes(data))
        self.rejects(proof=proof, driver=driver)

    def test_statistics_must_add_the_twins(self):
        driver = copy.deepcopy(self.driver)
        driver['statistics']['programs'] = 2
        self.rejects(driver=driver)

    def test_catalog_shift_requires_a_contiguous_pack(self):
        rows, end = API['appended_catalog']([(1, 2, 40, 5, 1)], [(3, 4, 40, 6, 2), (5, 6, 46, 1, 1)], 45)
        self.assertEqual(rows[1:], [(3, 4, 45, 6, 2), (5, 6, 51, 1, 1)])
        self.assertEqual(end, 47)
        with self.assertRaises(ValueError):
            API['appended_catalog']([], [(3, 4, 41, 6, 2)], 45)

    def test_driver_parts_concatenate_into_one_ordered_pack(self):
        header = struct.pack('<8sQII16s', b'OBDRV001', STAMP, 0x1002, 0, bytes(16))
        roots = []
        for n, blobs in enumerate(((b'aa', b'bbb'), (b'cccc',))):
            root = self.dir / f'driver-{n}' / 'prepared'
            root.mkdir(parents=True)
            rows, at = [], 40
            for i, blob in enumerate(blobs):
                rows.append((n, i, at, len(blob), 1))
                at += len(blob)
            (root / 'hyrule_driver.pack').write_bytes(header + b''.join(blobs))
            (root / 'hyrule_driver.pack.idx').write_bytes(STRICT['catalog_bytes'](rows, STAMP))
            roots.append(root.parent)
        pack, catalog = self.dir / 'out' / 'hyrule_driver.pack', self.dir / 'out' / 'hyrule_driver.pack.idx'
        rows = API['concatenated_driver'](roots, STAMP, pack, catalog)
        self.assertEqual(pack.read_bytes(), header + b'aabbbcccc')
        self.assertEqual(rows, [(0, 0, 40, 2, 1), (0, 1, 42, 3, 1), (1, 0, 45, 4, 1)])
        self.assertEqual(STRICT['catalog_rows'](catalog, STAMP), rows)


if __name__ == '__main__':
    unittest.main()
