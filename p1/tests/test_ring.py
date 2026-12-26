from pathlib import Path
import tempfile,unittest,subprocess
class Ring(unittest.TestCase):
    def test_ring(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'ring'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                 '-fno-sanitize-recover=all',Path(__file__).with_name('ring.c'),'-o',out],check=True)
            subprocess.run([out],check=True)
    def test_channels(self):
        import os
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'channels'
            dev=Path(os.environ.get('K20_WORK','/Volumes/ExStorage/k20-xnu-p1'))/'src/raphael/kernel/bsd/dev'
            subprocess.run(['clang','-std=c11','-O1','-Wall','-Wextra','-Werror','-Wno-unused-function',
                 '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',dev,
                 Path(__file__).with_name('channels.c'),'-o',out],check=True)
            subprocess.run([out],check=True)
    def test_pairs_evidence(self):
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        import ipa_inputs
        records=[f'p1ee: setup index={i} id={n} event={i} ch=1 ev=1 ok=1' for i,n in enumerate((4,5,3,6))]
        records.extend(f'p1ee: release index={i} ch=0 ev=0 ok=1 errors=0' for i in reversed(range(4)))
        records+=['p1ee: clean=1 owned=0 masks=1 hw=0 error_irq=0','p1ee: four pairs released=1 starts=0 transfers=0',
                  'p1gsi: complete and SMMU fault-free']
        text='\n'.join(records)+'\n'
        self.assertTrue(ipa_inputs.pair_evidence(text*2)['complete'])
        for i in range(len(records)):
            self.assertFalse(ipa_inputs.pair_evidence(text.replace(records[i],''))['complete'])
        self.assertFalse(ipa_inputs.pair_evidence(text+text.replace('id=5','id=3'))['complete'])
