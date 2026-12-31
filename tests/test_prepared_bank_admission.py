"""Compile the immutable program-bank admission and selected-record verifier."""
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile
import unittest

FIXTURE = runpy.run_path(str(Path(__file__).with_name('prepared_records_fixture.py')))
ROOT = FIXTURE['ROOT']


class Admission(unittest.TestCase):
    def test_offline_admission_before_driver_and_record_metadata_exist(self):
        source = r'''
#include "prepared_program_bank.h"
int main(int argc,char** argv) {
 const std::string dir=argv[1],seed=dir+"/hyrule_shaders.bin";
 mkwvk::prepared_bank::Inventory result;
 std::string why;
 if(!mkwvk::prepared_bank::validate(dir,seed,0x1234,result,why)){
  fprintf(stderr,"%s\n",why.c_str());
  return 7;
 }
 return result.records.size()==1 ? 0 : 1;
}
'''
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            FIXTURE['create'](directory)
            cpp = directory / 'test.cpp'
            cpp.write_text(source)

            def build(name, *flags):
                exe = directory / name
                subprocess.run(['clang++', '-std=c++20', '-I' + str(ROOT / 'gpu/vk'), *flags,
                                str(cpp), '-o', str(exe)], check=True)
                return exe

            def run(exe, expected):
                result = subprocess.run([str(exe), str(directory)], capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)

            runtime = build('runtime-validator')
            offline = build('offline-validator', '-DHYRULE_OFFLINE_TRANSLATOR')
            run(runtime, 0)
            (directory / 'hyrule_programs.records.sha256').unlink()
            run(runtime, 7)
            for name in ('driver.manifest', 'records.manifest', 'hyrule_driver.records.sha256',
                         'hyrule_driver.pack', 'hyrule_driver.pack.idx'):
                (directory / name).unlink()
            run(runtime, 7)
            run(offline, 0)

            for name in ('hyrule_shaders.bin', 'hyrule_programs.zst.bin', 'hyrule_programs.zst.idx',
                         'hyrule_programs.meta.bin', 'hyrule_programs.meta.idx'):
                with self.subTest(corrupt=name):
                    path = directory / name
                    original = path.read_bytes()
                    path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
                    run(offline, 7)
                    path.write_bytes(original)
            run(offline, 0)

    def test_program_admission_and_selected_record_integrity(self):
        source = r'''
#include "prepared_program_bank.h"
#include <cassert>
''' + FIXTURE['IO_COUNTER'] + r'''
int main(int argc,char** argv) {
 const std::string dir=argv[1],mode=argv[2],seed=dir+"/hyrule_shaders.bin";
 mkwvk::prepared_bank::Inventory result;std::string why;
 const uint64_t before=read_bytes();
 const bool ok=mkwvk::prepared_bank::validate(dir,seed,0x1234,result,why);
 const uint64_t consumed=read_bytes()-before;
 if(ok!=(mode!="reject")){
  fprintf(stderr,"Unexpected admission result (%s): %s\n",mode.c_str(),why.c_str());
  return 1;
 }
 if(!ok)return 0;
 if(consumed>128*1024){
  fprintf(stderr,"Program admission read %llu bytes\n",(unsigned long long)consumed);
  return 1;
 }
 assert(result.records.size()==1);
 const auto& record=result.records.front();
 if(mode=="short")std::filesystem::resize_file(result.bank,record.at+record.size-1);
 std::ifstream bank(result.bank,std::ios::binary);
 bank.seekg(record.at-20);
 std::vector<uint8_t> bytes(record.size+20);
 bank.read(reinterpret_cast<char*>(bytes.data()),bytes.size());
 const auto* error=mkwvk::prepared_bank::record_error(record,result.hashes,{bytes.data(),size_t(bank.gcount())});
 if(mode=="payload")assert(error && std::string(error)=="payload SHA-256 differs");
 else if(mode=="header")assert(error && std::string(error)=="record header differs from the index");
 else if(mode=="short")assert(error && std::string(error)=="record read is short");
 else assert(!error);
}
'''
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            FIXTURE['create'](directory)
            cpp = directory / 'test.cpp'
            exe = directory / 'test'
            cpp.write_text(source)
            subprocess.run(['clang++', '-std=c++20', '-I' + str(ROOT / 'gpu/vk'), str(cpp), '-o', str(exe)], check=True)

            def run(mode='accept'):
                subprocess.run([str(exe), str(directory), mode], check=True)

            def reject_mutation(name, mutate):
                path = directory / name
                original = path.read_bytes()
                path.write_bytes(mutate(original))
                run('reject')
                path.write_bytes(original)

            def flip_last(data):
                return data[:-1] + bytes([data[-1] ^ 1])

            run()
            bank = directory / 'hyrule_programs.zst.bin'
            seed = directory / 'hyrule_shaders.bin'
            original_bank, original_seed = bank.read_bytes(), seed.read_bytes()
            seed.write_bytes(flip_last(original_seed))
            run()  # The owner-only seed body is covered by the PC checks.
            seed.write_bytes(original_seed)
            bank.write_bytes(flip_last(original_bank))
            run('payload')
            bank.write_bytes(original_bank[:16] + b'!' + original_bank[17:])
            run('header')
            bank.write_bytes(original_bank)
            run('short')
            run('reject')  # The same truncation before admission fails the source size check.
            bank.write_bytes(original_bank)
            reject_mutation(seed.name, lambda data: data[:-1])
            reject_mutation(seed.name, lambda data: b'!' + data[1:])
            reject_mutation(seed.name, lambda data: data[:8] + struct.pack('<I', 2) + data[12:])
            reject_mutation('hyrule_programs.zst.idx', flip_last)
            reject_mutation('hyrule_programs.meta.bin', flip_last)
            reject_mutation('driver.manifest', lambda data: data.replace(b'recipe_sha256 a', b'recipe_sha256 b'))
            reject_mutation('programs.manifest', lambda data: data.replace(b'0000000000001234', b'0000000000001235'))
            reject_mutation('programs.manifest', lambda data: data.replace(b'failed 0', b'failed 1'))
            reject_mutation('records.manifest', lambda data: data.replace(b'0000000000001234', b'0000000000001235'))
            reject_mutation('records.manifest', lambda data: data + b'\n')
            reject_mutation('hyrule_programs.records.sha256', flip_last)
            reject_mutation('hyrule_programs.records.sha256', lambda data: data[:-1])

            table = directory / 'hyrule_programs.records.sha256'
            original, manifest = table.read_bytes(), directory / 'records.manifest'
            bound_manifest = manifest.read_bytes()
            for corrupt in (
                original[:32] + bytes(32) + original[64:],  # Foreign full source digest.
                original[:16] + struct.pack('<Q', len(original_bank)+1) + original[24:],
                original[:64] + struct.pack('<QQ', 37, len(FIXTURE['PROGRAM_PAYLOAD'])-1) + original[80:],
            ):
                table.write_bytes(corrupt)
                FIXTURE['set_manifest_field'](directory, 'program_hashes_sha256', FIXTURE['sha'](corrupt))
                run('reject')
                manifest.write_bytes(bound_manifest)
            table.unlink()
            run('reject')
            table.write_bytes(original)
            run()


if __name__ == '__main__':
    unittest.main()
