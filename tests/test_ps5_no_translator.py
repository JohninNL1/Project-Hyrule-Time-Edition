"""Verify a real PS5 shader object has no lowering/translation/emission dependency."""
from pathlib import Path
import argparse
import subprocess
ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--object',required=True,type=Path)
    p.add_argument('--nm',type=Path,default=ROOT/'deps/llvm/bin/llvm-nm')
    a=p.parse_args()
    text=subprocess.check_output([str(a.nm),'-C',str(a.object)],text=True)
    # These are actual code generation engines, not the metadata/key lookup used to open prepared records.
    banned=['Shader::Ampere::LowerToMaxwell(', 'Shader::Maxwell::TranslateProgram(',
            'Shader::Backend::SPIRV::EmitSPIRV(', 'Shader::IR::DumpProgram(']
    lines=[line for line in text.splitlines() if any(name in line for name in banned)]
    assert not lines,'PS5 executable still depends on runtime shader generation:\n'+'\n'.join(lines)
    print('PASS: actual PS5 object contains no guest shader lowering, translation, emission or IR dump engine')
if __name__=='__main__':main()
