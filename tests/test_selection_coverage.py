"""The release gate binds complete native selection coverage to actual inputs."""
import importlib.util,json,pathlib,tempfile,unittest
import subprocess
from unittest import mock
ROOT=pathlib.Path(__file__).resolve().parents[1]
class CoverageTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  p=ROOT/'ps5/selection_coverage.py'
  if not p.exists():raise AssertionError('Complete selection coverage gate is missing')
  spec=importlib.util.spec_from_file_location('selection_coverage',p);cls.api=importlib.util.module_from_spec(spec);spec.loader.exec_module(cls.api)
 def test_actual_environment_matching_rules(self):
  policy=self.api.matching_policy
  self.assertEqual(policy({}),'ps5-canonical-v1')
  for value in ('0','','off','false','nonsense','0x1'):
   self.assertEqual(policy({'RX_VK_CAPTURE':value}),'ps5-strict-capture-off-v1')
  self.assertEqual(policy({'RX_VK_CAPTURE':'1'}),'ps5-canonical-v1')
  self.assertEqual(policy({'RX_VK_HANDLES_LIVE':'false'}),'ps5-canonical-v1')
  self.assertEqual(policy({'RX_VK_REGISTER_AT_ONCE':'yes'}),'ps5-strict-capture-off-v1')
 def test_missing_incomplete_foreign_and_short_native_coverage_rejected(self):
  expect={'states':7,'seed':3,'records':9,'compute':1,'driver':9,'search':1,'compute_search':0,'substituted':0,'cache_stamp':'a'*16,'translator_stamp':'b'*16,'matching_policy':'ps5-canonical-v1'}
  result={'schema':2,'compute_search_expected':0,'compute_search_checked':0,'scope':'all','complete':True,'failed':0,'states_expected':7,'states_checked':7,'seed_expected':3,'seed_checked':3,'records_checked':9,'compute_checked':1,'driver_checked':9,'search_checked':2,'search_records_checked':1,'substituted_checked':0,'cache_stamp':'a'*16,'translator_stamp':'b'*16,'matching_policy':'ps5-canonical-v1'}
  self.api.check_result(result,expect)
  for field,value in [('scope','programs'),('complete',False),('failed',1),('states_checked',6),('seed_checked',2),('records_checked',8),('driver_checked',8),('matching_policy','ps5-strict-capture-off-v1'),('cache_stamp','c'*16)]:
   with self.subTest(field=field),self.assertRaises(ValueError):self.api.check_result(dict(result,**{field:value}),expect)
  classes=dict(expect,recipes=2)
  counted=dict(result,recipe_expected=2,recipe_checked=2,captured_expected=5,captured_checked=5)
  self.api.check_result(counted,classes)
  with self.assertRaises(ValueError):self.api.check_result(dict(counted,recipe_checked=1),classes)
  maps=dict(classes,scope='map',variants=8)
  current=dict(counted,scope='map',maps_expected=7,maps_checked=7,variants_expected=8,variants_checked=8,
               states_checked=5,captured_checked=3,capture_unresolved=2,capture_match_failures=0)
  self.api.check_result(current,maps)
  for field,value in [('maps_checked',6),('variants_checked',7),('capture_match_failures',1),('capture_unresolved',1)]:
   with self.subTest(field=field),self.assertRaises(ValueError):self.api.check_result(dict(current,**{field:value}),maps)
 def test_compute_search_coverage_is_required(self):
  # The b112 package: reachable compute bases without twins, accepted by a schema 1 checker.
  expect={'states':7,'seed':3,'records':10,'compute':2,'driver':10,'search':2,'compute_search':1,'substituted':0,'cache_stamp':'a'*16,'translator_stamp':'b'*16,'matching_policy':'ps5-canonical-v1'}
  result={'schema':2,'scope':'all','complete':True,'failed':0,'states_expected':7,'states_checked':7,'seed_expected':3,'seed_checked':3,'records_checked':10,'compute_checked':2,'driver_checked':10,'search_checked':2,'search_records_checked':2,'substituted_checked':0,'compute_search_expected':1,'compute_search_checked':1,'cache_stamp':'a'*16,'translator_stamp':'b'*16,'matching_policy':'ps5-canonical-v1'}
  self.api.check_result(result,expect)
  for change in [{'schema':1},{'compute_search_checked':0},{'compute_search_expected':2,'compute_search_checked':2},{'compute_search_expected':None}]:
   with self.subTest(change=change),self.assertRaises(ValueError):self.api.check_result({k:v for k,v in dict(result,**change).items() if v is not None},expect)
  with self.assertRaises(ValueError):self.api.check_result(result,dict(expect,compute_search=0))
  classes=self.api.record_classes([1|16,33|16,0,32,65])
  self.assertEqual(classes,{'compute':2,'search':2,'compute_search':1,'variants':2,'substituted':1})
 def test_missing_proof_cannot_validate(self):
  with tempfile.TemporaryDirectory() as td:
   with self.assertRaisesRegex(ValueError,'selection coverage'):
    self.api.validate(pathlib.Path(td),pathlib.Path(td)/'seed',None,{})
 def test_stale_object_validation_failure_prevents_checker_attestation(self):
  error=subprocess.CalledProcessError(1,['offline-object-validation'])
  with mock.patch.object(self.api.subprocess,'run',side_effect=error) as validate, mock.patch.object(self.api,'builder') as build:
   with self.assertRaises(subprocess.CalledProcessError):self.api.validated_builder()
   build.assert_not_called()
   self.assertIn('build_offline_bank.py',str(validate.call_args.args[0]))
   self.assertTrue(validate.call_args.kwargs['check'])
if __name__=='__main__':unittest.main()
