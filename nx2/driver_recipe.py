"""Identity of actual renderer pipeline creation recipes, independent of startup UI.

Tokenized function bodies include literal values and preprocessor branches while
ignoring comments, whitespace and line endings. Missing/ambiguous definitions
fail the build rather than leaving a stale cache identity.
"""
import hashlib
from pathlib import Path
import re

FUNCTIONS={
 'vk_draw.cpp':('pin_subgroup','no_a2c','ensure_layout','supported_vertex_format','compute_pipeline_info','fallback_compute_pipelines','build_graphics','gpl_link','gpl_part','target_write_mask','pipeline_topology','depth_aspect','vertex_info'),
 'vk_texture.cpp':('linear_twin','widened','storage_view_format','image_format_of','view_format_of','attachment_format'),
}
FILES=('draw_key.h','vk_formats.cpp','fallback_size_policy.h')
_TOKEN=re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[A-Za-z_]\w*|[0-9][A-Za-z0-9_\'.]*|[^\s]',re.M)

def tokens(source):
 return [m[0] for m in _TOKEN.finditer(source.replace('\r\n','\n')) if not m[0].startswith(('//','/*'))]

def definition(items,name):
 found=[]
 for start,token in enumerate(items):
  if token!=name or start+1>=len(items) or items[start+1]!='(':continue
  depth=1;at=start+2
  while at<len(items) and depth:
   depth+=(items[at]=='(')-(items[at]==')');at+=1
  if at>=len(items) or items[at]!='{':continue
  depth=1;at+=1
  while at<len(items) and depth:
   depth+=(items[at]=='{')-(items[at]=='}');at+=1
  if depth:raise ValueError('pipeline recipe function is truncated: '+name)
  found.append(items[start:at])
 if len(found)!=1:raise ValueError('pipeline recipe function missing or ambiguous: '+name)
 return found[0]

def stamp(root):
 vk=Path(root)/'gpu/vk';digest=hashlib.sha256();digest.update(b'hyrule-driver-recipe-v1\0')
 for name,functions in FUNCTIONS.items():
  items=tokens((vk/name).read_text())
  for function in functions:
   digest.update((name+'\0'+function+'\0'+' '.join(definition(items,function))+'\0').encode())
  if name=='vk_draw.cpp':
   # These aggregate defaults and the push ABI also enter real CI construction.
   for marker,terminator in (('kPushSize',';'),('Targets',';')):
    if marker=='Targets':
     starts=[i for i,t in enumerate(items) if t=='struct' and i+2<len(items) and items[i+1]=='Targets' and items[i+2]=='{']
     if len(starts)!=1:raise ValueError('pipeline target defaults missing or ambiguous')
     at=starts[0]+3;depth=1
     while at<len(items) and depth:depth+=(items[at]=='{')-(items[at]=='}');at+=1
     selected=items[starts[0]:at]
    else:
     starts=[i for i,t in enumerate(items) if t==marker and i+1<len(items) and items[i+1]=='=']
     if len(starts)!=1:raise ValueError('pipeline push ABI missing or ambiguous')
     at=items.index(';',starts[0]);selected=items[starts[0]:at]
    digest.update((' '.join(selected)+'\0').encode())
 for name in FILES:digest.update((name+'\0'+' '.join(tokens((vk/name).read_text()))+'\0').encode())
 return digest.hexdigest()

if __name__=='__main__':print(stamp(Path(__file__).resolve().parents[1]))
