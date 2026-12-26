from pathlib import Path
import os,sys,subprocess,tempfile,unittest,shutil
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
from pack_ram import P
from stream_fixture import FRAMES,source,inspect
class AVC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t=tempfile.TemporaryDirectory();cls.addClassCleanup(t.cleanup)
        cls.exe=Path(t.name)/'probe'
        d=P/'out/avc/host'
        subprocess.run(['shasum','-a','256','-c','SHA256SUMS'],cwd=d,check=True,stdout=subprocess.DEVNULL)
        subprocess.run(['clang++','-std=c++17','-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all','-I'+str(P/'src/openh264/codec/api'),P1/'tests/camera_avc.cpp',
            P1/'src/camera-avc.cpp',d/'libencoder.a',d/'libprocessing.a',d/'libcommon.a','-o',cls.exe],check=True)
    def test_avc_roundtrip(self):
        for w,h in [(854,480),(1280,720),(1920,1080)]:
            with self.subTest(w=w,h=h):
                original=source(w,h)
                px=w*h;size=px*3//2
                nv=bytearray(original)
                for i in range(FRAMES):
                    off=i*size+px
                    nv[off:off+px//2:2]=original[off:off+px//4]
                    nv[off+1:off+px//2:2]=original[off+px//4:off+px//2]
                r=subprocess.run([self.exe,str(w),str(h),str(FRAMES)],input=nv,capture_output=True,timeout=15)
                self.assertEqual(r.returncode,0,r.stderr[-1200:])
                actual=subprocess.check_output(['ffmpeg','-v','error','-xerror','-f','h264','-i','-',
                    '-pix_fmt','yuv420p','-f','rawvideo','-'],input=r.stdout,timeout=15)
                inspect(actual,w,h)
    def test_vt_callbacks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);d=P/'out/avc/host'
            flags=['-O2','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=all']
            subprocess.run(['clang',*flags,'-c',P1/'tests/camera_avc_vt.c','-o',out/'vt.o'],check=True)
            subprocess.run(['clang++','-std=c++17',*flags,'-I'+str(P/'src/openh264/codec/api'),
                P1/'src/camera-avc.cpp',out/'vt.o',d/'libencoder.a',d/'libprocessing.a',d/'libcommon.a',
                '-framework','CoreMedia','-framework','CoreFoundation','-framework','CoreVideo',
                '-framework','VideoToolbox','-o',out/'vt'],check=True)
            subprocess.run([out/'vt'],check=True,timeout=15)
