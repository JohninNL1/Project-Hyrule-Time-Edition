import importlib.util,pathlib,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[1]
class Inputs(unittest.TestCase):
 def test_included_semantic_header_invalidates_actual_frontend_key(self):
  spec=importlib.util.spec_from_file_location('inputs',ROOT/'nx2/offline_build_inputs.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td);(root/'gpu/vk').mkdir(parents=True)
   (root/'host').mkdir();depth=root/'host/nvn_depth_mode.h';depth.write_text('depth contract one')
   main=root/'gpu/offline_program_bank.cpp';main.write_text('frontend')
   (root/'gpu/vk/vk_shader.cpp').write_text('real translator');(root/'gpu/vk/vk_shader.h').write_text('program layout')
   helper=root/'gpu/offline_binding_replay.h';helper.write_text('semantic implementation one')
   key=lambda:module.compilation_key(root,main,['-O1'],b'headers')
   before=key();helper.write_text('semantic implementation two');self.assertNotEqual(before,key())
   producer=lambda:module.producer_identity(root)
   before=producer();helper.write_text('final semantic implementation');self.assertNotEqual(before,producer())
   before=producer();main.write_text('new actual model');self.assertNotEqual(before,producer())
   before=producer();before_key=key();depth.write_text('depth contract two');self.assertNotEqual(before,producer());self.assertNotEqual(before_key,key())
   before=producer();(root/'gpu/vk/vk_menu.cpp').write_text('presentation only');self.assertEqual(before,producer())
   before=key();(root/'gpu/vk/vk_menu.cpp').write_text('unrelated presentation');self.assertEqual(before,key())
if __name__=='__main__':unittest.main()
