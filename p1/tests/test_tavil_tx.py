import json,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import slim_device as dev,tavil_tx as tx
from pack_ram import S
SUPPLY=('P1supply: vote valid=1 mv=0 enable=0 mode=0 writes=0\n'
    'P1supply: rail=0 valid=1 type=3 sub=10 status=150 set=1800 actual=1800 mode=6 writes=0\n'
    'P1supply: rail=1 valid=1 type=41 sub=5 status=134 set=3616 actual=3616 mode=6 writes=0\n')

def build(case):
    with tempfile.TemporaryDirectory() as tmp:
        d=Path(tmp);(d/'sys').mkdir()
        for name in ('hakios.qmi.h','hakios.qrtr.h'):(d/'sys'/name).symlink_to(S/'kernel/bsd/sys'/name)
        subprocess.run(['clang','-std=gnu11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
            '-fno-sanitize-recover=all','-pthread','-I',d,'-I',P1/'src',P1/'tests'/(case+'.c'),
            S/'kernel/bsd/dev/hakios.qmi.c','-o',d/'check'],check=True)
        return subprocess.check_output([d/'check'],text=True)

class TavilTX(unittest.TestCase):
    def test_source(self):
        v=tx.verify();self.assertEqual(v,json.loads(tx.REPORT.read_text()))
        self.assertEqual(v['ifd'],[[503,284,285,87],[504,288,289,88]])
        self.assertEqual(v['definition'],[36,32,131]);self.assertEqual(v['shared_mask'],384)
        self.assertEqual(v['route']['shared_channels'],[135,136])
        for name in ('p1-pcm.inc','p1-amic.inc','p1-tavil-tx.h','p1-wcd.inc'):
            self.assertEqual((S/'kernel/bsd/dev'/name).read_bytes(),(P1/'src'/name).read_bytes())
    def test_pcm(self):
        log=build('pcm');self.assertIn('58 PCM and APR cases passed',log)
        self.assertIn('sent=150 events=150 consumed=150 frames=144000',log)
    def test_tx(self):
        t=SUPPLY+build('handset')
        self.assertIn('56 manager faults, 21 DSP faults passed',t)
        a=dev.parse(t,9)['handset']
        self.assertTrue(a['dual_channel_activity'] and a['pcm_transport_verified'])
        self.assertFalse(a['physical_source_verified'] or a['media_service_verified'] or a['raw_pcm_saved'])
        for before,after in [('sent=150 events=150','sent=150 events=149'),('vary=50/50','vary=51/50'),
            ('us=2000000','us=999999'),('layout=1','layout=0'),('ack=8','ack=7'),('status=32','status=0'),
            ('op=0 tid=','op=3 tid='),('frames=48000','frames=48001'),('reserved=0','reserved=1'),
            ('energy=77310500616000/','energy=0/'),('P1pcm: end','omitted'),('P1amic: bus','omitted')]:
            self.assertIn(before,t)
            with self.assertRaises(RuntimeError):dev.parse(t.replace(before,after),9)
        self.assertFalse(dev.parse(t.replace('vary=150/150','vary=150/145'),9)['handset']['dual_channel_activity'])
        with self.assertRaises(RuntimeError):dev.parse(t.replace('mode=9','mode=8'),8)
