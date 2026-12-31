"""Verify runtime admission of the sealed PS5 shader selection policy."""
import copy
import json
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

FIXTURE = runpy.run_path(str(Path(__file__).with_name('prepared_records_fixture.py')))
ROOT = FIXTURE['ROOT']
STAMP = '0000000000001234'
TRANSLATOR = 'f29db06d82badbb4'
CANONICAL = 'ps5-canonical-v1'
STRICT = 'ps5-strict-capture-off-v1'
POLICY_FLAGS = ('RX_VK_CAPTURE', 'RX_VK_HANDLES_LIVE', 'RX_VK_REGISTER_AT_ONCE')


class SelectionPolicy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        source = folder / 'admission.cpp'
        source.write_text(r'''
#include "prepared_program_bank.h"
''' + FIXTURE['IO_COUNTER'] + r'''
int main(int argc, char** argv) {
    const std::string dir = argv[1], seed = dir + "/hyrule_shaders.bin";
    mkwvk::prepared_bank::Inventory result;
    std::string reason;
    const uint64_t before = read_bytes();
    const bool admitted = mkwvk::prepared_bank::validate(dir, seed, 0x1234, result, reason);
    if (std::string(argv[2]) == "bounded" && read_bytes() - before >= (128u << 10)) return 8;
    if (!admitted) std::fprintf(stderr, "%s\n", reason.c_str());
    return admitted ? 0 : 7;
}
''')
        # Exercise the actual PS5-gated admission path on Linux. Only stat's
        # optional PS5 identity members need stand-ins for this native fixture.
        flags = ['-std=c++20', '-I' + str(ROOT / 'gpu/vk'), '-D__PROSPERO__',
                 '-Dst_gen=st_ino', '-Dst_birthtim=st_mtim']
        cls.runtime = folder / 'runtime'
        cls.offline = folder / 'offline'
        for path, extra in ((cls.runtime, []), (cls.offline, ['-DHYRULE_OFFLINE_TRANSLATOR'])):
            subprocess.run(['clang++', *flags, *extra, str(source), '-o', str(path)], check=True)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        FIXTURE['create'](self.dir)
        self.coverage = self.dir / 'selection-coverage.json'
        self.completion = self.dir / 'completion.json'
        self.target = {'cache_stamp': STAMP, 'translator_stamp': TRANSLATOR, 'layout': 'ps5'}
        self.members = {name: self.entry((self.dir / name).read_bytes())
                        for name in ('programs.manifest', 'driver.manifest')}
        self.members['known_states.bin'] = {'size': 16 + 544 * 3, 'sha256': 'c' * 64}

    @staticmethod
    def entry(data):
        return {'size': len(data), 'sha256': FIXTURE['sha'](data)}

    def proof(self, policy=CANONICAL, scope='all'):
        expected = dict(self.target, matching_policy=policy, states=3, seed=1, records=1,
                        scope=scope, compute=0, substituted=0, driver=1, search=0, compute_search=0, recipes=1)
        native = dict(self.target, matching_policy=policy, scope=scope, schema=2, complete=True, failed=0,
                      states_expected=3, states_checked=3, seed_expected=1, seed_checked=1, records_checked=1,
                      compute_checked=0, substituted_checked=0, driver_checked=1, search_records_checked=0,
                      search_checked=0, recipe_expected=1, recipe_checked=1, captured_expected=2,
                      captured_checked=2, capture_unresolved=0, capture_match_failures=0,
                      compute_search_expected=0, compute_search_checked=0)
        if scope == 'map':
            expected['variants'] = 1
            native.update(maps_expected=3, maps_checked=3, variants_expected=1, variants_checked=1,
                          states_checked=2, captured_checked=1, capture_unresolved=1)
        identity = {'expected': expected, 'target': dict(self.target), 'files': copy.deepcopy(self.members)}
        provenance = {'coverage': {'states': 3, 'plain_recipe': 1, 'captured_or_unknown': 2}}
        return {'schema': 2, 'complete': True, 'identity': identity, 'native': native,
                'state_provenance': provenance}

    def seal(self, proof):
        data = proof if isinstance(proof, bytes) else json.dumps(proof, sort_keys=True, indent=2).encode()
        self.coverage.write_bytes(data)
        completion = {'schema': 1, 'complete': True, 'program_cache_format': 2,
                      'programs': {'stamp': STAMP, 'programs': 1, 'stages': 1, 'records': 1},
                      'target_identity': self.target,
                      'files': dict(self.members, **{self.coverage.name: self.entry(data)})}
        self.completion.write_text(json.dumps(completion, sort_keys=True))

    def check(self, expected, *, executable=None, bounded=True, **settings):
        env = {k: v for k, v in os.environ.items() if k not in POLICY_FLAGS}
        result = subprocess.run([str(executable or self.runtime), str(self.dir), 'bounded' if bounded else ''],
                                env=dict(env, **settings), capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stderr)

    def test_require_proof_only_in_console_runtime(self):
        self.check(7)
        self.check(0, executable=self.offline, bounded=False)
        self.seal(self.proof())
        self.check(0)
        self.completion.unlink()
        self.check(7)

    def test_effective_runtime_policy_matches_sealed_policy(self):
        self.seal(self.proof())
        for value in ('0', 'off', '', 'nonnumeric', ' +0tail'):
            with self.subTest(capture=value):
                self.check(7, RX_VK_CAPTURE=value)
        for value in ('1', '2', '-1', ' 03tail'):
            with self.subTest(capture=value):
                self.check(0, RX_VK_CAPTURE=value)
        for setting in POLICY_FLAGS[1:]:
            with self.subTest(diagnostic=setting):
                self.check(7, **{setting: '1'})
                self.check(0, **{setting: ' OFF '})
        self.seal(self.proof(STRICT))
        self.check(7)
        self.check(0, RX_VK_CAPTURE='0')

    def test_map_admission_reports_historical_gaps_separately(self):
        proof = self.proof(scope='map')
        self.seal(proof)
        self.check(0)
        self.check(7, RX_VK_CAPTURE='0')
        proof['native']['scope'] = proof['identity']['expected']['scope'] = 'all'
        self.seal(proof)
        self.check(7)

    def test_map_admission_rejects_missing_maps_and_real_failures(self):
        proof = self.proof(scope='map')
        for field in ('maps_expected', 'maps_checked', 'variants_expected', 'variants_checked',
                      'capture_match_failures', 'capture_unresolved', 'captured_checked'):
            with self.subTest(missing=field):
                changed = copy.deepcopy(proof)
                del changed['native'][field]
                self.seal(changed)
                self.check(7)
        for field, value in {'scope': 'all', 'maps_expected': 2, 'maps_checked': 2, 'variants_expected': 0,
                             'variants_checked': 0, 'capture_match_failures': 1, 'failed': 1,
                             'capture_unresolved': 2, 'captured_expected': 1, 'states_checked': 3,
                             'recipe_checked': 0, 'substituted_checked': 1, 'search_records_checked': 1,
                             'compute_checked': 1, 'driver_checked': 0}.items():
            with self.subTest(wrong=field):
                changed = copy.deepcopy(proof)
                changed['native'][field] = value
                self.seal(changed)
                self.check(7)
        proof['identity']['expected']['variants'] = 2
        proof['native']['variants_expected'] = proof['native']['variants_checked'] = 2
        self.seal(proof)
        self.check(7)

    def test_rejects_modified_unbound_or_incomplete_coverage(self):
        canonical = self.proof()
        self.seal(canonical)
        original = self.coverage.read_bytes()
        self.coverage.write_bytes(original.replace(b'ps5-canonical-v1', b'ps5-canonical-v2'))
        self.check(7)
        self.coverage.unlink()
        self.check(7)
        alterations = [
            (('complete',), False),
            (('native', 'complete'), False),
            (('native', 'scope'), 'programs'),
            (('native', 'failed'), 1),
            (('native', 'states_checked'), 2),
            (('native', 'capture_unresolved'), 1),
            (('native', 'captured_checked'), 1),
            (('native', 'capture_match_failures'), 1),
            (('native', 'seed_checked'), True),
            (('native', 'records_checked'), 2),
            (('native', 'driver_checked'), 0),
            (('native', 'cache_stamp'), 'd90ba1249f949f3d'),
            (('identity', 'target', 'cache_stamp'), 'd90ba1249f949f3d'),
            (('identity', 'expected', 'cache_stamp'), 'd90ba1249f949f3d'),
            (('identity', 'expected', 'matching_policy'), STRICT),
            (('identity', 'expected', 'scope'), 'map'),
            (('state_provenance', 'coverage', 'plain_recipe'), 0),
            (('native', 'matching_policy'), 'new-policy'),
            (('native', 'translator_stamp'), 'f' * 16),
            (('identity', 'files', 'programs.manifest', 'sha256'), 'f' * 64),
            (('identity', 'files', 'driver.manifest', 'sha256'), 'f' * 64),
        ]
        for path, value in alterations:
            with self.subTest(path=path):
                changed = copy.deepcopy(canonical)
                entry = changed
                for part in path[:-1]:
                    entry = entry[part]
                entry[path[-1]] = value
                self.seal(changed)
                self.check(7)

    def test_rejects_malformed_duplicate_and_oversized_proofs(self):
        proof = json.dumps(self.proof()).encode()
        for broken in (proof[:-1], proof + b'garbage', proof.replace(b'"schema": 2', b'"schema": 02', 1),
                       proof.replace(b'"matching_policy":', b'"matching_policy": "ps5-canonical-v1", "matching_policy":', 1),
                       proof.replace(b'"cache_stamp":', b'"cache_stamp": "0000000000001234", "cache\\u005fstamp":', 1),
                       proof + bytes(128 * 1024)):
            self.seal(broken)
            self.check(7)
        self.seal(self.proof())
        self.completion.write_text('{"complete": true,' + self.completion.read_text()[1:])
        self.check(7)

    def test_rejects_proofs_without_compute_search_coverage(self):
        # b112 shipped a schema 1 proof that never checked reachable compute twins, then exited on PS5.
        for schema in ((1, 1), (1, 2), (2, 1)):
            with self.subTest(schema=schema):
                stale = self.proof()
                stale['schema'], stale['native']['schema'] = schema
                self.seal(stale)
                self.check(7)
        for field in (('identity', 'expected', 'compute_search'), ('native', 'compute_search_expected'),
                      ('native', 'compute_search_checked')):
            with self.subTest(missing=field):
                changed = self.proof()
                entry = changed
                for part in field[:-1]:
                    entry = entry[part]
                del entry[field[-1]]
                self.seal(changed)
                self.check(7)
        for field, value in ((('native', 'compute_search_expected'), 1), (('native', 'compute_search_checked'), 1),
                             (('identity', 'expected', 'compute_search'), 1)):
            with self.subTest(wrong=field):
                changed = self.proof()
                entry = changed
                for part in field[:-1]:
                    entry = entry[part]
                entry[field[-1]] = value
                self.seal(changed)
                self.check(7)
        self.seal(self.proof())
        self.check(0)

    def test_self_consistent_proof_cannot_name_another_same_stamp_manifest(self):
        for manifest in ('programs.manifest', 'driver.manifest'):
            with self.subTest(manifest=manifest):
                original = self.members[manifest]
                self.members[manifest] = dict(original, sha256='f' * 64)
                self.seal(self.proof())
                self.check(7)
                self.members[manifest] = original


if __name__ == '__main__':
    unittest.main()
