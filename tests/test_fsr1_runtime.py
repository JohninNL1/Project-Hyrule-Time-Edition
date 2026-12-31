"""Run the production public FSR1 Vulkan module on lavapipe."""
from pathlib import Path
import importlib.util
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Fsr1RuntimeTest(unittest.TestCase):
    def test_native_fsr1_pixels_lifetime_and_queued_phases(self):
        osdir = ROOT / 'gpu/vk'
        self.assertTrue((osdir / 'vk_fsr1.cpp').is_file(), 'native FSR1 module is missing')
        headers = next((p for p in [ROOT / 'deps/cpm/vulkanheaders/v1.4.345/include',
                        ROOT.parent / 'SavageWindRecomp/.deps/ps5/radv/include',
                        ROOT.parent / 'PS5_Vulkan/.deps/native/radv-crux2/include',
                        Path('/usr/include')] if (p / 'vulkan/vulkan.h').exists()), None)
        self.assertIsNotNone(headers, 'Vulkan headers are required for the FSR1 test')
        with tempfile.TemporaryDirectory() as work:
            exe = Path(work) / 'fsr1-runtime-test'
            base = ['c++', '-std=c++17', '-O1', '-D__PROSPERO__', '-I'+str(headers),
                    '-I'+str(ROOT / 'gpu/vk'), '-I'+str(osdir),
                    '-I'+str(ROOT / 'gpu/vk/shaders/fsr1')]
            built = subprocess.run([*base, str(ROOT / 'tests/fsr1_runtime_test.cpp'),
                                    str(osdir / 'vk_fsr1.cpp'), str(osdir / 'vk_fsr1_loader.cpp'),
                                    '-l:libvulkan.so.1', '-o', str(exe)], capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            env = dict(os.environ, VK_DRIVER_FILES='/usr/share/vulkan/icd.d/lvp_icd.json',
                       VK_ICD_FILENAMES='/usr/share/vulkan/icd.d/lvp_icd.json')
            result = subprocess.run([str(exe), str(work), 'optimized'], env=env, capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            spec = importlib.util.spec_from_file_location('fsr1_reference', ROOT / 'tests/fsr1_reference.py')
            reference = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(reference)
            source = (Path(work) / 'edge-input.rgba').read_bytes()
            output = (Path(work) / 'edge-output.rgba').read_bytes()
            expected = reference.grayscale_easu(source,13,9,31,23,encoded_input=True)
            errors = [abs(output[i*4]-value) for i,value in enumerate(expected)]
            self.assertLess(sum(errors)/len(errors),1.0, 'GPU EASU diverges from independent scalar reference')
            self.assertLessEqual(max(errors),4, 'EASU tap mapping/borders disagree with scalar reference')
            sharpened = (Path(work) / 'edge-sharp.rgba').read_bytes()
            self.assertGreater(sum(abs(sharpened[i]-output[i]) for i in range(len(output)) if i%4!=3),500,
                               'RCAS sharpness 1 must differ from its true bypass at 0')
            changed = 0
            for y in range(23):
                for x in range(31):
                    sx, sy = (x+.5)*13/31-.5, (y+.5)*9/23-.5
                    ox, oy = math.floor(sx), math.floor(sy)
                    px, py = sx-ox, sy-oy
                    def sample(dx,dy):
                        return source[(max(0,min(8,oy+dy))*13+max(0,min(12,ox+dx)))*4]
                    bilinear = ((1-px)*(1-py)*sample(0,0) + px*(1-py)*sample(1,0) +
                                (1-px)*py*sample(0,1) + px*py*sample(1,1))
                    changed += abs(output[(y*31+x)*4]-bilinear)>8
            self.assertGreater(changed,30, 'edge-adaptive filtering unexpectedly collapsed to bilinear')
            optimized_ramp = (Path(work) / 'ramp-output.rgba').read_bytes()
            optimized_sharp = sharpened
            for mode in ['fallback-format','fallback-image','fallback-view','fallback-properties','present-unorm','present-bgra-unorm','present-bgra-srgb']:
                case = Path(work) / mode
                case.mkdir()
                fallback = subprocess.run([str(exe), str(case), mode], env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual(fallback.returncode,0,fallback.stdout+fallback.stderr)
                fallback_edge = (case / 'edge-output.rgba').read_bytes()
                expected = reference.grayscale_easu(source,13,9,31,23,encoded_input=mode.startswith('present-'))
                errors = [abs(fallback_edge[i*4]-value) for i,value in enumerate(expected)]
                self.assertLess(sum(errors)/len(errors),1.0)
                self.assertLessEqual(max(errors),4)
                # Hardware sRGB storage quantizes the encoded source once. Bound
                # its visible difference against the existing software transfer path.
                for name,optimized in [('edge-output.rgba',output),('edge-sharp.rgba',optimized_sharp),
                                       ('ramp-output.rgba',optimized_ramp)]:
                    pixels = (case / name).read_bytes()
                    diffs = [abs(a-b) for i,(a,b) in enumerate(zip(optimized,pixels)) if i%4!=3]
                    self.assertLessEqual(max(diffs),6,(mode,name,max(diffs)))
                    def display_code(value):
                        return round(reference.encode(value/255)*255)
                    display_diffs = [abs(display_code(a)-display_code(b))
                                     for i,(a,b) in enumerate(zip(optimized,pixels)) if i%4!=3]
                    self.assertLessEqual(max(display_diffs),4,(mode,name,max(display_diffs)))
                    self.assertLess(sum(diffs)/len(diffs),.5,(mode,name,sum(diffs)/len(diffs)))

    @unittest.skipUnless(shutil.which('spirv-opt') and shutil.which('spirv-dis'),
                         'SPIRV-Tools required only to inspect specialized shader arithmetic')
    def test_hardware_input_specialization_eliminates_per_tap_powers(self):
        header = (ROOT / 'gpu/vk/shaders/fsr1/shaders.h').read_text()
        body = header.split('uint32_t easu[] = {',1)[1].split('};',1)[0]
        words = [int(value,16) for value in re.findall(r'0x[0-9a-f]+',body)]
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / 'easu.spv'
            source.write_bytes(struct.pack('<%dI' % len(words),*words))
            for encoded in [False,True]:
                target = Path(work) / ('encoded.spv' if encoded else 'linear.spv')
                run = subprocess.run(['spirv-opt','--set-spec-const-default-value',
                                      '0:'+str(encoded).lower(),'--freeze-spec-const','-O',
                                      str(source),'-o',str(target)],capture_output=True,text=True)
                self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                assembly = subprocess.run(['spirv-dis',str(target)],capture_output=True,text=True,check=True).stdout
                powers = len(re.findall(r'\bPow\b',assembly))
                if encoded:
                    self.assertEqual(powers,0,'hardware conversion must remove every per-tap power')
                else:
                    self.assertGreater(powers,0,'fallback must retain its software transfer')


if __name__ == '__main__':
    unittest.main()
