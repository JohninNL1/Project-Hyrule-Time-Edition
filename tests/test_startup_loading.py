"""Native startup behavior and production handoff integration contract."""
from pathlib import Path
import subprocess
import tempfile
ROOT=Path(__file__).resolve().parents[1]
def main():
    menu=(ROOT/'gpu/vk/vk_menu.cpp').read_text()
    assert 'loading_ui::draw(' in menu, 'PS5 still routes to the warm-brown HYRULE preparation view'
    with tempfile.TemporaryDirectory() as d:
        exe=Path(d)/'loading'
        subprocess.run(['c++','-std=c++17','-pthread','-Wall','-Wextra','-Werror','-I'+str(ROOT/'gpu/vk'),str(ROOT/'tests/startup_loading_test.cpp'),'-o',str(exe)],check=True)
        subprocess.run([str(exe)],check=True)
if __name__=='__main__':main()
