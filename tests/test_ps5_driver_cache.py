"""The real runtime pipeline builder must produce reusable PS5 libraries on PC."""
from pathlib import Path
import subprocess
import tempfile
import struct
import unittest
ROOT=Path(__file__).resolve().parents[1]
class DriverCacheTests(unittest.TestCase):
 def test_real_runtime_builder_supports_verified_cache_roundtrip(self):
  source=ROOT/'gpu/offline_driver_pipelines.cpp'
  self.assertTrue(source.is_file(), 'runtime driver cache frontend is missing')
  # The host integration command executes the real renderer and pinned ICD.
  subprocess.run(['python3',str(ROOT/'nx2/build_offline_driver.py'),'--self-test'],cwd=ROOT,check=True)
 def test_truncated_portable_state_input_is_rejected(self):
  executable=ROOT/'work/startup-driver/offline_driver_cache'
  if not executable.exists():subprocess.run(['python3',str(ROOT/'nx2/build_offline_driver.py')],cwd=ROOT,check=True)
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);source=root/'states.bin';source.write_bytes(b'HKSTATE2'+struct.pack('<I',552)+b'\0')
   result=subprocess.run([str(executable),str(ROOT/'work/ps5-offline-driver/build/src/amd/vulkan/libvulkan_radeon.so'),temp,'--export-states',str(source),str(root/'out.bin')],capture_output=True,text=True)
   self.assertNotEqual(result.returncode,0,'truncated state record was silently dropped')
   self.assertFalse((root/'out.bin').exists())
if __name__=='__main__':unittest.main()
