"""Compatible shader products upgrade their certificate without GPU regeneration."""
import hashlib,importlib.util,json,pathlib,runpy,tempfile,unittest
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
class UpgradeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  spec=importlib.util.spec_from_file_location('prepare_cache_upgrade',ROOT/'ps5/prepare_cache.py')
  cls.api=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.api)
 def test_valid_existing_gpu_products_only_regenerate_coverage(self):
  self.upgrade(twins=0)
 def test_added_compute_twins_rebuild_driver_products(self):
  # A b112-style workspace: complete GPU products, no compute search twins. Reuse must not skip their drivers.
  self.upgrade(twins=34440)
 def upgrade(self,twins):
  with tempfile.TemporaryDirectory() as td:
   folder=pathlib.Path(td);seed=folder/'seed';seed.write_bytes(b'owner shader seed');profile=folder/'profile';profile.write_text('RX_VK_GP_TABLE=1\n')
   identity={'cache_stamp':'a'*16,'translator_stamp':'b'*16,'metadata_wire_version':2};source={'fixture':'source'}
   model=runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT)
   recipe=runpy.run_path(str(ROOT/'nx2/driver_recipe.py'))['stamp'](ROOT)
   digest=hashlib.sha256(seed.read_bytes()).hexdigest()
   key=identity['cache_stamp']+'-'+digest[:16]+'-'+model[:16]
   suffix=hashlib.sha256(json.dumps(source,sort_keys=True).encode()).hexdigest()[:16]
   prepared=folder/(key+'-'+recipe[:16]+'-'+suffix)/'prepared';prepared.mkdir(parents=True)
   (prepared/'completion.json').write_text('{}');(prepared/'programs.manifest').write_text('existing GPU products')
   data={'programs':{'stamp':identity['cache_stamp']}}
   preflight=mock.Mock();seal=mock.Mock();validate=mock.Mock(side_effect=[ValueError('selection proof is missing'),data])
   package={'source_identity':lambda *args:source,'validate_inputs':mock.Mock(return_value=data),
            'validate':validate,'validate_programs':mock.Mock(),'seal':seal,'SELECTION':{'preflight':preflight},
            'kernels_current':mock.Mock(return_value=False),'validate_kernels':mock.Mock(return_value=['fsr4-lite-1080'])}
   refs={'requests':folder/'requests','plans':folder/'plans','rows':folder/'rows'}
   with mock.patch.dict(self.api.PACKAGES,package),mock.patch.object(self.api,'run') as command,\
        mock.patch.object(self.api,'add_compute_twins',return_value=twins) as add,\
        mock.patch.object(self.api,'reference_inputs',return_value=refs),\
        mock.patch.object(self.api.subprocess,'check_output',return_value=json.dumps(identity)):
    self.assertEqual(self.api.prepare(seed,profile,folder,2),prepared)
   calls=[args.args for args in command.call_args_list]
   add.assert_called_once()
   self.assertEqual(any('--package' in call for call in calls),bool(twins))
   self.assertTrue(any('--export-states' in call for call in calls))
   self.assertEqual(sum('--kernels' in call for call in calls),1)
   preflight.assert_called_once();seal.assert_called_once()
   self.assertEqual(seal.call_args.kwargs['coverage_inputs'],refs)
   self.assertEqual((prepared/'programs.manifest').read_text(),'existing GPU products')
 def test_complete_package_only_gains_the_renderer_kernels(self):
  # A complete package from before FSR 4 Lite: its kernels are compiled and the seal made again, nothing of the guest's; then it is reused as it is.
  for current in (False,True):
   with self.subTest(current=current),tempfile.TemporaryDirectory() as td:
    folder=pathlib.Path(td);seed=folder/'seed';seed.write_bytes(b'owner shader seed');profile=folder/'profile';profile.write_text('RX_VK_GP_TABLE=1\n')
    identity={'cache_stamp':'a'*16,'translator_stamp':'b'*16,'metadata_wire_version':2};source={'fixture':'source'}
    model=runpy.run_path(str(ROOT/'nx2/offline_build_inputs.py'))['producer_identity'](ROOT)
    recipe=runpy.run_path(str(ROOT/'nx2/driver_recipe.py'))['stamp'](ROOT)
    key=identity['cache_stamp']+'-'+hashlib.sha256(seed.read_bytes()).hexdigest()[:16]+'-'+model[:16]
    suffix=hashlib.sha256(json.dumps(source,sort_keys=True).encode()).hexdigest()[:16]
    prepared=folder/(key+'-'+recipe[:16]+'-'+suffix)/'prepared';prepared.mkdir(parents=True);(prepared/'completion.json').write_text('{}')
    data={'programs':{'stamp':identity['cache_stamp']}};seal=mock.Mock()
    package={'source_identity':lambda *args:source,'validate_inputs':mock.Mock(return_value=data),'validate':mock.Mock(return_value=data),'seal':seal,
             'kernels_current':mock.Mock(return_value=current),'validate_kernels':mock.Mock(return_value=['fsr4-lite-1080'])}
    with mock.patch.dict(self.api.PACKAGES,package),mock.patch.object(self.api,'run') as command,\
         mock.patch.object(self.api.subprocess,'check_output',return_value=json.dumps(identity)):
     self.assertEqual(self.api.prepare(seed,profile,folder,2),prepared)
    calls=[args.args for args in command.call_args_list]
    self.assertEqual([call[1] for call in calls if call[0]=='nx2/build_offline_driver.py'],[] if current else ['--kernels'])
    self.assertFalse(any('--package' in call or 'nx2/prepare_program_bank.py' in call for call in calls))
    self.assertEqual(seal.call_count,0 if current else 1)
 def test_stale_reference_seed_is_refused_before_export(self):
  with tempfile.TemporaryDirectory() as td:
   folder=pathlib.Path(td);seed=folder/'seed';seed.write_bytes(b'correct');work=folder/'work'
   ref=work/'reference-plans';ref.mkdir(parents=True);(ref/'hyrule_shaders.bin').write_bytes(b'different')
   selection={'reference_provenance':mock.Mock(side_effect=ValueError('old reference'))}
   with mock.patch.dict(self.api.PACKAGES,{'SELECTION':selection}),mock.patch.object(self.api.subprocess,'run') as export:
    with self.assertRaisesRegex(ValueError,'different owner shader seed'):
     self.api.reference_inputs(work,seed,folder/'requests',folder/'tool',{},{} )
   export.assert_not_called();self.assertEqual((ref/'hyrule_shaders.bin').read_bytes(),b'different')
if __name__=='__main__':unittest.main()
