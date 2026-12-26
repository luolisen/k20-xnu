from pathlib import Path
import json,sys,unittest,zlib
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_candidate as c
from settings_inputs import store_name_evidence

START='p1name: store bus=2 checked=1\np1name: existing valid=1 computer=0 host=0\n'
NEW='p1name: framework=1 read=1 write=1 ramfs=0 grant=1\n'
NEW+=''.join('p1name: sample=%d computer=0 host=0 assigned=1 model=1\np1name: check=%d fallback=1 empty=1\n'%(i,i) for i in (0,1))
NEW+='p1name: locked=1 valid=1 computer=0 host=0 eligible=1\np1name: unlocked=1\n'
NEW+='p1name: created=1 name=1 local=1 committed=1 applied=1\n'
FRESH='p1name: fresh valid=1 computer=2 host=2 dynamic=0 local=0 assigned=1\n'
class Candidate(unittest.TestCase):
    def test_name(self):
        good=START+NEW+FRESH
        a=store_name_evidence(good+good)
        self.assertTrue(a['initialized'] and a['raphael'] and not a['preserved'])
        seen=START.replace('bus=2','bus=3').replace('computer=0 host=0','computer=2 host=2')+FRESH
        b=store_name_evidence(seen)
        self.assertTrue(b['preserved'] and not b['initialized'] and b['raphael'])
        self.assertFalse(store_name_evidence(seen+NEW)['preserved'])
        custom=store_name_evidence(seen.replace('host=2','host=1'))
        self.assertTrue(custom['preserved'] and not custom['raphael'])
        for old,new in [('committed=1','committed=0'),('unlocked=1','unlocked=0'),('bus=2','bus=0'),
                  ('checked=1','checked=0'),('empty=1','empty=0'),('fresh valid=1','fresh valid=0'),
                  ('host=2','host=0'),('computer=0','computer=1'),('locked=1','locked=0'),('ramfs=0','ramfs=1')]:
            self.assertFalse(store_name_evidence(good.replace(old,new))['initialized'])
        self.assertFalse(store_name_evidence(good+'p1name: exec verification failed\n')['initialized'])
    def test_profile(self):
        root=Path('root-store.apfs')
        args=c.args_for(root)
        c.profile(args,root)
        for old,new in [('p1_md=1','p1_md=0'),('p1_bus=2','p1_bus=3'),('p1_gen=0','p1_gen=5'),('ufs_write=0','ufs_write=1'),
                ('p1_inline=1',''),('modem=0','modem=1'),('ipa_preboot=2','ipa_preboot=6'),('p1_sectors=','p1_sectors=0')]:
            with self.assertRaises(RuntimeError):c.profile(args.replace(old,new),root)
        for extra in ('ufs_native=1','p1_bus=2','p1_cut=1','p1_wan=1','loader_return_after=60'):
            with self.assertRaises(RuntimeError):c.profile(args+' '+extra,root)
    def test_pack(self):
        raw=bytes(c.sh.SKIP+2*c.BLK);key=b'8'*32
        packed=c.compact(raw,key)
        self.assertEqual(c.HEADER.unpack_from(packed),(b'K20INL01',len(raw),zlib.crc32(raw)))
        self.assertEqual(packed[16:-32],raw)
        for r,k in [(raw[:-1],key),(raw[:-4096],key),(raw,key[:-1]),(raw,b'X'*32)]:
            with self.assertRaises(RuntimeError):c.compact(r,k)
    def test_rear_warmup_is_part_of_the_trial(self):
        root=Path('root-store.apfs')
        old=c.args_for(root)
        opts=c.pkg.camera_options({'rear_warmup':4})
        new=c.args_for(root,**opts)
        self.assertEqual(old,new.replace(' cam_warmup=4',''))
        self.assertNotIn('cam_warmup',old)
        self.assertLessEqual(len(new.encode('ascii')),525)
        self.assertEqual(c.pkg.camera_options({}),{})
        self.assertIn('cam_warmup=4',c.pkg.bootargs(root,**opts).split())
        c.profile(new,root,**opts)
        for count in (None,False,True,'4',4.0,0,3,5,8,9):
            with self.assertRaises(RuntimeError):c.pkg.camera_options(dict(rear_warmup=count))
        with self.assertRaises(RuntimeError):c.profile(old,root,**opts)
        with self.assertRaises(RuntimeError):c.profile(new,root)
        for bad in (new+' cam_warmup=4',new+' cam_front_probe=1',new.replace('cam_warmup=4','cam_warmup=8'),
                    new.replace('modem=0','modem=1'),new.replace('p1_bus=2','p1_bus=3')):
            with self.assertRaises(RuntimeError):c.profile(bad,root,**opts)
