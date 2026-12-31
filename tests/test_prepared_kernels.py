"""The renderer's own prepared kernels (FSR 4 Lite): the console's reader and the PC's seal take the same packs and no others."""
import hashlib
import json
from pathlib import Path
import runpy
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CACHE = runpy.run_path(str(ROOT / 'ps5/prepared_cache.py'))
PIN = json.loads((ROOT / 'ps5/driver/manifest.json').read_text())['pipeline_cache']
UUID = bytes.fromhex(PIN['uuid'])
IDENTITY = CACHE['kernels_identity']()
SOURCE = r'''
#include "prepared_kernels.h"
int main(int argc,char** argv){
 mkwvk::prepared_kernels::Identity id;id.vendor=4098;id.device=0;id.kernels=argv[2];
 for(int n=0;n<16;n++){unsigned v;std::sscanf(argv[3]+2*n,"%2x",&v);id.uuid[n]=(uint8_t)v;}
 std::vector<uint8_t> out;std::string why;
 const bool ok=mkwvk::prepared_kernels::read(argv[1],id,argv[4],out,why);
 std::printf("%s %zu %s\n",ok?"ok":"no",out.size(),why.c_str());
}
'''


def record(size, uuid=UUID):
    return struct.pack('<4I', 32, 1, PIN['vendor_id'], PIN['device_id']) + uuid + b'\x5a' * (size - 32)


def pack(records, identity=IDENTITY, uuid=UUID, magic=b'OBKRN001'):
    at = 104 + 104 * len(records)
    head = struct.pack('<8sII16s64sII', magic, PIN['vendor_id'], PIN['device_id'], uuid, identity.encode(), len(records), 0)
    for name, data in records:
        head += struct.pack('<24sQQ64s', name.encode(), at, len(data), hashlib.sha256(data).hexdigest().encode())
        at += len(data)
    return head + b''.join(data for _, data in records) + hashlib.sha256(head).hexdigest().encode()


def main():
    good = [('fsr4-lite-1080', record(4000)), ('fsr4-lite-1440', record(32)), ('fsr4-lite-2160', record(9000))]
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        (directory / 'test.cpp').write_text(SOURCE)
        subprocess.run(['c++', '-std=c++20', '-Wall', '-Werror', '-I' + str(ROOT / 'gpu/vk'), str(directory / 'test.cpp'), '-o', str(directory / 'test')], check=True)
        path = directory / 'hyrule_kernels.pack'

        def console(name='fsr4-lite-2160'):
            return subprocess.check_output([str(directory / 'test'), str(path), IDENTITY, PIN['uuid'], name], text=True).strip().split(' ', 2)

        def pc():
            try:
                return CACHE['validate_kernels'](path)
            except ValueError:
                return None

        assert console()[0] == 'no' and not CACHE['kernels_current'](directory)   # (a package without the file)
        path.write_bytes(pack(good))
        assert pc() == [name for name, _ in good] and CACHE['kernels_current'](directory)
        assert console() == ['ok', '9000'] and console('fsr4-lite-1440') == ['ok', '32'] and console('other')[0] == 'no'
        whole = path.read_bytes()
        bad = {
            'magic': pack(good, magic=b'OBKRN002'), 'other kernels': pack(good, identity='0' * 64), 'other driver': pack(good, uuid=bytes(16)),
            'empty table': pack([]), 'twice': pack([good[0], good[0]]), 'cut short': whole[:-1], 'longer': whole + b'\0', 'empty': b'',
            'table digest': whole[:-1] + bytes([whole[-1] ^ 1]), 'name': whole[:104] + b'x' + whole[105:],
        }
        for what, data in bad.items():
            path.write_bytes(data)
            assert console()[0] == 'no' and pc() is None, what
        at = len(whole) - 64 - 1   # (the last record's last byte: only that record is refused on the console, the PC refuses the pack)
        path.write_bytes(whole[:at] + bytes([whole[at] ^ 1]) + whole[at + 1:])
        assert console()[0] == 'no' and console('fsr4-lite-1080')[0] == 'ok' and pc() is None
        path.write_bytes(pack([('fsr4-lite-2160', record(64, uuid=bytes(16)))]))
        assert console()[0] == 'no'   # (a record of another driver inside a right table)
    # the guest programs' identity hashes every gpu/offline*.h (nx2/offline_build_inputs.py): a new one makes all prepared packages stale
    assert [p.name for p in sorted((ROOT/'gpu').glob('offline*.h'))]==['offline_binding_replay.h','offline_reference_plan.h',
        'offline_seed_catalog.h','offline_state_requests.h'],'a header of the renderer named offline*.h'
    print('prepared kernels: ok')


if __name__ == '__main__':
    main()
