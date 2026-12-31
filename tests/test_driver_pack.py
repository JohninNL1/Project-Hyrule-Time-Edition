"""Exact repeated Vulkan cache bytes share pack storage without losing variant coverage."""
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
class PackTests(unittest.TestCase):
 def module(self):
  path=ROOT/'ps5/driver_pack.py';self.assertTrue(path.is_file(),'driver pack merger is missing')
  s=importlib.util.spec_from_file_location('driver_pack',path);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
 def test_exact_cache_aliases_keep_both_program_variants(self):
  m=self.module()
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);uuid=bytes(range(16));header=b'OBDRV001'+struct.pack('<QII',5,0x1002,0)+uuid
   blob=struct.pack('<4I',32,1,0x1002,0)+uuid+b'same opaque cache payload'
   sources=[]
   for n in range(2):
    p=root/str(n);p.mkdir();(p/'hyrule_driver.pack').write_bytes(header+blob);(p/'hyrule_driver.pack.idx').write_bytes(b'OBDIX001'+struct.pack('<QQ5Q',5,1,10+n,7,40,len(blob),5));sources.append(p)
   output=root/'merged.pack';index=root/'merged.idx';result=m.merge(sources,output,index,5)
   self.assertEqual(output.read_bytes(),header+blob)
   rows=[struct.unpack_from('<5Q',index.read_bytes(),i) for i in (24,64)]
   self.assertEqual(rows,[(10,7,40,len(blob),5),(11,7,40,len(blob),5)])
   self.assertEqual(result['records'],2);self.assertEqual(result['unique_caches'],1)
 def test_partial_record_cannot_be_merged(self):
  m=self.module()
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);p=root/'part';p.mkdir();(p/'hyrule_driver.pack').write_bytes(b'OBDRV001'+struct.pack('<QII',5,0x1002,0)+bytes(16));(p/'hyrule_driver.pack.idx').write_bytes(b'OBDIX001'+struct.pack('<QQ5Q',5,1,10,7,40,100,5))
   with self.assertRaisesRegex(ValueError,'truncated|bounds'):
    m.merge([p],root/'out',root/'idx',5)
if __name__=='__main__':unittest.main()
