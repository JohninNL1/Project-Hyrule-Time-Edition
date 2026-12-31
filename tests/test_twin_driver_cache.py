"""Search twin driver records must hold their base's known-state pipelines; the repair layer is proven record by record."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
import struct
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
API = runpy.run_path(str(ROOT / 'ps5/twin_driver_cache.py'))
STRICT = API['STRICT']
STAMP = 0xd90ba1249f949f3d
STAMP_TEXT = f'{STAMP:016x}'
TWIN = API['TWIN']
HEADER = struct.pack('<8sQII16s', b'OBDRV001', STAMP, 0x1002, 0, bytes(16))
BASE, TWIN_V, COMPUTE = (1, 7), (1, 7 ^ TWIN), (2, 0)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def record(data):
    return {'size': len(data), 'sha256': sha(data)}


def blob(fill, size):
    return struct.pack('<IIII16s', 32, 1, 0x1002, 0, bytes(16)) + bytes([fill]) * (size - 32)


def table(pack, rows):
    intervals = sorted({(at, size) for _, _, at, size, _ in rows})
    data = struct.pack('<8sQQQ32s', b'OBRHASH1', STAMP, len(pack), len(intervals), hashlib.sha256(pack).digest())
    return data + b''.join(struct.pack('<QQ32s', at, size, hashlib.sha256(pack[at:at + size]).digest()) for at, size in intervals)


def known(rows):
    return b'OBKNOWN1' + struct.pack('<Q', len(rows)) + b''.join(struct.pack('<QQ', k, v) + bytes([n]) * 528 for k, v, n in rows)


class TwinDriverRecords(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        # Base: graphics base with 2 known states (5 pipelines), its twin without them (3), a compute program (1).
        a, b, c = blob(1, 48), blob(2, 40), blob(3, 36)
        base_pack = HEADER + a + b + c
        self.base_rows = [(*BASE, 40, 48, 5), (*TWIN_V, 88, 40, 3), (*COMPUTE, 128, 36, 1)]
        self.known = known([(*BASE, 1), (*BASE, 2)])
        self.delta = HEADER + blob(4, 44)
        delta_rows = [(*TWIN_V, 40, 44, 5)]
        replaced = {(k, v): (at, size, n) for k, v, at, size, n in delta_rows}
        for name, data in (('base.pack', base_pack), ('delta.pack', self.delta)):
            (self.dir / name).write_bytes(data)
        self.rows = API['rewritten'](self.base_rows, replaced, self.dir / 'base.pack', self.dir / 'delta.pack', self.dir / 'hyrule_driver.pack')
        pack = (self.dir / 'hyrule_driver.pack').read_bytes()
        files = {'known_states.bin': self.known, 'hyrule_driver.pack.idx': STRICT['catalog_bytes'](self.rows, STAMP),
                 'hyrule_driver.records.sha256': table(pack, self.rows),
                 'twin-driver-base.pack.idx': STRICT['catalog_bytes'](self.base_rows, STAMP),
                 'twin-driver-base.records.sha256': table(base_pack, self.base_rows)}
        for name in ('hyrule_programs.zst.bin', 'hyrule_programs.zst.idx', 'hyrule_programs.meta.bin',
                     'hyrule_programs.meta.idx', 'programs.manifest', 'compute-search-proof.json'):
            files[name] = name.encode()
        for name, data in files.items():
            (self.dir / name).write_bytes(data)
        statistics = {'programs': 3, 'pipelines': 9, 'libraries_expected': 4, 'libraries_completed': 4, 'compute_expected': 2,
                      'compute_completed': 2, 'known_expected': 2, 'known_completed': 2, 'failed': 0, 'cache_misses': 0,
                      'substituted_networks': 0, 'stamp': STAMP_TEXT}
        compiler = {'library_sha256': 'b' * 64, 'compute_search_composition': 'd' * 64}
        previous = {'program_stamp': STAMP_TEXT, 'recipe_sha256': 'c' * 64, 'compiler': compiler, 'statistics': statistics,
                    'files': {'compute-search-proof.json': record(files['compute-search-proof.json'])}}
        base_driver = json.dumps(previous)
        base_files = {name: record(files[name]) for name in ('known_states.bin', 'hyrule_programs.zst.bin', 'hyrule_programs.zst.idx',
                      'hyrule_programs.meta.bin', 'hyrule_programs.meta.idx', 'programs.manifest', 'compute-search-proof.json')}
        base_files['hyrule_driver.pack.idx'] = record(files['twin-driver-base.pack.idx'])
        base_files['hyrule_driver.records.sha256'] = record(files['twin-driver-base.records.sha256'])
        base_files['hyrule_driver.pack'] = record(base_pack)
        base_files['driver.manifest.json'] = record(base_driver.encode())
        base_completion = json.dumps({'target_identity': {'cache_stamp': STAMP_TEXT}, 'files': base_files})
        compiled = {'programs': 1, 'pipelines': 5, 'graphics_calls': 0, 'compute_calls': 0, 'libraries_expected': 3,
                    'libraries_completed': 3, 'compute_expected': 0, 'compute_completed': 0, 'known_expected': 2,
                    'known_completed': 2, 'substituted_networks': 0, 'failed': 0, 'cache_misses': 0, 'stamp': STAMP_TEXT}
        self.proof = {'schema': 1, 'policy': API['POLICY'], 'base_completion': base_completion, 'base_driver': base_driver,
                      'base_completion_sha256': sha(base_completion.encode()), 'environment': {},
                      'target_identity': {'cache_stamp': STAMP_TEXT}, 'library_sha256': 'b' * 64, 'recipe_sha256': 'c' * 64,
                      'records': 1, 'known_states': 2, 'added_pipelines': 2, 'delta_pack': record(self.delta),
                      'delta_catalog_sha256': sha(STRICT['catalog_bytes'](delta_rows, STAMP)), 'compiled': compiled,
                      'driver_parts': [{'records': 1, 'known': 2, 'compiled': compiled,
                                        'cold_log': 'driver cache proof reused=0 freshly_checked=1\n' + json.dumps(compiled)}],
                      'composed_inputs': {name: record((self.dir / name).read_bytes()) for name in ('hyrule_driver.pack.idx', 'hyrule_driver.pack')}}
        stats = dict(statistics, pipelines=11)
        self.driver = {'program_stamp': STAMP_TEXT, 'recipe_sha256': 'c' * 64, 'statistics': stats, 'compiler': dict(compiler),
                       'coverage': {k: stats[k] for k in ('libraries_expected', 'libraries_completed', 'compute_expected',
                                                          'compute_completed', 'known_expected', 'known_completed', 'failed')}}
        self.addCleanup(STRICT.__setitem__, 'proof_environments', STRICT['proof_environments'])
        STRICT['proof_environments'] = lambda *args: ({}, {})

    def verify(self, proof=None, driver=None):
        proof = self.proof if proof is None else proof
        driver = copy.deepcopy(self.driver if driver is None else driver)
        data = json.dumps(proof).encode()
        (self.dir / 'twin-driver-proof.json').write_bytes(data)
        driver['compiler']['twin_driver_composition'] = sha(data)
        driver['files'] = {'twin-driver-proof.json': record(data)}
        API['verify_composition'](self.dir, driver)

    def test_only_twins_of_known_state_bases_are_repaired(self):
        known = API['known_rows'](self.dir / 'known_states.bin')
        self.assertEqual(API['repairs'](self.base_rows, known), {TWIN_V: (5, 7)})
        complete = [r if (r[0], r[1]) != TWIN_V else (*TWIN_V, 88, 40, 5) for r in self.base_rows]
        self.assertEqual(API['repairs'](complete, known), {})
        with self.assertRaises(ValueError):   # neither the base's pipelines nor its libraries alone
            API['repairs']([r if (r[0], r[1]) != TWIN_V else (*TWIN_V, 88, 40, 4) for r in self.base_rows], known)

    def test_record_shared_with_another_program_is_kept_for_it(self):
        shared = self.base_rows + [(9, 9, 88, 40, 3)]   # another program aliasing the twin's old record
        rows = API['rewritten'](shared, {TWIN_V: (40, 44, 5)}, self.dir / 'base.pack', self.dir / 'delta.pack', self.dir / 'shared.pack')
        self.assertEqual((self.dir / 'shared.pack').read_bytes(), HEADER + blob(1, 48) + blob(2, 40) + blob(3, 36) + blob(4, 44))
        self.assertEqual(rows, [(*BASE, 40, 48, 5), (*TWIN_V, 164, 44, 5), (*COMPUTE, 128, 36, 1), (9, 9, 88, 40, 3)])

    def test_pack_keeps_base_records_and_appends_the_replacement(self):
        pack = (self.dir / 'hyrule_driver.pack').read_bytes()
        self.assertEqual(pack, HEADER + blob(1, 48) + blob(3, 36) + blob(4, 44))
        self.assertEqual(self.rows, [(*BASE, 40, 48, 5), (*TWIN_V, 124, 44, 5), (*COMPUTE, 88, 36, 1)])

    def test_full_preparation_compiles_twins_with_their_base_states(self):
        source = (ROOT / 'nx2/build_offline_driver.py').read_text()
        self.assertIn("['preparation_known_rows'](prepared)", source)
        self.assertIn("symlink_to(known_input if name=='known_states.bin' else prepared/name)", source)
        self.assertIn("stats['known_expected']-=len(twin_rows);stats['known_completed']-=len(twin_rows)", source)

    def test_genuine_repair_is_accepted(self):
        self.verify()

    def test_tampering_is_rejected(self):
        for change in (
            lambda p, d: p.update(records=2),
            lambda p, d: p.update(known_states=1),
            lambda p, d: p['driver_parts'][0].update(cold_log='driver cache proof reused=1 freshly_checked=0\n' + json.dumps(p['compiled'])),
            lambda p, d: p['compiled'].update(cache_misses=1),
            lambda p, d: p.update(delta_catalog_sha256='0' * 64),
            lambda p, d: p.update(delta_pack={'size': 1, 'sha256': '0' * 64}),
            lambda p, d: d['statistics'].update(pipelines=9),
        ):
            with self.subTest(change=change):
                proof, driver = copy.deepcopy(self.proof), copy.deepcopy(self.driver)
                change(proof, driver)
                with self.assertRaises(ValueError):
                    self.verify(proof, driver)

    def test_changed_base_record_or_program_file_is_rejected(self):
        # A kept record's digest (the table's first row, after its 64-byte header), a program file, the base catalog.
        for name, at in (('hyrule_driver.records.sha256', 64 + 16), ('hyrule_programs.zst.bin', -1), ('twin-driver-base.pack.idx', -1)):
            with self.subTest(name=name):
                path = self.dir / name
                original = path.read_bytes()
                changed = bytearray(original)
                changed[at] ^= 1
                path.write_bytes(bytes(changed))
                with self.assertRaises(ValueError):
                    self.verify()
                path.write_bytes(original)
        self.verify()


if __name__ == '__main__':
    unittest.main()
