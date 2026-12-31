import importlib.util,pathlib,struct,sys,tempfile,unittest,hashlib
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'nx2'))
import merge_program_banks as banks
import program_bank_metadata as metadata
class Metadata(unittest.TestCase):
 def test_no_spirv_and_exact_record_hash_binding(self):
  # Real format-2 record shape; the opaque Info block is left to the shared native codec test.
  head=struct.pack('<IQQ3I6IQ',1,0,0,1,1,1,0,3,1,1,0,1,1)
  code=struct.pack('<Q3I',3,0x07230203,0x10600,123)
  stage=struct.pack('<iI',5,32);tail=struct.pack('<Q',3)+b'abc'+struct.pack('<Q',3)+b'xyz'
  payload=head+stage+code+tail
  self.assertEqual(metadata.light(payload),head+stage+tail)
  with tempfile.TemporaryDirectory() as td:
   p=pathlib.Path(td);entry=struct.pack('<QQI',77,len(payload),1)
   (p/'hyrule_programs.zst.bin').write_bytes(struct.pack('<IIQ',0x32505348,0,123)+entry+payload)
   (p/'hyrule_programs.zst.idx').write_bytes(struct.pack('<IIQ',0x58495048,1,123)+entry)
   report=metadata.build(p);self.assertEqual(report['records'],1)
   idx=(p/'hyrule_programs.meta.idx').read_bytes();key,at,stored,plain=struct.unpack_from('<4Q',idx,24)
   self.assertEqual((key,at),(77,16))
   compressed=(p/'hyrule_programs.meta.bin').read_bytes()[at:at+stored]
   block=banks.payload(struct.pack('<Q',plain)+compressed,16)
   self.assertEqual(struct.unpack_from('<Q',block)[0],1)
   self.assertEqual(struct.unpack_from('<QQI',block,8),(36,len(payload),1))
   self.assertEqual(block[28:60],hashlib.sha256(payload).digest())
   self.assertEqual(block[68:],head+stage+tail)
if __name__=='__main__':unittest.main()
