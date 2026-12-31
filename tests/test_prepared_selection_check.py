"""Exercise the actual strict shader matcher and stage numbering on the host."""
from pathlib import Path
import json
import runpy
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class SelectionCheck(unittest.TestCase):
    def test_map_scope_does_not_report_a_capture_proof(self):
        builder = runpy.run_path(str(ROOT / 'nx2/build_prepared_selection_check.py'))
        executable = builder['build']()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            for scope, args in (('map', ()), ('map-programs', ('--program-only',))):
                with self.subTest(scope=scope):
                    result = subprocess.run([executable, path / 'prepared', path, path / 'requests', path / 'plans',
                                             path / 'rows', '--map-only', *args], text=True, capture_output=True)
                    self.assertEqual(result.returncode, 7, result.stderr)
                    report = json.loads(result.stdout.splitlines()[-1])
                    self.assertEqual(report['scope'], scope)
                    self.assertFalse(report['complete'])
                    self.assertEqual(report['maps_checked'], 0)

    def test_checker_admits_the_pinned_driver_only(self):
        # 2026-12-30: the checker kept the old driver's pipeline cache UUID after the driver was replaced, and refused a good package
        # after an hour of compiling. The identity has one source now: ps5/driver/manifest.json.
        manifest = json.loads((ROOT / 'ps5/driver/manifest.json').read_text())['pipeline_cache']
        self.assertRegex(manifest['uuid'], r'^[0-9a-f]{32}$')
        checker = (ROOT / 'gpu/prepared_selection_check.cpp').read_text()
        self.assertIn('HYRULE_DRIVER_UUID+i*2', checker)
        self.assertNotRegex(checker, r'id\.uuid\s*=\s*\{')
        executable = runpy.run_path(str(ROOT / 'nx2/build_prepared_selection_check.py'))['build']()
        self.assertIn(manifest['uuid'].encode(), executable.read_bytes())

    def test_strict_bindings_and_fallback_stages(self):
        source = ROOT / 'nx2/build_prepared_selection_check.py'
        self.assertTrue(source.is_file(), 'Native prepared shader-selection checker is missing')
        builder = runpy.run_path(str(source))
        executable = builder['build']()
        for policy, argument in (('strict', '--self-test'), ('canonical', '--self-test-canonical')):
            with self.subTest(policy=policy):
                result = subprocess.run([executable, argument], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f'{policy} prepared selection self-test passed', result.stdout)

    def test_reachable_compute_programs_require_prepared_search_twins(self):
        # b112 exited on PS5: key 5b9ba94d1c822e80 (stage 5, global memory, no render area) shipped base-only.
        builder = runpy.run_path(str(ROOT / 'nx2/build_prepared_selection_check.py'))
        result = subprocess.run([builder['build'](), '--self-test-compute-search'], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('compute search prepared selection self-test passed', result.stdout)

    def test_map_report_carries_compute_search_counts(self):
        builder = runpy.run_path(str(ROOT / 'nx2/build_prepared_selection_check.py'))
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            result = subprocess.run([builder['build'](), path / 'prepared', path, path / 'requests', path / 'plans',
                                     path / 'rows', '--map-only'], text=True, capture_output=True)
            report = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual(report['schema'], 2)
            self.assertIn('compute_search_expected', report)
            self.assertIn('compute_search_checked', report)


if __name__ == '__main__':
    unittest.main()
