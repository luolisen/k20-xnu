"""Replay witnessed geometry, isolation checks and corrupt USB inputs offline."""
import re,struct,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import front_survey as f,front_wake as wake,tavil_wake as tv

class FrontSurvey(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t=f.link.continuous(f.link.reads(f.OBS/'log',f.PRIVATE/'runs'/f.RUN))[0]
        cls.rows,cls.times=f.parse(cls.t)
    def test_reference(self):
        raw=f.packet()
        self.assertEqual(raw[:68],f.lift.packet()[:68])
        self.assertNotEqual(raw,f.lift.packet())
        with tempfile.TemporaryDirectory() as temp:
            tool=Path(temp)/'geometry'
            subprocess.run(['clang','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',P1/'tests/lift.c','-o',tool],check=True)
            for i in (f.FIT.start,f.CHECK.stop-1):
                subprocess.run([tool],input=raw+b''.join(struct.pack('<3h',*v) for v in self.rows[i]),check=True,stdout=subprocess.PIPE)
    def test_rejected_observations(self):
        m=f.SAMPLE.search(self.t)
        for start,end in ((f.WIA,'WIA failed'),('group=39 i=3','group=39 i=2'),('group=36 start=','group=37 start='),
                         ('n=8 down=1','n=8 down=0'),('clean=1 valid=1','clean=0 valid=1'),
                         ('raised-sequence=0','raised-sequence=1'),('stage=3 ready=1','stage=3 ready=0'),
                         (m[0],m[0]+'\n'+m[0]),(m[0],m[0].split('xyz=')[0]+'xyz=0,0,0')):
            self.assertIn(start,self.t)
            with self.assertRaises(RuntimeError):f.parse(self.t.replace(start,end,1))
        r=dict(self.rows);r[48]=self.rows[1]
        with self.assertRaises(RuntimeError):f.analyse(r)
    def test_profiles(self):
        args=['cam_hall=10' if x=='cam_hall=3' else x for x in tv.RETRACTED]
        self.assertTrue(tv.sequenced_profile(args) and tv.camera_profile(args))
        self.assertFalse(tv.retracted_profile(args))
        self.assertFalse(tv.sequenced_profile(tv.RETRACTED))
        for extra in ('cam_front_motor=1','cam_front_session=1','cam_hall=3'):
            with self.assertRaises(RuntimeError):tv.camera_profile(args+[extra])
        self.assertEqual(wake.inputs()['absolute_limit_ms'],48)
