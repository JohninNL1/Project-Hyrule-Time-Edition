"""Private pack staging is bounded, pinned, and preserves an existing destination on rejection."""
from pathlib import Path
import argparse
import importlib.util
import tempfile
ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser();p.add_argument('--pack',type=Path);a=p.parse_args()
    assert (ROOT/'ps5/lossless_assets.py').exists(),'Verified Lossless staging module missing'
    spec=importlib.util.spec_from_file_location('assets',ROOT/'ps5/lossless_assets.py')
    assets=importlib.util.module_from_spec(spec);spec.loader.exec_module(assets)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);bad=root/'bad';bad.write_bytes(bytes(327948));out=root/'out';out.write_bytes(b'baseline')
        try:assets.stage_pack(bad,out)
        except ValueError:pass
        else:raise AssertionError('Unpinned shader pack accepted')
        assert out.read_bytes()==b'baseline' and not (root/'out.tmp').exists()
        bad.write_bytes(b'wrong size')
        try:assets.verify_pack(bad)
        except ValueError:pass
        else:raise AssertionError('Wrong size accepted')
        if a.pack:
            expected=assets.verify_pack(a.pack)
            assert expected['bytes']==327948
            assert assets.stage_pack(a.pack,out)==expected and assets.verify_pack(out)==expected
    print('PASS: private Lossless pack staging, size/digest checks and destination preservation')


if __name__=='__main__':main()
