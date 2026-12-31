"""Compilation identity for the real offline frontend, including its semantic replay headers."""
import hashlib,pathlib

def compilation_key(root,source,flags,headers):
 root=pathlib.Path(root);source=pathlib.Path(source)
 h=hashlib.sha256(source.read_bytes()+repr(flags).encode()+headers)
 if source.parent==root/'gpu/vk' or source.name=='offline_program_bank.cpp':
  for path in sorted((root/'gpu/vk').glob('*.h')):h.update(path.read_bytes())
 if source.name=='offline_program_bank.cpp':
  h.update((root/'host/nvn_depth_mode.h').read_bytes())
  h.update((root/'gpu/vk/vk_shader.cpp').read_bytes())
  for path in sorted((root/'gpu').glob('offline*.h')):h.update(path.read_bytes())
 return h.hexdigest()


def producer_identity(root):
 """Conservative source identity for seed extraction, target model and semantic replay."""
 root=pathlib.Path(root);h=hashlib.sha256()
 paths=[root/'gpu/offline_program_bank.cpp',root/'host/nvn_depth_mode.h',*sorted((root/'gpu').glob('offline*.h'))]
 for path in paths:
  name=path.relative_to(root).as_posix().encode();data=path.read_bytes()
  h.update(len(name).to_bytes(8,'little'));h.update(name)
  h.update(len(data).to_bytes(8,'little'));h.update(data)
 return h.hexdigest()
