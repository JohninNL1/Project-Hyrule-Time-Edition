"""A full title build must reject missing PC preparation before it can compile or link."""
import os
from pathlib import Path
import subprocess
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
class PreparedBuildTest(unittest.TestCase):
    def test_missing_prepared_bundle_blocks_full_build(self):
        env=dict(os.environ)
        env.pop('PS5_PREPARED_CACHE',None)
        result=subprocess.run([sys.executable,'-I',str(ROOT/'ps5/build.py'),'--jobs','1'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('PS5_PREPARED_CACHE',result.stderr)
        self.assertNotIn('files, 1 jobs',result.stdout)
if __name__=='__main__':unittest.main()
