"""The picture of the start and loading screens, assets/logo.png (another: PS5_LOADING_ARTWORK), as the console reads it."""
from pathlib import Path
import runpy
import struct
import zlib

ROOT=Path(__file__).resolve().parents[1]
DEFAULT_SOURCE=ROOT/'assets/logo.png'

def artwork_bytes(source):
    data=Path(source).read_bytes()
    try:
        decode=runpy.run_path(str(ROOT/'nx2/logo_rgba.py'))['decode']
        width,height,rgba=decode(data)
        if not (0<width<=4096 and 0<height<=4096) or len(rgba)!=width*height*4:
            raise ValueError('invalid loading artwork dimensions or pixels')
    except (ValueError,TypeError,IndexError,struct.error,zlib.error) as error:
        raise ValueError(f'Invalid loading artwork {source}: {error}') from error
    return b'LDRGBA01'+struct.pack('<II',width,height)+rgba

def stage_artwork(source,output):
    payload=artwork_bytes(source) # Validate before touching an existing staged title.
    output=Path(output); output.parent.mkdir(parents=True,exist_ok=True)
    temporary=output.with_suffix(output.suffix+'.new')
    try:
        temporary.write_bytes(payload)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
