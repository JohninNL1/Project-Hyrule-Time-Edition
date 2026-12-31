import importlib.util
from pathlib import Path
import unittest
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('driver_profile',ROOT/'ps5/driver_profile.py');profile=importlib.util.module_from_spec(spec);spec.loader.exec_module(profile)
class DriverProfileTests(unittest.TestCase):
 def test_defaults_match_actual_pinned_environment(self):
  self.assertEqual(profile.from_profile({}),profile.from_environment({'RADV_DEBUG':'nongg','RX_VK_GPL':'1'}))
 def test_absent_and_empty_values_have_one_identity(self):
  self.assertEqual(profile.from_environment({}),profile.from_environment({'RX_VK_NO_A2C':''}))
 def test_pipeline_option_changes_identity(self):
  self.assertNotEqual(profile.fingerprint(profile.from_profile({'RX_VK_NO_A2C':'0'})),profile.fingerprint(profile.from_profile({'RX_VK_NO_A2C':'1'})))
 def test_unsupported_driver_debug_profile_is_refused(self):
  with self.assertRaises(ValueError):profile.from_profile({'RADV_DEBUG':''})
 def test_disabled_gpl_or_unsupported_options_are_refused(self):
  for values in ({'RX_VK_GPL':'0'},{'RX_VK_GPL':''},{'RX_VK_NOOPT':'1'},{'RX_VK_GPL_NO_CACHE':'1'},{'HOS_PS5_NGG':'1'}):
   with self.subTest(values=values),self.assertRaises(ValueError):profile.from_profile(values)
if __name__=='__main__':unittest.main()
