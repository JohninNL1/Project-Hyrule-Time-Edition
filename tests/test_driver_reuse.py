"""Driver proofs may follow identical program bytes into fresh provenance only; a part the system ended for want of memory is compiled again later."""
import contextlib
import importlib.util
import io
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('offline_driver_builder',ROOT/'nx2/build_offline_driver.py');builder=importlib.util.module_from_spec(spec);spec.loader.exec_module(builder)
class DriverReuseTests(unittest.TestCase):
 def test_composed_binding_proof_requires_complete_package_reuse(self):
  profile=builder.driver_profile.from_profile({})
  compiler={'library_sha256':'library','recipe_sha256':builder.driver_recipe.stamp(ROOT),'frontend_sha256':'a'*64,'pipeline_profile':profile,'strict_binding_composition':'b'*64}
  compiler['pipeline_profile_sha256']=builder.driver_profile.fingerprint(profile)
  with self.assertRaisesRegex(ValueError,'complete prepared package'):
   builder.require_compose_identity(compiler,{'library_sha256':'library'},profile,'a'*64)
 def test_different_frontend_is_refused(self):
  profile={'RADV_DEBUG':'nongg','RX_VK_NO_A2C':'0'}
  compiler={'library_sha256':'library','recipe_sha256':builder.driver_recipe.stamp(ROOT),'frontend_sha256':'b'*64,'pipeline_profile':profile}
  with self.assertRaisesRegex(ValueError,'frontend'):builder.require_compose_identity(compiler,{'library_sha256':'library'},profile,'a'*64)
 def test_different_effective_pipeline_profile_is_refused(self):
  compiler={'library_sha256':'library','recipe_sha256':builder.driver_recipe.stamp(ROOT),'frontend_sha256':'a'*64,'pipeline_profile':{'RX_VK_NO_A2C':'0'}}
  with self.assertRaisesRegex(ValueError,'pipeline profile'):builder.require_compose_identity(compiler,{'library_sha256':'library'},{'RX_VK_NO_A2C':'1'},'a'*64)
 def test_exact_program_inputs_allow_provenance_manifest_refresh(self):
  with tempfile.TemporaryDirectory() as temp:
   p=Path(temp)
   for name in builder.PROOF_INPUT_FILES:(p/name).write_bytes(name.encode())
   expected={name:builder.driver.sha256(p/name) for name in builder.PROOF_INPUT_FILES}
   (p/'programs.manifest').write_text('fresh producer proof')
   self.assertEqual(builder.require_same_program_inputs(p,expected),expected)
 def test_changed_known_mapping_refuses_reuse(self):
  with tempfile.TemporaryDirectory() as temp:
   p=Path(temp)
   for name in builder.PROOF_INPUT_FILES:(p/name).write_bytes(name.encode())
   expected={name:builder.driver.sha256(p/name) for name in builder.PROOF_INPUT_FILES}
   (p/'known_states.bin').write_bytes(b'changed semantic association')
   with self.assertRaisesRegex(ValueError,'program inputs'):builder.require_same_program_inputs(p,expected)
 def parts(self,ended,workers=4):
  """run_parts over 12 parts; ended(part, how often it ran) names the signal or code a part ends with, 0 for a good one"""
  ran=[];lock=threading.Lock();now=[0];most=[]
  def compile_part(part):
   with lock:ran.append(part);now[0]+=1;most.append((ran.count(part),now[0]))
   try:
    code=ended(part,ran.count(part))
    subprocess.run([sys.executable,'-c','import os,signal,sys,time;time.sleep(.02);c=int(sys.argv[1]);c<0 and os.kill(os.getpid(),-c);sys.exit(c)',str(code)],check=True)
    return part*10
   finally:
    with lock:now[0]-=1
  with contextlib.redirect_stdout(io.StringIO()):result=builder.run_parts(compile_part,12,workers)
  return result,ran,most
 def test_a_part_ended_for_memory_runs_again_after_the_others(self):
  result,ran,most=self.parts(lambda part,time:-9 if part in (3,7) and time==1 or part==7 and time==2 else 0)
  self.assertEqual(result,[part*10 for part in range(12)])   # (in order, whatever the order they were done in)
  self.assertEqual(sorted(ran),sorted([*range(12),3,7,7]))   # (no finished part again)
  self.assertEqual(set(ran[12:]),{3,7})
  self.assertLessEqual(max(n for time,n in most if time==2),2);self.assertEqual(max(n for time,n in most if time==3),1)
 def test_a_part_that_never_fits_says_so(self):
  with self.assertRaisesRegex(ValueError,'memory.*5'):self.parts(lambda part,time:-9 if part==5 else 0)
 def test_another_failure_is_no_reason_to_try_again(self):
  for code in (1,-11):
   with self.assertRaises(subprocess.CalledProcessError):self.parts(lambda part,time:code if part==2 else 0)
 def test_the_step_uses_it_and_leaves_no_work_behind(self):
  source=(ROOT/'nx2/build_offline_driver.py').read_text()
  self.assertIn('results=run_parts(run,chunks,workers)',source)
  self.assertIn("glob('driver-generation-*'):shutil.rmtree(old,ignore_errors=True)",source)
  self.assertLess(source.index('cache.publish(prepared,stats,compiler)'),source.index('shutil.rmtree(work,ignore_errors=True)'))
if __name__=='__main__':unittest.main()
