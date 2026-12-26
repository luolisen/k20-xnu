from pathlib import Path
import hashlib, struct, subprocess, sys, tempfile, unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_tuning as tuning

class CameraTuning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src=tuning.P/'private/vendor'/tuning.CAM
        if not cls.src.is_file():
            raise unittest.SkipTest('needs this device’s factory camera tuning')
        cls.blob,cls.facts=tuning.build()

    def test_verified_input(self):
        self.assertEqual(hashlib.sha256(self.blob).hexdigest(),
            'e3778e1b31ae1500ed2f1e1c6ecbfca53b02f04b9fdc17b87801c972037ebaed')
        self.assertEqual([self.facts[k] for k in ('symbols','modes','ccm_cct_counts','lsc_cct_counts','grid','awb_points')],
                         [6515,450,[2,5,5],[1,3,3],[17,13],10])

    def test_bad_container(self):
        b=self.src.read_bytes()
        for bad in (b[:-1], b[:168]+struct.pack('<Q',0)+b[176:],
                    b[:232]+bytes(8)+b[240:], b[:296]+struct.pack('<Q',len(b))+b[304:]):
            with self.assertRaises(RuntimeError):tuning.decode(bad)

    def test_front_input(self):
        blob,facts=tuning.build(front=True)
        self.assertEqual(hashlib.sha256(blob).hexdigest(),
            '941be695a10541f9283e0dbf8e9167d226feb48f2a7cf399381c4d565cc63e8a')
        self.assertEqual([facts[k] for k in ('symbols','modes','ccm_cct_counts','lsc_cct_counts','grid','awb_points')],
                         [1410,204,[5]*4,[4,4,1,1],[17,13],10])
        b=(tuning.P/'private/vendor'/tuning.FRONT_CAM).read_bytes()
        for bad in (b[:-1],b[:100]+bytes([b[100]^1])+b[101:]):
            with self.assertRaises(RuntimeError):tuning.decode(bad)
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            tuning.stage(d,front=True)
            self.assertEqual((d/tuning.FRONT_TARGET).read_bytes(),blob)
            self.assertFalse((d/tuning.TARGET).exists())

    def test_shipped_renderer(self):
        src=tuning.S/'userland/src'
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp); exe=d/'isp'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',src,
                P1/'tests/camera_tuning.c',src/'camera_isp.c','-o',exe],check=True)
            for sensor,b in enumerate((self.blob,tuning.build(front=True)[0]),1):
                paths=[]
                for i,data in enumerate((b,b[:7],b[:10],b[:57],b[:-1],b[:8]+struct.pack('<I',7)+b[12:],
                        b[:20]+struct.pack('<I',9)+b[24:],b[:-124]+struct.pack('<I',17)+b[-120:])):
                    path=d/str(i);path.write_bytes(data);paths.append(path)
                result=subprocess.check_output([exe,*paths],text=True)
                self.assertIn('sensor='+str(sensor),result)
                if sensor==1:self.assertIn('PASS ISP synthetic RAW10 crop widths: 128 256',result)
