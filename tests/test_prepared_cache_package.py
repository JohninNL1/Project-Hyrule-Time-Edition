"""Exercise prepared-release publication against truncation, changed inputs and incomplete coverage."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import tempfile
import runpy
import shutil
import unittest
from unittest import mock
ROOT=Path(__file__).resolve().parents[1]
class PackageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=ROOT/'ps5/prepared_cache.py'
        if not path.is_file():raise AssertionError('Prepared release packaging does not exist: old builder can publish a converting title')
        spec=importlib.util.spec_from_file_location('prepared_cache',path);cls.api=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.api)
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.seed=self.root/'owner-seed.bin';self.seed.write_bytes(b'HKSEED01'+struct.pack('<II',1,1))
        self.bundle=self.root/'prepared';self.bundle.mkdir();self.stamp=0x12345678
        bank=struct.pack('<IIQ',0x32505348,0,self.stamp)+struct.pack('<QQI',8,4,0)+b'code'
        idx=struct.pack('<IIQ',0x58495048,1,self.stamp)+struct.pack('<QQI',8,4,0)
        (self.bundle/'hyrule_programs.zst.bin').write_bytes(bank);(self.bundle/'hyrule_programs.zst.idx').write_bytes(idx)
        meta=b'OBMETA02'+struct.pack('<Q',self.stamp);meta_index=b'OBMIDX02'+struct.pack('<QQ',self.stamp,0)
        (self.bundle/'hyrule_programs.meta.bin').write_bytes(meta);(self.bundle/'hyrule_programs.meta.idx').write_bytes(meta_index)
        digest=lambda data:hashlib.sha256(data).hexdigest()
        manifest=f'HYRULE_PROGRAM_BANK_2\ncache_stamp {self.stamp:016x}\nseed_programs 1\nseed_stages 1\nseed_sha256 {digest(self.seed.read_bytes())}\nrecords 1\nfailed 0\nskipped 0\ncapped 0\nbank_sha256 {digest(bank)}\nindex_sha256 {digest(idx)}\nmetadata_sha256 {digest(meta)}\nmetadata_index_sha256 {digest(meta_index)}\ncomplete 1\n'
        (self.bundle/'programs.manifest').write_text(manifest)
        self.profile=self.root/'profile.txt';self.profile.write_text('RX_VK_GP_TABLE=1\nRX_VK_MESH_NOCULL=2c56dc1006942f74\n')
        # Native selection is exercised by test_prepared_selection_check.py. This
        # schema fixture deliberately contains no executable guest shader.
        self.real_selection=dict(self.api.SELECTION)
        coverage=self.bundle/self.api.SELECTION['FILE']
        coverage.write_text('{"fixture-only":true}\n');coverage.chmod(0o666)
        def schema_coverage(directory,*args,**kwargs):
            path=Path(directory)/self.api.SELECTION['FILE']
            if not path.is_file() or path.read_text()!='{"fixture-only":true}\n':
                raise ValueError('fixture selection coverage is missing')
            return {'fixture-only':True}
        patch=mock.patch.dict(self.api.SELECTION,{'generate':schema_coverage,'validate':schema_coverage})
        patch.start();self.addCleanup(patch.stop)
    def install_driver_schema_fixture(self):
        # Actual driver compilation/reload is verified by the native driver tests.
        vendor,device,uuid=0x1002,0x13e9,bytes(range(16))
        pack=struct.pack('<8sQII16s',b'OBDRV001',self.stamp,vendor,device,uuid)
        blob=struct.pack('<IIII16s',32,1,vendor,device,uuid)+b'cache'
        index=struct.pack('<8sQQ5Q',b'OBDIX001',self.stamp,1,8,0,len(pack),len(blob),1)
        (self.bundle/'hyrule_driver.pack').write_bytes(pack+blob)
        (self.bundle/'hyrule_driver.pack.idx').write_bytes(index)
        (self.bundle/'known_states.bin').write_bytes(b'OBKNOWN1'+struct.pack('<Q',1))
        producer=runpy.run_path(str(ROOT/'ps5/offline_cache.py'))
        options=runpy.run_path(str(ROOT/'ps5/driver_profile.py'))
        pipeline_profile=options['from_profile'](self.profile)
        recipe=runpy.run_path(str(ROOT/'nx2/driver_recipe.py'))['stamp'](ROOT)
        stats={'stamp':f'{self.stamp:016x}','programs':1,'libraries_expected':1,'libraries_completed':1,
               'compute_expected':1,'compute_completed':1,'known_expected':1,'known_completed':1,'failed':0,'cache_misses':0}
        producer['publish'](self.bundle,stats,{'console_archive':{'sha256':self.api.PINNED_ARCHIVE},'recipe_sha256':recipe,
                            'frontend_sha256':'0'*64,
                            'pipeline_profile':pipeline_profile,'pipeline_profile_sha256':options['fingerprint'](pipeline_profile)})
        return {'cache_stamp':f'{self.stamp:016x}','translator_stamp':self.api.source_identity()['translator_stamp'],
                'metadata_wire_version':2,'layout':'ps5'}
    def test_complete_source_profile_inventory_can_stage_atomically(self):
        identity=self.install_driver_schema_fixture()
        before={p.name:p.read_bytes() for p in self.bundle.iterdir()}
        completion=self.api.seal(self.bundle,self.seed,self.profile,identity)
        added={'records.manifest','hyrule_programs.records.sha256','hyrule_driver.records.sha256'}
        self.assertEqual(set(completion['files'])-set(before),added)
        self.assertEqual({name:(self.bundle/name).read_bytes() for name in before},before)
        self.api.validate(self.bundle,self.seed,self.profile)
        app=self.root/'app';app.mkdir()
        target=self.api.stage(self.bundle,app,self.seed,self.profile)
        self.assertTrue((target/'completion.json').is_file())
        self.assertTrue(all((target/name).read_bytes()==(self.bundle/name).read_bytes() for name in added))
        if os.name=='posix':
            self.assertEqual(target.stat().st_mode&0o777,0o777)
            for name in added:
                self.assertEqual((self.bundle/name).stat().st_mode&0o777,0o666)
                self.assertEqual((target/name).stat().st_mode&0o777,0o666)
            for name in (*completion['files'],'completion.json'):
                self.assertEqual((target/name).stat().st_mode&0o777,0o666)
        with self.assertRaisesRegex(ValueError,'already exists'):self.api.stage(self.bundle,app,self.seed,self.profile)
    def test_release_seal_requires_actual_selection_proof(self):
        identity=self.install_driver_schema_fixture()
        (self.bundle/self.api.SELECTION['FILE']).unlink()
        with mock.patch.dict(self.api.SELECTION,self.real_selection):
            with self.assertRaisesRegex(ValueError,'selection coverage'):
                self.api.seal(self.bundle,self.seed,self.profile,identity)
        self.assertFalse((self.bundle/'completion.json').exists())
    def test_seal_upgrades_old_package_and_validation_requires_record_inventory(self):
        identity=self.install_driver_schema_fixture()
        completion=self.api.seal(self.bundle,self.seed,self.profile,identity)
        completion['files'].pop('records.manifest',None)
        (self.bundle/'records.manifest').unlink(missing_ok=True)
        (self.bundle/'completion.json').write_text(json.dumps(completion))
        with self.assertRaises(ValueError):
            self.api.validate(self.bundle,self.seed,self.profile)
        upgraded=self.api.seal(self.bundle,self.seed,self.profile,completion['target_identity'])
        self.assertIn('records.manifest',upgraded['files'])
        self.assertEqual(self.api.validate(self.bundle,self.seed,self.profile),upgraded)
    def test_translated_profile_change_rejected_but_ui_change_keeps_cache(self):
        identity=self.install_driver_schema_fixture();self.api.seal(self.bundle,self.seed,self.profile,identity)
        self.profile.write_text(self.profile.read_text()+'HOS_OUTPUT_RES=1280x720\nRX_VK_FRAMEGEN=1\n')
        self.api.validate(self.bundle,self.seed,self.profile)
        self.profile.write_text(self.profile.read_text()+'RX_VK_NO_F16=1\n')
        with self.assertRaisesRegex(ValueError,'translated profile'):self.api.validate(self.bundle,self.seed,self.profile)
    def test_foreign_target_cannot_seal_or_stage(self):
        identity=self.install_driver_schema_fixture();identity['cache_stamp']='0'*16
        with self.assertRaisesRegex(ValueError,'target identity'):self.api.seal(self.bundle,self.seed,self.profile,identity)
        self.assertFalse((self.bundle/'completion.json').exists())
    def test_driver_pipeline_profile_change_is_rejected(self):
        identity=self.install_driver_schema_fixture();self.api.seal(self.bundle,self.seed,self.profile,identity)
        self.profile.write_text(self.profile.read_text()+'RX_VK_NO_A2C=1\n')
        with self.assertRaisesRegex(ValueError,'driver.*profile'):
            self.api.validate(self.bundle,self.seed,self.profile)
    def test_known_state_inputs_invalidate_identity_without_stamping_editorial_notes(self):
        tree=self.root/'source';(tree/'nx2').mkdir(parents=True)
        lists=tree/'assets/pipeline_states';(lists/'contrib').mkdir(parents=True)
        shutil.copyfile(ROOT/'nx2/pipeline_states.py',tree/'nx2/pipeline_states.py')
        first=self.api.known_state_identity(tree)
        (lists/'README.md').write_text('editorial note')
        self.assertEqual(self.api.known_state_identity(tree),first)
        record=lists/'contrib/new-route.bin.xz';record.write_bytes(b'new state source')
        added=self.api.known_state_identity(tree);self.assertNotEqual(first,added)
        record.write_bytes(b'changed state source')
        self.assertNotEqual(added,self.api.known_state_identity(tree))
    def test_program_inventory_checks_actual_record_heads(self):
        self.api.validate_programs(self.bundle,self.seed)
        # Index bytes/counts still fit and its new digest is truthful, but it names a different record.
        index=self.bundle/'hyrule_programs.zst.idx';index.write_bytes(index.read_bytes()[:16]+struct.pack('<QQI',9,4,0))
        path=self.bundle/'programs.manifest';s=path.read_text();line=next(x for x in s.splitlines() if x.startswith('index_sha256 '));path.write_text(s.replace(line,'index_sha256 '+hashlib.sha256(index.read_bytes()).hexdigest()))
        with self.assertRaisesRegex(ValueError,'record'):self.api.validate_programs(self.bundle,self.seed)
    def test_changed_seed_with_same_size_is_rejected(self):
        self.seed.write_bytes(b'changed content!')
        with self.assertRaisesRegex(ValueError,'seed'):self.api.validate_programs(self.bundle,self.seed)
    def test_truncated_or_incomplete_artifacts_are_rejected(self):
        for name in ('hyrule_programs.zst.bin','hyrule_programs.zst.idx','programs.manifest'):
            with self.subTest(name=name):
                path=self.bundle/name;old=path.read_bytes();path.write_bytes(old[:-1])
                with self.assertRaises(ValueError):self.api.validate_programs(self.bundle,self.seed)
                path.write_bytes(old)
        p=self.bundle/'programs.manifest';p.write_text(p.read_text().replace('failed 0','failed 1'))
        with self.assertRaisesRegex(ValueError,'incomplete'):self.api.validate_programs(self.bundle,self.seed)
    def test_no_program_only_bundle_can_be_published(self):
        with self.assertRaisesRegex(ValueError,'driver'):self.api.seal(self.bundle,self.seed)
        self.assertFalse((self.bundle/'completion.json').exists())
if __name__=='__main__':unittest.main()
