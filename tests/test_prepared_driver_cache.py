"""Compile the immutable driver-pack admission and lazy record reader."""
import hashlib
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile

FIXTURE = runpy.run_path(str(Path(__file__).with_name('prepared_records_fixture.py')))
ROOT = FIXTURE['ROOT']


def main():
    source = r'''
#define _fseeki64 fseeko
#include "prepared_driver_cache.h"
#include <cassert>
''' + FIXTURE['IO_COUNTER'] + r'''
int main(int argc,char** argv){
 const std::string dir=argv[1],mode=argv[2];
 mkwvk::prepared_driver::Identity id;id.stamp=0x1234;id.vendor=0x1002;id.recipe=std::string(64,'a');
 for(int n=0;n<16;n++)id.uuid[n]=n;
 if(mode=="wrong-device")id.uuid[15]=99;
 if(mode=="wrong-recipe")id.recipe[0]='b';
 mkwvk::prepared_driver::Catalog c;std::string why;
 const uint64_t before=read_bytes();
 const bool ok=c.admit(dir,id,why);
 const uint64_t consumed=read_bytes()-before;
 const bool expect=mode!="reject" && mode!="wrong-device" && mode!="wrong-recipe";
 if(ok!=expect){
  fprintf(stderr,"Unexpected admission result (%s): %s\n",mode.c_str(),why.c_str());
  return 1;
 }
 if(!ok)return 0;
 if(consumed>128*1024){
  fprintf(stderr,"Driver admission read %llu bytes\n",(unsigned long long)consumed);
  return 1;
 }
 std::vector<uint8_t> bytes;const char* reason=nullptr;
 assert(c.read(8,9,bytes,&reason) && bytes.size()==53 && !reason);
 if(mode=="aliased"){
  auto expected=bytes;
  assert(c.count()==1000 && c.read(8,10,bytes,&reason) && bytes==expected && !reason);
 }else{
  assert(c.count()==2 && !c.read(8,10,bytes,&reason) && std::string(reason)=="program variant is absent");
 }
 if(mode=="short")std::filesystem::resize_file(dir+"/hyrule_driver.pack",40+53+32);
 if(mode=="payload")assert(!c.read(7,9,bytes,&reason) && std::string(reason)=="driver cache record SHA-256 differs");
 else if(mode=="header")assert(!c.read(7,9,bytes,&reason) && std::string(reason)=="driver cache record header differs");
 else if(mode=="short")assert(!c.read(7,9,bytes,&reason) && std::string(reason)=="driver cache record read failed");
 else assert(c.read(7,9,bytes,&reason) && bytes.size()==32+(2<<20) && !reason);
}
'''
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        FIXTURE['create'](directory)
        cpp = directory / 'test.cpp'
        exe = directory / 'test'
        cpp.write_text(source)
        subprocess.run(['c++', '-std=c++20', '-pthread', '-I' + str(ROOT / 'gpu/vk'), str(cpp), '-o', str(exe)], check=True)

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
        run('wrong-device')
        run('wrong-recipe')
        pack = directory / 'hyrule_driver.pack'
        original_pack = pack.read_bytes()
        pack.write_bytes(flip_last(original_pack))
        run('payload')
        pack.write_bytes(original_pack)
        run('short')
        run('reject')
        pack.write_bytes(original_pack)
        reject_mutation('hyrule_driver.pack.idx', flip_last)
        reject_mutation('programs.manifest', lambda data: data.replace(b'failed 0', b'failed 1'))
        reject_mutation('driver.manifest', lambda data: data.replace(b'compute_completed 1', b'compute_completed 0'))
        reject_mutation('hyrule_driver.records.sha256', flip_last)
        reject_mutation('hyrule_driver.records.sha256', lambda data: data[:-1])

        rows = FIXTURE['DRIVER_ROWS']
        alias = (8, 10, *rows[0][2:])
        aliases = rows + [alias] + [(n, 9, *rows[0][2:]) for n in range(1000, 1997)]
        FIXTURE['write_driver_sources'](directory, rows=aliases)
        run('reject')  # The old table manifest is bound to the old driver index.
        FIXTURE['seal'](directory)
        run('aliased')

        differing_alias = (8, 10, rows[0][2], rows[0][3]+1, rows[0][4])
        FIXTURE['write_driver_sources'](directory, rows=rows + [differing_alias])
        manifest = directory / 'driver.manifest'
        FIXTURE['set_manifest_field'](directory, 'driver_manifest_sha256', FIXTURE['sha'](manifest.read_bytes()))
        run('reject')
        FIXTURE['write_driver_sources'](directory)
        FIXTURE['seal'](directory)
        run()

        table = directory / 'hyrule_driver.records.sha256'
        original, records_manifest = table.read_bytes(), directory / 'records.manifest'
        bound_manifest = records_manifest.read_bytes()
        for corrupt in (
            original[:32] + bytes(32) + original[64:],  # Foreign full source digest.
            original[:64] + original[112:] + original[64:112],  # Disk ranges out of order.
            original[:64] + struct.pack('<Q', 41) + original[72:],  # Overlapping ranges.
            original[:64] + struct.pack('<QQ', 41, rows[0][3]-1) + original[80:],  # Exact index disagreement.
        ):
            table.write_bytes(corrupt)
            FIXTURE['set_manifest_field'](directory, 'driver_hashes_sha256', FIXTURE['sha'](corrupt))
            run('reject')
            records_manifest.write_bytes(bound_manifest)

        # A self-consistent set of checksums can describe an invalid Vulkan header.
        bad_pack = bytearray(original_pack)
        bad_pack[rows[1][2]+16] ^= 1
        FIXTURE['write_driver_sources'](directory, pack=bad_pack)
        FIXTURE['set_manifest_field'](directory, 'driver_manifest_sha256', FIXTURE['sha'](manifest.read_bytes()))
        bad_table = original[:32] + hashlib.sha256(bad_pack).digest() + original[64:128]
        bad_table += hashlib.sha256(bad_pack[rows[1][2]:]).digest()
        table.write_bytes(bad_table)
        FIXTURE['set_manifest_field'](directory, 'driver_hashes_sha256', FIXTURE['sha'](bad_table))
        run('header')
        table.unlink()
        run('reject')
        print('PASS: prepared driver admission is bounded and verifies selected ranges, aliases and Vulkan cache identity')


if __name__ == '__main__':
    main()
