"""Merge validated runtime banks without relabeling identities or discarding conflicting variants."""
import argparse,ctypes,ctypes.util,hashlib,json,pathlib,struct
MASK=(1<<64)-1
_ZSTD=None

def payload(stored,kind):
 if not kind&16:return stored
 global _ZSTD
 if _ZSTD is None:
  _ZSTD=ctypes.CDLL(ctypes.util.find_library('zstd'));_ZSTD.ZSTD_decompress.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_size_t];_ZSTD.ZSTD_decompress.restype=ctypes.c_size_t;_ZSTD.ZSTD_isError.argtypes=[ctypes.c_size_t];_ZSTD.ZSTD_isError.restype=ctypes.c_uint
 if len(stored)<8:raise ValueError('truncated compressed record')
 size=struct.unpack_from('<Q',stored)[0]
 if not size or size>256<<20:raise ValueError('invalid decompressed size')
 out=ctypes.create_string_buffer(size);data=stored[8:];n=_ZSTD.ZSTD_decompress(out,size,data,len(data))
 if _ZSTD.ZSTD_isError(n) or n!=size:raise ValueError('compressed record does not decompress')
 return out.raw

def variant(data):
 if len(data)<12:raise ValueError('short variant head')
 flags,count=struct.unpack_from('<IQ',data)
 if count>(len(data)-12)//6:raise ValueError('short answers list')
 h=0
 for i in range(count):
  stage,desc,kind,image=struct.unpack_from('<HHBB',data,12+6*i)
  if image>1:raise ValueError('invalid answer boolean')
  h=((h^((stage<<32)|(desc<<16)|(kind<<1)|image))*1099511628211)&MASK
 return h^(0x6770736561726368 if flags&32 else 0)

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  while block:=f.read(4<<20):h.update(block)
 return h.hexdigest()

def merge(inputs,out):
 out=pathlib.Path(out);out.mkdir(parents=True,exist_ok=True)
 banktmp=out/'hyrule_programs.zst.bin.tmp';idxtmp=out/'hyrule_programs.zst.idx.tmp'
 stamp=None;seen={};duplicates=0;rows=0;sources=[]
 try:
  with banktmp.open('wb') as bankout,idxtmp.open('wb') as idxout:
   for source in map(pathlib.Path,inputs):
    bank=source/'hyrule_programs.zst.bin';index=source/'hyrule_programs.zst.idx';sources.append({'path':str(source),'bank_sha256':sha(bank),'index_sha256':sha(index)})
    with bank.open('rb') as b,index.open('rb') as idx:
     bh=b.read(16);ih=idx.read(16)
     if len(bh)!=16 or len(ih)!=16:raise ValueError('missing bank or index header')
     magic,version,current=struct.unpack('<IIQ',bh)
     if magic!=0x32505348 or version or ih!=struct.pack('<IIQ',0x58495048,1,current):raise ValueError('bank/index identity differs')
     if stamp is None:stamp=current;bankout.write(bh);idxout.write(ih)
     if current!=stamp:raise ValueError('input compilation identities differ')
     while entry:=idx.read(20):
      if len(entry)!=20 or b.read(20)!=entry:raise ValueError('index names a different or incomplete record')
      key,size,kind=struct.unpack('<QQI',entry)
      if not size or size>256<<20 or kind&~127:raise ValueError('record bounds invalid')
      stored=b.read(size)
      if len(stored)!=size:raise ValueError('record truncated')
      data=payload(stored,kind)
      if struct.unpack_from('<I',data)[0]!=(kind&~16):raise ValueError('record flags differ from index')
      identity=(key,variant(data));content=hashlib.sha256(data).digest()
      if identity in seen:
       if seen[identity]!=content:raise ValueError('conflicting program variant %016x/%016x'%identity)
       duplicates+=1;continue
      seen[identity]=content;bankout.write(entry);bankout.write(stored);idxout.write(entry);rows+=1
     if b.read(1):raise ValueError('index does not cover the whole bank')
  if not rows:raise ValueError('empty bank')
  banktmp.replace(out/'hyrule_programs.zst.bin');idxtmp.replace(out/'hyrule_programs.zst.idx')
  result={'stamp':f'{stamp:016x}','records':rows,'duplicates':duplicates,'sources':sources,'bank_sha256':sha(out/'hyrule_programs.zst.bin'),'index_sha256':sha(out/'hyrule_programs.zst.idx'),'ready_for_package':False}
  (out/'merge-report.json').write_text(json.dumps(result,indent=2)+'\n');return result
 except BaseException:
  banktmp.unlink(missing_ok=True);idxtmp.unlink(missing_ok=True);raise

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=pathlib.Path,required=True);p.add_argument('inputs',type=pathlib.Path,nargs='+');a=p.parse_args();print(json.dumps(merge(a.inputs,a.out),indent=2))
if __name__=='__main__':main()
