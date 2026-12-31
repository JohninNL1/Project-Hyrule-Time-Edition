"""Build the CPU-only preparer from the runtime translator and serializer, without a Vulkan device."""
import argparse,concurrent.futures,ctypes.util,hashlib,os,pathlib,subprocess,sys
root=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'nx2'));import translator_files
from offline_build_inputs import compilation_key
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--jobs',type=int,default=min(4,os.cpu_count() or 1));parser.add_argument('--out',type=pathlib.Path,default=root/'work/startup-bank/tool',help='Tool directory (default: the preserved preparation tool)');args=parser.parse_args()
out=args.out.resolve();out.mkdir(parents=True,exist_ok=True)
flags=['-std=c++23','-O1','-w','-DNDEBUG','-DVK_NO_PROTOTYPES','-ffunction-sections','-fdata-sections','-pthread','-DHYRULE_SHADER_STAMP=0x'+translator_files.stamp(str(root/'gpu/vk'))+'ull']
deps=pathlib.Path(os.environ.get('PS5_DEPS',str(root/'deps')))
for d in ['host/posix','gpu/vk','gpu/vk/compat','gpu/compat','gpu/vk/eden','gpu/third_party/suyu','gpu/vk/sirit/include','gpu/vk/sirit/src','deps/cpm/spirv-headers/vulkan-sdk-1.4.341.0/include','deps/cpm/spirv-headers/vulkan-sdk-1.4.341.0/include/spirv/unified1','deps/cpm/vulkanheaders/v1.4.345/include','deps/zstd/include']:flags+=['-I'+str(deps/d[5:] if d.startswith('deps/') else root/d)]
for h in ['algorithm','cstdio','cstdlib','cstring','functional','string','vector']:flags+=['-include',h]
header_hash=hashlib.sha256()
for parent in ['gpu/vk/eden','gpu/vk/compat','gpu/compat','gpu/vk/sirit/include']:
 for p in sorted((root/parent).rglob('*.h*')):header_hash.update(p.read_bytes())
sources=list((root/'gpu/vk/eden/shader_recompiler').rglob('*.cpp'))+list((root/'gpu/vk/sirit/src').rglob('*.cpp'))+[root/'gpu/offline_program_bank.cpp',root/'gpu/vk/vk_bank.cpp',root/'gpu/vk/vk_progcache.cpp',root/'gpu/vk/vk_formats.cpp']
def compile(src):
 obj=out/(str(src.relative_to(root)).replace('/','_')+'.o');used_flags=[f for f in flags if src.name=='offline_program_bank.cpp' or not f.startswith('-DHYRULE_SHADER_STAMP')]
 if src.name=='vk_progcache.cpp':used_flags.append('-DHYRULE_OFFLINE_TRANSLATOR')
 key=compilation_key(root,src,used_flags,header_hash.digest())
 k=obj.with_suffix('.key')
 if not obj.exists() or not k.exists() or k.read_text()!=key:
  print('CC',src.relative_to(root),flush=True);subprocess.run(['clang++',*used_flags,'-c',str(src),'-o',str(obj)],check=True);k.write_text(key)
 return str(obj)
with concurrent.futures.ThreadPoolExecutor(max_workers=max(1,args.jobs)) as pool:objs=list(pool.map(compile,sources))
zstd=os.environ.get('HYRULE_HOST_ZSTD')
if not zstd:
 name=ctypes.util.find_library('zstd')
 if name and os.path.isabs(name):zstd=name
 elif name:zstd='-Wl,-l:'+name
 else:raise SystemExit('Install the host zstd library, or set HYRULE_HOST_ZSTD to its full path')
executable=out/'offline_program_bank';temporary=out/'offline_program_bank.next'
subprocess.run(['clang++','-pthread','-Wl,--gc-sections',*objs,zstd,'-o',str(temporary)],check=True)
os.replace(temporary,executable)
print(out/'offline_program_bank')
