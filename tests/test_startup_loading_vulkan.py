"""Raster the production native view through real host Vulkan at 720p, 1080p and 4K."""
from pathlib import Path
import argparse, os, runpy, struct, subprocess, tempfile, zlib
ROOT=Path(__file__).resolve().parents[1]
def write_png(path,w,h,pixels):
    def chunk(t,b):return struct.pack('>I',len(b))+t+b+struct.pack('>I',zlib.crc32(t+b))
    raw=b''.join(b'\0'+pixels[y*w*4:(y+1)*w*4] for y in range(h))
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(raw))+chunk(b'IEND',b''))
def main():
    parser=argparse.ArgumentParser();parser.add_argument('--artwork',type=Path);parser.add_argument('--output',type=Path);parser.add_argument('--executable',type=Path);args=parser.parse_args()
    env=dict(os.environ,VK_ICD_FILENAMES='/usr/share/vulkan/icd.d/lvp_icd.json')
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp);exe=args.executable.resolve() if args.executable else tmp/'loading';asset=tmp/'logo.rgba'
        if args.artwork:
            runpy.run_path(str(ROOT/'ps5/loading_assets.py'))['stage_artwork'](args.artwork,asset)
        else:
            asset.write_bytes(b'LDRGBA01'+struct.pack('<II',8,4)+bytes([255,255,255,255])*32)
        aw,ah=struct.unpack('<II',asset.read_bytes()[8:16])
        imgui=ROOT/'third_party/imgui'
        if not args.executable:
            subprocess.run(['c++','-std=c++17','-O1','-I'+str(ROOT/'gpu/vk'),'-I'+str(imgui),'-I'+str(ROOT/'deps/cpm/vulkanheaders/v1.4.345/include'),str(ROOT/'tests/startup_loading_vulkan_test.cpp'),*[str(imgui/n) for n in ['imgui.cpp','imgui_draw.cpp','imgui_widgets.cpp','imgui_tables.cpp','backends/imgui_impl_vulkan.cpp']],'-Wl,-l:libvulkan.so.1','-o',str(exe)],check=True)
        def render(w,h,seconds=0,error=False):
            target=tmp/'pixels.rgba'
            subprocess.run([str(exe),str(w),str(h),str(seconds),str(asset),str(target),'error' if error else 'normal'],env=env,check=True)
            pixels=target.read_bytes();assert len(pixels)==w*h*4
            if args.output:
                args.output.mkdir(parents=True,exist_ok=True)
                write_png(args.output/f'loading-{w}x{h}-{seconds:.4f}{"-error" if error else ""}.png',w,h,pixels)
            return pixels
        for w,h in [(1280,720),(1920,1080),(3840,2160)]:
            pixels=render(w,h)
            diameter=max(22,min(w*.022,36));gap=max(24,min(h*.035,48));artw=w*.25;arth=artw*ah/aw;top=(h-arth-gap-diameter)*.5
            def pixel(x,y):return pixels[(int(y)*w+int(x))*4:(int(y)*w+int(x))*4+3]
            assert pixel(0,0)==pixel(w-1,h-1)==b'\0\0\0'
            # Entire output outside the centered artwork and small spinner is opaque black.
            assert all(pixels[(y*w+w//4)*4:(y*w+w//4)*4+3]==b'\0\0\0' for y in range(h))
            cx,cy=w*.5,top+arth+gap+diameter*.5
            white=sum(all(c>180 for c in pixel(x,y)) for y in range(int(cy-diameter/2)-1,int(cy+diameter/2)+2) for x in range(int(cx-diameter/2)-1,int(cx+diameter/2)+2))
            assert white>8, f'{w}x{h}: no white spinner arc'
            assert pixel(cx,cy)==b'\0\0\0', 'spinner must be a ring with a black center'
            if not args.artwork:
                assert pixel(w*.5,top+arth*.5)==b'\xff\xff\xff'
                assert pixel((w-artw)*.5-2,top+arth*.5)==b'\0\0\0'
        base=render(1920,1080);quarter=render(1920,1080,.2125);full=render(1920,1080,.85)
        assert base!=quarter, 'spinner does not rotate'
        assert base==full, 'spinner does not repeat after850ms'
        error=render(1920,1080,0,True);assert error!=base,'failure must show repair text instead of endless spinner'
    print('PASS: actual Vulkan loading pixels at720p/1080p/4K,850ms period,white arc,black output,error text')
if __name__=='__main__':main()
