import sys,subprocess,tempfile,unittest,struct
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import oem_lift as m
class OEM(unittest.TestCase):
    def test_travel(self):
        with tempfile.TemporaryDirectory() as tmp:
            program=Path(tmp)/'travel'
            subprocess.run(['clang','-Wall','-Wextra','-Werror','-O1','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',P1/'tests/travel.c','-o',program],check=True)
            txt=(m.PRIVATE/'runs/20261220T110447Z/kernel.log').read_text(errors='replace')
            points=m.survey.sequence([tuple(map(int,r)) for r in m.survey.INITIAL.findall(txt)])
            top=(m.PRIVATE/'runs/20261220T140713Z/kernel.log').read_text(errors='replace')
            points+=m.survey.sequence([tuple(map(int,r)) for r in m.survey.INITIAL.findall(top)])
            subprocess.run([program],input=m.survey.packet()+b''.join(struct.pack('<3h',*r) for r in points),check=True)
    def test_clock(self):
        import json
        d=json.loads((m.ROOT/'evidence/p1/ios-141.json').read_bytes())
        text=(m.PRIVATE/'runs'/d['run']/'kernel.log').read_bytes().decode('utf8','replace').replace('\r','')
        self.assertEqual(m.waveform(text),d['hall']['oem_waveform'])
        self.assertTrue(m.waveform(text)['passed'])
        for a,b in [('stage=0 n=','stage=1 n='),('fall=21','fall=0'),('period=639566','period=100'),
                    ('waveform=1 low=1','waveform=1 low=0'),('ok=1 motor=0','ok=1 motor=1')]:
            self.assertFalse(m.waveform(text.replace(a,b))['passed'])
