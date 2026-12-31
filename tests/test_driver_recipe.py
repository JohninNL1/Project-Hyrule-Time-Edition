"""Pipeline recipe changes invalidate driver output independently of startup artwork."""
import importlib.util
from pathlib import Path
import shutil
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
class RecipeTests(unittest.TestCase):
 def module(self):
  path=ROOT/'nx2/driver_recipe.py';self.assertTrue(path.is_file(),'driver recipe identity is missing')
  spec=importlib.util.spec_from_file_location('driver_recipe',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
 def fixture(self,root):
  for name in ('vk_draw.cpp','draw_key.h','vk_formats.cpp','vk_texture.cpp','fallback_size_policy.h'):
   target=root/'gpu/vk'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'gpu/vk'/name,target)
 def test_actual_compute_recipe_change_invalidates(self):
  m=self.module()
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);self.fixture(root);old=m.stamp(root)
   path=root/'gpu/vk/vk_draw.cpp';text=path.read_text();self.assertIn('ci.layout = q.layout;',text);path.write_text(text.replace('ci.layout = q.layout;','ci.layout = VK_NULL_HANDLE;',1))
   self.assertNotEqual(m.stamp(root),old)
 def test_ui_diagnostics_and_crlf_do_not_invalidate(self):
  m=self.module()
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);self.fixture(root);old=m.stamp(root)
   path=root/'gpu/vk/vk_draw.cpp';text=path.read_text();text=text.replace('skip_report_impl(frames)','(void)frames');path.write_bytes(text.replace('\n','\r\n').encode())
   (root/'gpu/vk/vk_imgui.cpp').write_text('different artwork and loading text')
   self.assertEqual(m.stamp(root),old)
if __name__=='__main__':unittest.main()
