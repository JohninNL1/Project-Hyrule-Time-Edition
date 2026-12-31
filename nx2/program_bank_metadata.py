"""SPIR-V-free per-key metadata for selecting compressed compute variants lazily."""
import collections,ctypes,hashlib,json,pathlib,struct
import merge_program_banks as banks

def light(data):
 def u64(at):
  if at+8>len(data):raise ValueError('truncated metadata field')
  return struct.unpack_from('<Q',data,at)[0]
 at=4;n=u64(at);at+=8+6*n
 n=u64(at);at+=8+n
 at+=36
 count=u64(at);at+=8
 if count!=1:raise ValueError('native compute metadata must have one stage')
 output=bytearray(data[:at])
 for _ in range(count):
  output+=data[at:at+8];at+=8
  n=u64(at);at+=8+4*n
  start=at;n=u64(at);at+=8+n
  n=u64(at);at+=8+n
  if at>len(data):raise ValueError('truncated stage metadata')
  output+=data[start:at]
 if at!=len(data):raise ValueError('unexpected compute record tail')
 return bytes(output)

def build(directory):
 directory=pathlib.Path(directory);groups=collections.defaultdict(list);records=0
 bank=directory/'hyrule_programs.zst.bin';index=directory/'hyrule_programs.zst.idx'
 with bank.open('rb') as b,index.open('rb') as idx:
  bh=b.read(16);ih=idx.read(16)
  if len(bh)!=16:raise ValueError('missing bank header')
  _,_,stamp=struct.unpack('<IIQ',bh)
  if ih!=struct.pack('<IIQ',0x58495048,1,stamp):raise ValueError('metadata input identity differs')
  while entry:=idx.read(20):
   if len(entry)!=20 or b.read(20)!=entry:raise ValueError('metadata index differs')
   key,size,kind=struct.unpack('<QQI',entry);at=b.tell();stored=b.read(size)
   if len(stored)!=size:raise ValueError('metadata input truncated')
   if kind&1 and not kind&64:
    data=banks.payload(stored,kind);meta=light(data)
    groups[key].append(struct.pack('<QQI',at,size,kind)+hashlib.sha256(stored).digest()+struct.pack('<Q',len(meta))+meta);records+=1
  if b.read(1):raise ValueError('unindexed metadata input')
 # Initialize and use the exact same host zstd library as the bank merger.
 banks.payload(struct.pack('<Q',1)+b'bad',16) if False else None
 if banks._ZSTD is None:
  from ctypes import util
  banks._ZSTD=ctypes.CDLL(util.find_library('zstd'))
 z=banks._ZSTD;z.ZSTD_compressBound.argtypes=[ctypes.c_size_t];z.ZSTD_compressBound.restype=ctypes.c_size_t
 z.ZSTD_compress.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_size_t,ctypes.c_int];z.ZSTD_compress.restype=ctypes.c_size_t
 z.ZSTD_isError.argtypes=[ctypes.c_size_t];z.ZSTD_isError.restype=ctypes.c_uint
 path=directory/'hyrule_programs.meta.bin';ipath=directory/'hyrule_programs.meta.idx'
 with pathlib.Path(str(path)+'.tmp').open('wb') as out,pathlib.Path(str(ipath)+'.tmp').open('wb') as idx:
  out.write(b'OBMETA02'+struct.pack('<Q',stamp));idx.write(b'OBMIDX02'+struct.pack('<QQ',stamp,len(groups)))
  for key,rows in sorted(groups.items()):
   plain=struct.pack('<Q',len(rows))+b''.join(rows);cap=z.ZSTD_compressBound(len(plain));buf=ctypes.create_string_buffer(cap);n=z.ZSTD_compress(buf,cap,plain,len(plain),9)
   if z.ZSTD_isError(n):raise ValueError('metadata compression failed')
   idx.write(struct.pack('<QQQQ',key,out.tell(),n,len(plain)));out.write(buf.raw[:n])
 pathlib.Path(str(path)+'.tmp').replace(path);pathlib.Path(str(ipath)+'.tmp').replace(ipath)
 return {'keys':len(groups),'records':records,'metadata_sha256':banks.sha(path),'metadata_index_sha256':banks.sha(ipath)}
if __name__=='__main__':
 import sys
 print(json.dumps(build(sys.argv[1]),indent=2))
