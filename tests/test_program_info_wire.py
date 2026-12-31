"""Exercise the shared cache wire codec with actual Shader::Info containers."""
import pathlib, re, subprocess, tempfile, unittest
ROOT = pathlib.Path(__file__).resolve().parents[1]
class WireTest(unittest.TestCase):
 def test_every_info_member_has_an_explicit_wire_field(self):
  source=(ROOT/'gpu/vk/eden/shader_recompiler/shader_info.h').read_text().split('struct Info {',1)[1].split('\n};',1)[0]
  source=re.sub(r'//[^\n]*','',source);members=[]
  for statement in source.split(';'):
   statement=statement.strip()
   if not statement or 'static constexpr' in statement:continue
   statement=re.sub(r'\{[^{}]*\}','',statement);match=re.search(r'(\w+)\s*$',statement)
   if match:members.append(match.group(1))
  wire=(ROOT/'gpu/vk/program_info_wire.h').read_text();visitor=wire.split('std::remove_const_t<T>, Shader::Info>',1)[1].split('\n',2)[1]
  self.assertEqual(set(members),set(re.findall(r'x\.(\w+)',visitor)))
 def test_roundtrip_and_truncation(self):
  source = r'''
#include "program_info_wire.h"
#include <cassert>
int main() {
 Shader::Info src;
 src.is_mesh=true; src.uses_atomic_f32_add=true; src.loads.mask.set(511);
 src.nvn_buffer_used.set(15); src.global_tables[2]={17,99};
 src.legacy_stores_mapping[Shader::IR::Attribute::PositionX]=Shader::IR::Attribute::Generic0X;
 src.constant_buffer_descriptors.push_back({3,2});
 Shader::TextureDescriptor d{}; d.type=Shader::TextureType::ColorCube;
 d.count=7; d.handle_program=0; d.type_fixed=true; src.texture_descriptors.push_back(d);
 src.handle_programs.push_back({1,3,7});
 std::vector<uint8_t> bytes; mkwvk::info_wire::write(bytes,src);
 Shader::Info out; assert(mkwvk::info_wire::read(bytes.data(),bytes.size(),out));
 assert(out.is_mesh && out.uses_atomic_f32_add && out.loads.mask[511]);
 assert(out.nvn_buffer_used[15] && out.global_tables[2].second==99);
 assert(out.texture_descriptors[0].type_fixed && out.texture_descriptors[0].count==7);
 assert(out.handle_programs[0][2]==7 && out.constant_buffer_descriptors[0].index==3);
 std::vector<uint8_t> again; mkwvk::info_wire::write(again,out); assert(again==bytes);
 for(size_t n=0;n<bytes.size();++n) { Shader::Info cut; assert(!mkwvk::info_wire::read(bytes.data(),n,cut)); }
 auto bad=bytes; bad.push_back(0); assert(!mkwvk::info_wire::read(bad.data(),bad.size(),out));
}
'''
  with tempfile.TemporaryDirectory() as td:
   cpp=pathlib.Path(td)/'test.cpp'; cpp.write_text(source); exe=pathlib.Path(td)/'test'
   subprocess.run(['clang++','-std=c++23','-w','-I'+str(ROOT/'gpu/vk'),'-I'+str(ROOT/'gpu/vk/compat'),'-I'+str(ROOT/'gpu/vk/eden'),'-I'+str(ROOT/'gpu/compat'),str(cpp),'-o',str(exe)],check=True)
   subprocess.run([str(exe)],check=True)
if __name__=='__main__': unittest.main()
