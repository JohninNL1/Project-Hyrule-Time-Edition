"""Composition preserves original requests, shaders, and cold-verified cache ranges."""
import copy
import json
import os
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KEY = 9


def request(kind):
    raw = bytearray(528)
    answer = (1 << 28) | kind
    variant = (((1 << 32) | (kind << 1)) * 1099511628211) & ((1 << 64) - 1)
    struct.pack_into('<Q', raw, 32, variant)
    struct.pack_into('<III', raw, 388, 1, 1, answer)
    return bytes(raw), variant


def mesh_request(dimension, task=False):
    stage = 1 + int(task)
    raw = bytearray(528)
    def hash_at(index):
        value = 0
        for desc, kind in enumerate((3,dimension)):
            value = ((value ^ ((index << 32) | (desc << 16) | (kind << 1))) * 1099511628211) & ((1 << 64)-1)
        return value
    struct.pack_into('<4QQI',raw,0,9,10,11 if task else 0,0,hash_at(stage),1)
    struct.pack_into('<4I',raw,388,2,2,stage << 28 | 3,stage << 28 | 1 << 12 | dimension)
    return bytes(raw), hash_at(stage+1)


def fallback_payload(dimension, flags, info=b'', stages=None, answer_stage=None):
    task = bool(flags & 8)
    stages = stages if stages is not None else ([(6,32)] if task else []) + [(7,32),(0,1),(1,16)]
    local = 2+int(task) if answer_stage is None else answer_stage
    head = struct.pack('<IQ',flags,2) + struct.pack('<HHBBHHBB',local,0,3,0,local,1,dimension,0)
    return (head + struct.pack('<Q2x',2) + bytes(36) + struct.pack('<Q',len(stages))
            + b''.join(struct.pack('<IIQQQ',nvn,vk,0,0,len(info))+info for nvn,vk in stages))


class CompositionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = ROOT / 'ps5/strict_binding_cache.py'
        if not path.exists():
            raise AssertionError('Strict variant composition is missing')
        cls.api = runpy.run_path(str(path))

    def test_remaps_requests_and_counts_only_new_libraries(self):
        raw, new = request(2)
        keep, old = request(3)
        base = [(KEY, old, raw), (KEY, old, keep)]
        selected = [(KEY, new, raw)]
        final, positions, parents = self.api['remap'](base, selected)
        twin = self.api['TWIN']
        self.assertEqual(final, [(KEY, new, raw), (KEY, old, keep)])
        self.assertEqual(positions, [0])
        self.assertEqual(parents, {(KEY, new): old, (KEY, new ^ twin): old ^ twin})
        rows = [(KEY, old, 40, 100, 7), (KEY, old ^ twin, 140, 50, 5)]
        result = self.api['catalog'](rows, base, selected, parents, list(parents))
        self.assertEqual(result, [(KEY, old, 40, 100, 6), rows[1], (KEY, new, 40, 100, 6),
                                  (KEY, new ^ twin, 140, 50, 5)])
        self.assertEqual(sum(r[-1] for r in result), sum(r[-1] for r in rows) + 10)

    def test_refuses_missing_duplicate_or_conflicting_input(self):
        raw, new = request(2)
        _, old = request(3)
        selected = [(KEY, new, raw)]
        for base, change in [([], selected), ([(KEY, old, raw)], selected * 2),
                             ([(KEY, old, raw)], [(KEY, old, raw)]),
                             ([(KEY, old, raw)], [(KEY + 1, new, raw)])]:
            with self.subTest(base=base, change=change), self.assertRaises(ValueError):
                self.api['remap'](base, change)

    def test_replay_drops_ambient_driver_and_compiler_overrides(self):
        overrides = {name:'poison' for name in ('AMD_DEBUG','ACO_DEBUG','RECOMP_TARGET','VK_ICD_FILENAMES',
                    'LD_PRELOAD','CPLUS_INCLUDE_PATH','PKG_CONFIG_PATH','HYRULE_DRIVER_POOL','RX_VK_GPL_NO_CACHE')}
        settings = {'RX_VK_CAPTURE':'0','RX_VK_GP_LAYOUT':'ps5','RX_VK_PROGRAM_CACHE_ZSTD':'1'}
        with patch.dict(os.environ,overrides):
            env = self.api['identity_env'](settings)
        self.assertTrue(overrides.keys().isdisjoint(env))
        self.assertTrue(settings.items() <= env.items())

        for name in ('RADV_PERFTEST','MESA_SHADER_CACHE_DIR','ACO_DEBUG'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.api['identity_env'](dict(settings,**{name:'unproven'}))

    def test_mesh_local_and_portable_answers_follow_the_generated_stage(self):
        for task in (False,True):
            flags = 4 | (8 if task else 0)
            raw, new = mesh_request(2,task)
            keep, old = mesh_request(3,task)
            portable, = struct.unpack_from('<Q',raw,32)
            if not task:
                self.assertEqual(portable,0x0117497601c459c2)
                self.assertEqual(old,0x011a28ec01c4565c)
            self.assertNotEqual(new,portable)
            base = [(KEY,old,raw),(KEY,old,keep)]
            self.api['remap'](base,[(KEY,new,raw)])
            with self.assertRaises(ValueError):
                self.api['remap'](base,[(KEY,portable,raw)])
            for mask in (0,32):
                self.api['check_request'](fallback_payload(2,flags|mask),raw)
            for wrong in [fallback_payload(2,flags,answer_stage=1+int(task)),
                          fallback_payload(2,flags,stages=[(7,32),(1,16),(0,1)]),
                          fallback_payload(2,flags ^ 8), fallback_payload(3,flags)]:
                with self.assertRaises(ValueError):
                    self.api['check_request'](wrong,raw)

    def test_task_and_mesh_compute_answers_keep_their_stage_indices(self):
        raw = bytearray(mesh_request(2,task=True)[0])
        portable_stages = (0,1,2)
        variant = 0
        for stage in portable_stages:
            variant = ((variant ^ ((stage << 32) | 4)) * 1099511628211) & ((1 << 64)-1)
        struct.pack_into('<Q',raw,32,variant)
        struct.pack_into('<5I',raw,388,3,2,*(stage << 28 | 2 for stage in portable_stages))
        sample = fallback_payload(2,12)
        _, _, end = self.api['answer_data'](sample)
        tail = sample[end:]
        def inputs(stages):
            return struct.pack('<IQ',12,len(stages))+b''.join(struct.pack('<HHBB',st,0,2,0) for st in stages)+tail
        self.api['check_request'](inputs((0,1,3)),raw)
        with self.assertRaises(ValueError):
            self.api['check_request'](inputs((0,2,3)),raw)

    def test_cli_passes_full_coverage_inputs_separately_from_selected_requests(self):
        main = self.api['main']
        regular = ('base','out','seed','profile','delta','requests','environment','program-tool','driver-tool','icd')
        argv = ['compose']
        for field in regular:
            argv += ['--'+field,field]
        coverage = {name:Path('full-'+name) for name in ('requests','plans','rows')}
        for field, path in coverage.items():
            argv += ['--coverage-'+field,str(path)]
        with patch.object(sys,'argv',argv), patch.dict(main.__globals__,compose=lambda **kwargs: self.assertEqual(
                (kwargs['requests'],kwargs['coverage_inputs']), (Path('requests'),coverage))), patch('builtins.print'):
            main()

    def test_comparison_preserves_flags_coordinates_integer_and_exceptions(self):
        def payload(dim, flags=0, stage=1, tail=b'same stages'):
            return struct.pack('<IQHHBB', flags, 1, stage, 0, dim, 0) + tail
        equal = self.api['equivalent']
        self.assertEqual(equal(payload(3), payload(2)), [(1, 0, 3)])
        for candidate in [payload(2, flags=32), payload(2, stage=0), payload(130), payload(7),
                          payload(8), payload(2, tail=b'changed code'), payload(3)]:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                equal(payload(3), candidate)


class SealedCompositionTests(unittest.TestCase):
    """The native frontends are stand-ins. Package validation and metadata decoding use production readers."""

    def prepare_fixture(self, fallback=False):
        self.fallback = fallback
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.base = self.work/'base'
        self.base.mkdir()
        self.out = self.work/'composed'
        self.delta = self.work/'delta'
        (self.delta/'cache').mkdir(parents=True)
        self.program = self.work/'program'
        self.driver = self.work/'driver'
        self.icd = self.work/'icd'
        for p in (self.program, self.driver, self.icd):
            p.write_text(p.name)
        self.api = runpy.run_path(str(ROOT/'ps5/strict_binding_cache.py'))
        self.package = runpy.run_path(str(ROOT/'ps5/prepared_cache.py'))
        producer = runpy.run_path(str(ROOT/'ps5/offline_cache.py'))
        profile_tools = runpy.run_path(str(ROOT/'ps5/driver_profile.py'))
        self.seed = self.work/'seed'
        self.seed.write_bytes(b'HKSEED01'+struct.pack('<II', 1, 2))
        self.profile = self.work/'profile'
        self.profile.write_text('RX_VK_GP_LAYOUT=ps5\nRX_VK_GP_TABLE=1\n')
        self.env = self.work/'environment'
        self.env.write_text(json.dumps({'RX_VK_CAPTURE':'0', 'RX_VK_GP_LAYOUT':'ps5',
                                       'RX_VK_PROGRAM_CACHE_ZSTD':'1', 'RX_VK_GPL':'1', 'RX_VK_GP_TABLE':'1'}))
        self.stamp = 23
        self.stamp_text = f'{self.stamp:016x}'
        self.target = dict(layout='ps5', metadata_wire_version=2, cache_stamp=self.stamp_text,
                           translator_stamp=self.package['source_identity']()['translator_stamp'])
        make_request = mesh_request if fallback else request
        self.raw, self.new = make_request(2)
        keep, self.old = make_request(3)
        info = self.descriptor_info()
        self.write_bank(self.base, 3, info)
        compute = struct.pack('<IQ',1,0) + b'fixture compute stage'
        compute_head = struct.pack('<QQI',KEY+1,len(compute),1)
        for name, add in ((self.api['BANK'],compute_head+compute),(self.api['INDEX'],compute_head)):
            with (self.base/name).open('ab') as stream:
                stream.write(add)
        self.write_bank(self.delta/'cache', 2, info)
        self.captured = self.work/'requests'
        self.captured.write_bytes(struct.pack('<8sQ', b'OBSTATE1', 1) + self.raw)
        self.coverage_inputs = {name:self.work/('full-'+name) for name in ('requests','plans','rows')}
        self.coverage_inputs['requests'].write_bytes(struct.pack('<8sQ', b'OBSTATE1', 2) + self.raw + keep)
        for name in ('plans','rows'):
            self.coverage_inputs[name].write_bytes(b'stand-in for the separately tested coverage checker')
        staged = [(KEY, self.new, self.raw)]
        original = [(KEY, self.old, self.raw), (KEY, self.old, keep)]
        (self.base/self.api['KNOWN']).write_bytes(self.api['known_bytes'](original))
        (self.delta/self.api['KNOWN']).write_bytes(self.api['known_bytes'](staged))
        bank, index, pack, catalog = (self.api[n] for n in ('BANK','INDEX','PACK','CATALOG'))
        (self.base/'hyrule_programs.meta.bin').write_bytes(b'OBMETA02'+struct.pack('<Q',self.stamp)+info)
        (self.base/'hyrule_programs.meta.idx').write_bytes(
            b'OBMIDX02'+struct.pack('<6Q',self.stamp,1,KEY+1,16,len(info),len(info)))
        file_sha = lambda path: self.api['file_record'](path)['sha256']
        (self.base/'programs.manifest').write_text(
            f'HYRULE_PROGRAM_BANK_2\ncache_stamp {self.stamp_text}\nseed_programs 1\nseed_stages 2\n'
            f'seed_sha256 {file_sha(self.seed)}\nrecords 3\nfailed 0\nskipped 0\ncapped 0\n'
            f'bank_sha256 {file_sha(self.base/bank)}\nindex_sha256 {file_sha(self.base/index)}\n'
            f'metadata_sha256 {file_sha(self.base/"hyrule_programs.meta.bin")}\n'
            f'metadata_index_sha256 {file_sha(self.base/"hyrule_programs.meta.idx")}\ncomplete 1\n')
        uuid = bytes(range(16))
        blob = struct.pack('<IIII16s', 32, 1, 4098, 11, uuid)
        (self.base/pack).write_bytes(struct.pack('<8sQII16s', b'OBDRV001', self.stamp, 4098, 11, uuid) + blob*3)
        c = int(fallback)
        rows = [(KEY,self.old,40,32,7+c), (KEY,self.old ^ self.api['TWIN'],72,32,5+c), (KEY+1,0,104,32,1)]
        (self.base/catalog).write_bytes(self.api['catalog_bytes'](rows,self.stamp))
        profile = profile_tools['from_profile'](self.profile)
        recipe = runpy.run_path(str(ROOT/'nx2/driver_recipe.py'))['stamp'](ROOT)
        compiler = {'recipe_sha256':recipe, 'frontend_sha256':'f'*64, 'library_sha256':file_sha(self.icd),
                    'runtime_environment':{'RADV_DEBUG':'nongg'}, 'pipeline_profile':profile,
                    'pipeline_profile_sha256':profile_tools['fingerprint'](profile),
                    'console_archive':{'sha256':self.package['PINNED_ARCHIVE']}}
        (self.work/'frontend-build.json').write_text(json.dumps({'executable_sha256':file_sha(self.driver),
                                                                'recipe_sha256':recipe}))
        self.cold = dict(stamp=self.stamp_text, cache_misses=0, failed=0, substituted_networks=0,
                         compute_expected=2*c, compute_completed=2*c, known_expected=1, known_completed=1,
                         programs=2, pipelines=11+2*c, libraries_expected=10, libraries_completed=10)
        stats = dict(self.cold, compute_expected=1+2*c, compute_completed=1+2*c, known_expected=2, known_completed=2,
                     pipelines=13+2*c, programs=3)
        # Selection has its own native tests. Exercise real sealing and the composed proof
        # while controlling just the selection frontend's result for this synthetic package.
        selection = self.package['seal'].__globals__['SELECTION']
        fixture_bytes = b'unit-test selection frontend output'
        def generate_coverage(directory, seed, profile_path, target_identity, **inputs):
            self.assertEqual(inputs,self.coverage_inputs)
            self.assertEqual((seed, profile_path, target_identity),(self.seed,self.profile,self.target))
            (directory/selection['FILE']).write_bytes(fixture_bytes)
        def validate_coverage(directory, seed, profile_path, target_identity):
            self.assertEqual((directory/selection['FILE']).read_bytes(),fixture_bytes)
            return {}
        coverage_stub = patch.dict(selection,generate=generate_coverage,validate=validate_coverage)
        coverage_stub.start()
        self.addCleanup(coverage_stub.stop)
        original_run_path = runpy.run_path
        def use_fixture_coverage(path, *args, **kwargs):
            if Path(path).resolve() == ROOT/'ps5/prepared_cache.py':
                return self.package
            return original_run_path(path, *args, **kwargs)
        package_stub = patch.object(runpy,'run_path',use_fixture_coverage)
        package_stub.start()
        self.addCleanup(package_stub.stop)
        producer['publish'](self.base,stats,compiler)
        self.package['seal'](self.base,self.seed,self.profile,self.target,coverage_inputs=self.coverage_inputs)

    def descriptor_info(self):
        program = self.work/'make-info'
        src = r'''
#include "program_info_wire.h"
#include <cstdio>
int main(int argc, char**) {
    Shader::Info info{};
    Shader::TextureDescriptor texture{};
    texture.type = static_cast<decltype(texture.type)>(3);
    texture.type_fixed = argc == 1;
    texture.count = 1;
    info.texture_descriptors.push_back(texture);
    info.texture_descriptors.push_back(texture);
    std::vector<uint8_t> bytes;
    mkwvk::info_wire::write(bytes, info);
    return std::fwrite(bytes.data(), 1, bytes.size(), stdout) == bytes.size() ? 0 : 1;
}
'''
        includes = ['-I' + str(ROOT/p) for p in ('gpu/vk','gpu/compat','gpu/vk/compat','gpu/vk/eden')]
        subprocess.run(['clang++','-std=c++23','-w',*includes,'-x','c++','-','-o',str(program)],
                       input=src.encode(),check=True)
        return subprocess.check_output([program])

    def write_bank(self, directory, dimension, info):
        stage = struct.pack('<QQQQ',0,0,0,len(info)) + info
        tail = struct.pack('<QB',1,0) + bytes(36) + struct.pack('<Q',2) + stage*2
        bank = bytearray(struct.pack('<IIQ',0x32505348,0,self.stamp))
        index = bytearray(struct.pack('<IIQ',0x58495048,1,self.stamp))
        for flags in (0,32):
            payload = struct.pack('<IQHHBB',flags,1,1,0,dimension,0) + tail
            if self.fallback:
                flags |= 4
                payload = fallback_payload(dimension, flags, info)
            row = struct.pack('<QQI',KEY,len(payload),flags)
            bank.extend(row+payload)
            index.extend(row)
        (directory/self.api['BANK']).write_bytes(bank)
        (directory/self.api['INDEX']).write_bytes(index)

    def frontend(self, command, env):
        if '--identity' in command:
            return json.dumps(self.target)
        if '--states' in command:
            replay = command[2]
            for name in (self.api['BANK'],self.api['INDEX']):
                shutil.copyfile(self.delta/'cache'/name,replay/'cache'/name)
            shutil.copyfile(self.delta/self.api['KNOWN'],replay/self.api['KNOWN'])
            return 'complete'
        if '--verify' in command:
            return 'VERIFY records=2 light=0 completed=0 failed=0\n'
        self.assertEqual(command[-2:], ['--verify-sample','0'])
        self.assertNotIn('HYRULE_DRIVER_POOL',env)
        self.assertFalse(any(Path(env['MESA_SHADER_CACHE_DIR']).iterdir()))
        self.assertEqual(env['MESA_SHADER_CACHE_DISABLE'],'true')
        self.assertEqual(env['RADV_DEBUG'],'nongg')
        return 'driver cache proof reused=0 freshly_checked=2\n' + json.dumps(self.cold) + '\n'

    def compose(self, frontend=None):
        compose = self.api['compose']
        with patch.dict(compose.__globals__, run=frontend or self.frontend):
            return compose(self.base,self.out,self.seed,self.profile,self.delta,self.captured,self.env,
                           self.program,self.driver,self.icd,coverage_inputs=self.coverage_inputs)

    def test_composed_package_validates_and_rejects_rewritten_proofs(self):
        self.prepare_fixture()
        self.compose()
        self.package['validate'](self.out,self.seed,self.profile)
        proof_path = self.out/self.api['PROOF']
        proof = json.loads(proof_path.read_text())
        driver = json.loads((self.out/'driver.manifest.json').read_text())
        self.assertEqual(proof['base_driver'],(self.base/'driver.manifest.json').read_text())
        self.assertEqual(proof['base_completion'],(self.base/'completion.json').read_text())
        self.assertEqual(driver['compiler']['frontend_sha256'],'f'*64)
        self.assertEqual(proof['driver_frontend_sha256'],self.api['file_record'](self.driver)['sha256'])
        for name in (self.api['BANK'],self.api['INDEX']):
            self.assertEqual((self.out/name).read_bytes(),(self.base/name).read_bytes() +
                             (self.delta/'cache'/name).read_bytes()[16:])
        for name in (self.api['PACK'],'hyrule_driver.records.sha256'):
            self.assertEqual((self.out/name).read_bytes(),(self.base/name).read_bytes())
        for field, corrupt in [
            ('rows',[[1,self.old]]), ('delta_known_sha256','0'*64), ('cold_catalog_sha256','0'*64),
            ('delta_files',{}), ('base_driver','{}'), ('base_completion_sha256','0'*64),
            ('cold_log',proof['cold_log'].replace('reused=0','reused=2')),
            ('read_log',proof['read_log'].replace('failed=0','failed=1')),
            ('environment',dict(proof['environment'],RX_VK_CAPTURE='1')),
            ('environment',dict(proof['environment'],RX_VK_GPL='0')),
            ('environment',dict(proof['environment'],RX_VK_GP_TABLE='0'))]:
            with self.subTest(field=field):
                proof_path.write_text(json.dumps(dict(proof,**{field:corrupt})))
                altered = copy.deepcopy(driver)
                identity = self.api['file_record'](proof_path)
                altered['files'][self.api['PROOF']] = identity
                altered['compiler'][self.api['MARKER']] = identity['sha256']
                (self.out/'driver.manifest.json').write_text(json.dumps(altered))
                with self.assertRaises(ValueError):
                    self.package['validate_driver'](self.out,self.profile)

        manifest = self.out/'programs.manifest'
        manifest.write_text(manifest.read_text().replace('seed_programs 1','seed_programs 2'))
        proof['composed_inputs']['programs.manifest'] = self.api['file_record'](manifest)
        proof_path.write_text(json.dumps(proof))
        driver['compiler'][self.api['MARKER']] = self.api['file_record'](proof_path)['sha256']
        with self.assertRaisesRegex(ValueError,'original program manifest'):
            self.api['verify_composition'](self.out,driver)

    def test_composed_mesh_cold_proof_counts_fallback_compute_for_both_records(self):
        self.prepare_fixture(fallback=True)
        self.cold.update(compute_completed=0,compute_expected=0,pipelines=11)
        with self.assertRaisesRegex(ValueError,'cold proof'):
            self.compose()
        self.cold.update(compute_completed=2,compute_expected=2,pipelines=13)
        stats = self.compose()
        self.assertEqual((stats['programs'],stats['libraries_completed'],stats['compute_completed'],
                          stats['known_completed'],stats['pipelines']), (5,20,5,2,27))
        self.package['validate'](self.out,self.seed,self.profile)
        proof = json.loads((self.out/self.api['PROOF']).read_bytes())
        self.assertEqual(proof['schema'],2)

    def test_canonical_dimension_requires_a_fixed_descriptor(self):
        self.prepare_fixture()
        info = subprocess.check_output([self.work/'make-info','dynamic'])
        with tempfile.TemporaryFile() as batch:
            batch.write(struct.pack('<III',len(info),0,3)+info)
            with self.assertRaisesRegex(ValueError,'non-fixed'):
                self.api['verify_fixed'](self.work,batch)

    def test_verified_input_survives_external_delta_change_during_cold_check(self):
        self.prepare_fixture()
        bank = self.delta/'cache'/self.api['BANK']
        good = bank.read_bytes()
        base_pack = self.base/self.api['PACK']
        original_pack = base_pack.read_bytes()
        base_driver = self.base/'driver.manifest.json'
        original_proof = base_driver.read_text()
        def frontend(command, env):
            if '--verify-sample' in command:
                # The operator replaces the external source during the native cold check.
                base_pack.write_bytes(original_pack[:-1] + bytes([original_pack[-1] ^ 1]))
                checked = Path(command[2])/'prepared'/self.api['PACK']
                self.assertEqual(checked.read_bytes(),original_pack)
                base_driver.write_text(original_proof.replace('Zero cache misses.', 'REPLACED'))
                changed = bytearray(good)
                changed[-1] ^= 1
                bank.write_bytes(changed)
            return self.frontend(command,env)
        self.compose(frontend)
        proof = json.loads((self.out/self.api['PROOF']).read_bytes())
        self.assertEqual(proof['base_driver'],original_proof)
        self.assertEqual((self.out/self.api['PACK']).read_bytes(),original_pack)
        self.assertEqual((self.out/self.api['BANK']).read_bytes(),(self.base/self.api['BANK']).read_bytes()+good[16:])


if __name__ == '__main__':
    unittest.main()
