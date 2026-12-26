import sys,tempfile,subprocess,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import tavil_supply as sup
from wifi_bands import method,S

class Supply(unittest.TestCase):
    def test_vote(self):
        import tavil_wake
        self.assertEqual([r['drive_cfg'] for r in tavil_wake.verify()['states']],[705,512])
        with tempfile.TemporaryDirectory() as t:
            exe=Path(t)/'run'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',P1/'src',P1/'tests/codec_vote.c','-o',exe],check=True)
            self.assertIn('16 ownership gates and 48 transfer faults passed',subprocess.check_output([exe],text=True))
    def test_offsets(self):
        self.assertEqual([g['ppid'] for g in sup.verify()['groups']],['0x11d','0x5a0'])
    def test_injection(self):
        folder=S/'kernel/bsd/dev'
        production=method((folder/'hakios.raphael-bt.c').read_text(),'bool\nhakios_raphael_codec_supply(')
        production+=method((folder/'hakios.adsp.c').read_text(),'static void\np1_codec_supply_observe(')
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);c=d/'s.c';exe=d/'s'
            c.write_text((P1/'tests/tavil_supply.c').read_text().replace('@PRODUCTION@',production))
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all',c,'-o',exe],check=True)
            rows=subprocess.check_output([exe],text=True).splitlines(True)
        self.assertEqual(len(rows),54)
        samples=[''.join(rows[n:n+3]) for n in range(0,54,3)]
        runs=[sup.parse(t,len(t)) for t in samples]
        self.assertEqual([i for i,r in enumerate(runs) if r['read_complete']],[0])
        self.assertEqual([r['actual'] for r in runs[0]['raw']],[1800,3312])
        for bad in [samples[0]+rows[0],samples[0].replace('writes=0','writes=1'),
                    samples[0].replace('rail=1','rail=0'),samples[0].replace('type=41','type=3'),
                    samples[0].replace('mode=6','mode=257'),samples[0].replace('valid=1 type','valid=0 type')]:
            with self.assertRaises(RuntimeError):sup.parse(bad,len(bad))
