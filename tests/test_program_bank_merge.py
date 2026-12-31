import importlib.util,pathlib,struct,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Merge(unittest.TestCase):
 def test_deduplicates_identical_records_and_rejects_conflict_or_incomplete_index(self):
  spec=importlib.util.spec_from_file_location('merger',ROOT/'nx2/merge_program_banks.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td)
   def bank(name,key,payload):
    p=root/name;p.mkdir();entry=struct.pack('<QQI',key,len(payload),0)
    (p/'hyrule_programs.zst.bin').write_bytes(struct.pack('<IIQ',0x32505348,0,123)+entry+payload)
    (p/'hyrule_programs.zst.idx').write_bytes(struct.pack('<IIQ',0x58495048,1,123)+entry);return p
   payload=struct.pack('<IQ',0,0)+b'valid-payload'
   a=bank('a',1,payload);b=bank('b',1,payload)
   report=module.merge([a,b],root/'out');self.assertEqual(report['records'],1);self.assertEqual(report['duplicates'],1)
   c=bank('c',1,payload+b'x')
   with self.assertRaises(ValueError):module.merge([a,c],root/'conflict')
   (b/'hyrule_programs.zst.idx').write_bytes((b/'hyrule_programs.zst.idx').read_bytes()[:-1])
   with self.assertRaises(ValueError):module.merge([a,b],root/'bad')
if __name__=='__main__':unittest.main()
