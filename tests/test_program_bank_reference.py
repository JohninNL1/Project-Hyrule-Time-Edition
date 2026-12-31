import json,pathlib,struct,sys,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'nx2'))
import prepare_program_bank as bank
class ReferenceAdmission(unittest.TestCase):
 def test_fresh_reference_keys_and_mapping_hash_reject_wrong_shader_and_tampering(self):
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td);requests=root/'requests.bin';raw=[bytes([i])*528 for i in [1,2]]
   requests.write_bytes(b'OBSTATE1'+struct.pack('<Q',2)+b''.join(raw))
   plans=root/'plans.bin';plans.write_bytes(b'OBPLAN01'+struct.pack('<Q',2)+b''.join(struct.pack('<Q',24)+struct.pack('<3Q',key,0,0) for key in [11,22]))
   rows=root/'rows.bin';rows.write_bytes(b'OBPROWS1'+struct.pack('<Q',2)+struct.pack('<4Q',0,0,1,1))
   identity={'actual-model':'fixture'}
   proof={'identity':identity,'plans_sha256':bank.digest(plans),'rows_sha256':bank.digest(rows)}
   (root/'complete.json').write_text(json.dumps(proof));expected=bank.admit_reference(plans,rows,requests,identity)
   part=root/'part';(part/'cache').mkdir(parents=True)
   known=part/'known_states.bin';original=b'OBKNOWN1'+struct.pack('<Q',2)+b''.join(struct.pack('<2Q',key,3)+request for key,request in zip([11,22],raw));known.write_bytes(original)
   self.assertEqual(bank.known_coverage(requests,[part],root/'merged',expected),2)
   changed=bytearray(original);struct.pack_into('<Q',changed,16,22);known.write_bytes(changed)
   with self.assertRaises(ValueError):bank.known_coverage(requests,[part],root/'bad',expected)
   known.write_bytes(original)
   for name in ['hyrule_programs.zst.bin','hyrule_programs.zst.idx']:(part/'cache'/name).write_bytes(b'valid bank fixture')
   semantic={'current':3};marker={'semantic_identity':semantic,'bank_sha256':bank.digest(part/'cache/hyrule_programs.zst.bin'),'index_sha256':bank.digest(part/'cache/hyrule_programs.zst.idx'),'known_sha256':bank.digest(known)}
   (part/'verified.json').write_text(json.dumps(marker));bank.admit_known_part(part,semantic)
   changed=bytearray(original);struct.pack_into('<Q',changed,24,7);known.write_bytes(changed)
   with self.assertRaises(ValueError):bank.admit_known_part(part,semantic)
   known.write_bytes(original);marker.pop('known_sha256');(part/'verified.json').write_text(json.dumps(marker))
   with self.assertRaises(ValueError):bank.admit_known_part(part,semantic)
   changed=bytearray(rows.read_bytes());struct.pack_into('<Q',changed,24,1);rows.write_bytes(changed)
   with self.assertRaises(ValueError):bank.admit_reference(plans,rows,requests,identity)
if __name__=='__main__':unittest.main()
