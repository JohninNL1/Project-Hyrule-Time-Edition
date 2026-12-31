"""Validate/stage an existing owner-supplied native shader pack; no DLL or download."""
from pathlib import Path
import hashlib
import re
import shutil

ROOT=Path(__file__).resolve().parents[1]


def verify_pack(path):
    header=(ROOT/'gpu/vk/lossless_pack.h').read_text()
    size=int(re.search(r'pack_bytes = (\d+);',header)[1])
    expected=re.search(r'pack_sha256\[\] = "([0-9a-f]{64})"',header)[1]
    source=Path(path)
    if source.stat().st_size!=size:raise ValueError('Lossless pack size does not match the runtime pin')
    with source.open('rb') as f:data=f.read(size+1)
    digest=hashlib.sha256(data).hexdigest()
    if len(data)!=size or digest!=expected:raise ValueError('Lossless pack digest does not match the runtime pin')
    return {'bytes':size,'sha256':digest}


def stage_pack(source,destination):
    metadata=verify_pack(source)
    dest=Path(destination);dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=dest.with_name(dest.name+'.tmp')
    try:
        shutil.copyfile(source,tmp)
        if verify_pack(tmp)!=metadata:raise ValueError('Lossless pack changed during staging')
        tmp.replace(dest)
    finally:
        if tmp.exists():tmp.unlink()
    return metadata
