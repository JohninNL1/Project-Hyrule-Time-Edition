"""Merge real per-program driver cache packs, aliasing only byte-identical blobs."""
import hashlib
from pathlib import Path
import struct

def merge(sources,pack,index,stamp):
 header=None;rows=[];seen=set();blobs={};before=0
 try:
  with Path(pack).open('w+b') as out:
   for source in sources:
    source=Path(source);idx=(source/'hyrule_driver.pack.idx').read_bytes()
    if len(idx)<24 or idx[:8]!=b'OBDIX001':raise ValueError('driver worker index invalid')
    kept,count=struct.unpack_from('<QQ',idx,8)
    if kept!=stamp or count>1000000 or len(idx)!=24+40*count:raise ValueError('driver worker index incomplete')
    with (source/'hyrule_driver.pack').open('rb') as data:
     current=data.read(40)
     if len(current)!=40 or current[:8]!=b'OBDRV001' or struct.unpack_from('<Q',current,8)[0]!=stamp:raise ValueError('driver worker pack header invalid')
     if header is None:header=current;out.write(header)
     elif current!=header:raise ValueError('driver worker cache identity differs')
     expected=40
     for offset in range(24,len(idx),40):
      key,variant,at,size,pipelines=struct.unpack_from('<5Q',idx,offset)
      if at!=expected or not 32<=size<=64<<20 or not pipelines:raise ValueError('driver worker record bounds differ')
      if (key,variant) in seen:raise ValueError('duplicate prepared driver program variant')
      seen.add((key,variant));expected+=size;blob=data.read(size)
      if len(blob)!=size:raise ValueError('driver worker cache record truncated')
      if not 32<=struct.unpack_from('<I',blob)[0]<=size or blob[4:16]!=struct.pack('<III',1,*struct.unpack_from('<II',header,16)) or blob[16:32]!=header[24:40]:raise ValueError('driver worker Vulkan cache identity differs')
      before+=size;signature=(size,hashlib.sha256(blob).digest());alias=None
      for place in blobs.get(signature,()):
       out.seek(place)
       if out.read(size)==blob:alias=place;break
      out.seek(0,2)
      if alias is None:
       alias=out.tell();out.write(blob);blobs.setdefault(signature,[]).append(alias)
      rows.append((key,variant,alias,size,pipelines))
     if data.read(1):raise ValueError('driver worker pack has unindexed bytes')
   if header is None or not rows:raise ValueError('driver pack inventory empty')
  with Path(index).open('wb') as out:
   out.write(b'OBDIX001'+struct.pack('<QQ',stamp,len(rows)))
   for row in rows:out.write(struct.pack('<5Q',*row))
 except BaseException:
  Path(pack).unlink(missing_ok=True);Path(index).unlink(missing_ok=True);raise
 return {'records':len(rows),'unique_caches':sum(map(len,blobs.values())),'cache_bytes_before':before,'cache_bytes_after':Path(pack).stat().st_size-40}
