"""ps5/tools/check_nup.py takes 1.1.1 under the game's own title ID or the update's, and nothing else."""
from pathlib import Path
import runpy, sys
ROOT=Path(__file__).resolve().parents[1]
GAME,UPDATE,NEW,OLD=0x0400486024DEC000,0x0400486024DEC800,131072,65536


def answer(module,titles):
    class Package:
        def __init__(self,path,strict):
            self.titles=[dict(id=i,version=v,exefs=0,romfs=0) for i,v in titles];self.files=[];self.file_details=[]
        def verify_walk(self,node):return []
    module['nupmod'].Nup=Package;argv=sys.argv
    sys.argv=['check_nup.py','x.nup']
    try:return module['main']()
    finally:sys.argv=argv


def main():
    module=runpy.run_path(str(ROOT/'ps5/tools/check_nup.py'))
    assert answer(module,[(GAME,NEW)])==0                    # the update merged into the game
    assert answer(module,[(GAME,OLD),(UPDATE,NEW)])==0       # both, the newest is the one used
    assert answer(module,[(GAME,OLD)])==1                    # no update
    assert answer(module,[(UPDATE,OLD)])==1
    assert answer(module,[(GAME+0x1000,NEW)])==1             # another game
    print('PASS: 1.1.1 under either title ID, and no other game or version')


if __name__=='__main__':main()
