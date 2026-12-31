"""Run the production native Lossless wrapper on Vulkan; optional verified local pack."""
from pathlib import Path
import argparse
import os
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser();p.add_argument('--pack',type=Path);a=p.parse_args()
    runtime=ROOT/'gpu/vk';vendor=ROOT/'gpu/third_party/lsfg-vk'
    assert (runtime/'vk_lossless.cpp').exists(), 'Native Lossless runtime is missing'
    with tempfile.TemporaryDirectory() as work:
        d=Path(work)
        vma=d/'vma.cpp';vma.write_text('#include "vk_lossless_loader.h"\n#define VMA_IMPLEMENTATION\n#include <vk_mem_alloc.h>\n')
        base=['c++','-std=c++20','-O1','-DVMA_STATIC_VULKAN_FUNCTIONS=0','-DVMA_DYNAMIC_VULKAN_FUNCTIONS=1',
              '-D__PROSPERO__','-DHOOKSHOT_LOSSLESS', '-I'+str(runtime),'-I'+str(vendor),
              '-I'+str(ROOT/'deps/cpm/vulkanheaders/v1.4.345/include'),
              '-I'+str(ROOT/'deps/cpm/vulkanmemoryallocator/v3.3.0/include')]
        sources=[ROOT/'tests/lossless_runtime_test.cpp',runtime/'vk_lossless.cpp',runtime/'vk_lossless_loader.cpp',vma,
                 *sorted(vendor.glob('lsfg_*.cpp'))]
        objects=[]
        for i,s in enumerate(sources):
            flags=['-DVK_NO_PROTOTYPES','-include',str(runtime/'vk_lossless_loader.h')]
            if s.parent==vendor:flags.append('-DPS5_LOSSLESS_SOURCE')
            if s.name=='lossless_runtime_test.cpp':flags=[]
            obj=d/f'{i}.o'
            subprocess.run([*base,*flags,'-c',str(s),'-o',str(obj)],check=True)
            objects.append(str(obj))
        exe=d/'runtime'
        subprocess.run(['c++',*objects,'-l:libvulkan.so.1','-o',str(exe)],check=True)
        env={**os.environ,'VK_DRIVER_FILES':'/usr/share/vulkan/icd.d/lvp_icd.json',
             'VK_ICD_FILENAMES':'/usr/share/vulkan/icd.d/lvp_icd.json'}
        subprocess.run([str(exe),'invalid',str(d)],env=env,check=True,timeout=180)
        if a.pack:subprocess.run([str(exe),'pixels',str(a.pack.resolve())],env=env,check=True,timeout=180)


if __name__=='__main__':main()
