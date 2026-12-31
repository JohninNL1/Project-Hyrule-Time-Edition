"""Archive-bound host compiler refuses unrelated or modified compiler inputs."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / 'ps5/offline_driver.py'

class OfflineDriverTests(unittest.TestCase):
    def driver(self):
        self.assertTrue(MODULE.is_file(), 'archive-bound host compiler is missing')
        spec = importlib.util.spec_from_file_location('ps5_offline_driver', MODULE)
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        return mod

    def test_extract_helpers_preserves_original_serialized_nir(self):
        driver = self.driver()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'helper.cpp').write_text('const unsigned* fixture() { static const unsigned impl_0_nir[2] = {1, 2}; return impl_0_nir; }')
            subprocess.run(['clang++', '-c', '-O0', '-fdata-sections', str(root/'helper.cpp'), '-o', str(root/'helper.o')], check=True)
            subprocess.run(['ar', 'rcs', str(root/'helpers.a'), str(root/'helper.o')], check=True)
            # Both words must survive; replacing arrays with zeros would fail.
            arrays = driver.serialized_nir_arrays(root/'helpers.a')
            self.assertEqual(arrays, {'fixture': bytes.fromhex('0100000002000000')})

    def test_rewrite_generated_helpers_binds_original_array_and_checks_names(self):
        driver = self.driver()
        original = 'void fixture() { static const uint32_t impl_0_nir[1] = {0x9}; use(sizeof(impl_0_nir)); }'
        changed = driver.replace_serialized_nir(original, {'fixture': bytes.fromhex('0100000002000000')})
        self.assertIn('impl_0_nir[2]', changed)
        self.assertIn('0x00000001, 0x00000002', changed)
        self.assertIn('use(sizeof(impl_0_nir))', changed)
        with self.assertRaisesRegex(ValueError, 'helper names'):
            driver.replace_serialized_nir(original, {'other': b'\x00'*4})

    def test_console_archive_is_verified_before_reading_helpers(self):
        driver = self.driver()
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'wrong.a'; path.write_bytes(b'wrong')
            with self.assertRaisesRegex(ValueError, 'archive pin mismatch'):
                driver.verify_console_archive(path, driver.read_pin())

    def test_duplicate_unrelated_ar_members_do_not_hide_helpers(self):
        driver = self.driver()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'x.c').write_text('int x;')
            subprocess.run(['clang', '-c', str(root/'x.c'), '-o', str(root/'x.o')], check=True)
            subprocess.run(['ar', 'q', str(root/'a.a'), str(root/'x.o'), str(root/'x.o')], check=True, capture_output=True)
            self.assertEqual(len(driver.archive_members(root/'a.a')), 2)

    def test_environment_cannot_select_pc_gpu_or_override_compiler(self):
        driver = self.driver()
        env = driver.clean_environment({'PATH':'/bin', 'RADV_FORCE_FAMILY':'navi21', 'VK_DRIVER_FILES':'other',
                                       'MESA_VK_DEVICE_SELECT':'other', 'CXXFLAGS':'-ffast-math', 'LD_PRELOAD':'evil'})
        self.assertEqual(env, {'PATH':'/bin'})

if __name__ == '__main__': unittest.main()
