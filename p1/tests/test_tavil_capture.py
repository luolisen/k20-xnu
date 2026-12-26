import json,re,subprocess,sys,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import slim_device as dev,tavil_capture as tc,ram
from pack_ram import S

class TavilCapture(unittest.TestCase):
    def test_generated(self):
        v=tc.verify()
        self.assertEqual(v,json.loads((tc.ROOT/'evidence/p1/tavil-capture-inputs.json').read_bytes()))
        self.assertEqual(v['route']['shared_channels'],[135,136])
        self.assertEqual(v['reference_write_counts'],dict(reset=8,defaults=36,common=28,v11=6,down=1))
        self.assertEqual(v['settle_us'],dict(reset=[[1000,1100]],bias=[[1000,1100]],mclk=[[10,15]]))
        self.assertEqual((S/'kernel/bsd/dev'/tc.HEADER.name).read_bytes(),tc.HEADER.read_bytes())
        self.assertFalse(v['recording_verified'])
        for bad in ((0,10,15),(0,1100,1000),(256,255,5),(0x601,1,2),(1,0,0),(1,255,-1),(65537,2,2)):
            with self.assertRaises(RuntimeError):tc.emit({'reset':[bad]})
        def changed(name):
            return tc.refs.source(name).read_text('latin1').replace('txn->rl--;','').replace('pg_num = c_reg >> 8;','')
        with self.assertRaises(RuntimeError):tc.transport(changed)
    def test_profiles(self):
        a=ram.ios_args(0,7,Path('root-audio.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)
        args=ram.adaptive_args(a).replace('adsp=0','adsp=1').split()
        tc.isolated(args)
        for k in ('cam=5','cam_front_session=1','p1_hobs=1','p1_rmtfs=1','mic=3','sound=4','cam_hall=14',
                  'p1_join=1','var_hfs=1','btr=9','ufs_write=1','modem=1','loader_return_after=35'):
            with self.assertRaises(RuntimeError):tc.isolated(args+[k])
        for k in ('adsp=1','ufs=2','ufs_write=0','modem=0','ipa_preboot=2','p1_rmtfs=1'):
            with self.assertRaises(RuntimeError):tc.isolated([v for v in args if v!=k])
    def test_transactions(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);(d/'sys').mkdir()
            for name in ('hakios.qmi.h','hakios.qrtr.h'):(d/'sys'/name).symlink_to(S/'kernel/bsd/sys'/name)
            subprocess.run(['clang','-std=gnu11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-pthread','-I',d,'-I',P1/'src',P1/'tests/wcd.c',
                S/'kernel/bsd/dev/hakios.qmi.c','-o',d/'check'],check=True)
            log=subprocess.check_output([d/'check'],text=True)
        self.assertIn('468 element faults, 23 discovery exclusions',log)
        v=('P1supply: vote valid=1 mv=0 enable=0 mode=0 writes=0\n'
           'P1supply: rail=0 valid=1 type=3 sub=10 status=150 set=1800 actual=1800 mode=6 writes=0\n'
           'P1supply: rail=1 valid=1 type=41 sub=5 status=134 set=3616 actual=3616 mode=6 writes=0\n')+log
        r=dev.parse(v,8)
        self.assertTrue(r['clock_sequence_verified'])
        self.assertEqual(r['codec_writes'],45)
        self.assertFalse(r['wcd']['physical_clock_measured'])
        for token,new in [('reads=72','reads=73'),('pages=17','pages=16'),('checks=28','checks=24'),
            ('clock=1 release=1','clock=1 release=0'),('waits=3','waits=2'),('down=1','down=0'),
            ('stage=15','stage=12'),('clock_id=17301505','clock_id=0'),('mode=8','mode=7'),
            ('replies=72','replies=73'),('P1wcd: stop','P1wcd: missing')]:
            self.assertIn(token,v)
            with self.assertRaises(RuntimeError):dev.parse(v.replace(token,new),8)
        with self.assertRaises(RuntimeError):dev.parse(v+'\n'+tc.END.search(v)[0],8)
        with self.assertRaises(RuntimeError):dev.parse(re.sub(r'^P1wcd:.*\n','',v,flags=re.M),8)
