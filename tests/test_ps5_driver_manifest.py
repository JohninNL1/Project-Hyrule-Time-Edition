"""An interrupted or partial compiler run cannot publish driver completion."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
class ManifestTests(unittest.TestCase):
 def module(self):
  path=ROOT/'ps5/offline_cache.py';self.assertTrue(path.is_file(),'driver completion publisher is missing')
  spec=importlib.util.spec_from_file_location('offline_cache',path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
 def test_partial_coverage_cannot_publish(self):
  mod=self.module()
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp)
   stats={'libraries_expected':2,'libraries_completed':1,'compute_expected':1,'compute_completed':1,'failed':0,'cache_misses':0,'known_expected':0,'known_completed':0}
   with self.assertRaisesRegex(ValueError,'incomplete'):
    mod.publish(root,stats,{})
   self.assertFalse((root/'driver.manifest').exists());self.assertFalse((root/'driver.manifest.json').exists())
 def test_no_compute_coverage_cannot_publish(self):
  mod=self.module()
  with tempfile.TemporaryDirectory() as temp:
   with self.assertRaisesRegex(ValueError,'incomplete'):
    mod.publish(Path(temp),{'libraries_expected':2,'libraries_completed':2,'compute_expected':0,'compute_completed':0,'failed':0,'cache_misses':0,'known_expected':0,'known_completed':0},{})
if __name__=='__main__':unittest.main()
