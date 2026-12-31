"""Compile the PS5 CPU mapping, coverage, update batching and generation fixture."""
from pathlib import Path
import subprocess
import tempfile

root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as d:
    exe=Path(d)/'coverage'
    subprocess.run(['c++','-std=c++20','-O2','-Wall','-Wextra','-Werror','-D__PROSPERO__',
                    '-I'+str(root/'gpu/vk'),root/'tests/global_table_coverage.cpp','-o',exe],check=True)
    subprocess.run([exe],check=True)
