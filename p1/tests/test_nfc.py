import sys,subprocess,tempfile,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import nfc_inputs as n,ram
class NFC(unittest.TestCase):
    def test_pins(self):
        self.assertEqual([p['pin'] for p in n.verify()['pads']],[39,40,47,48,103])
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'pins'
            subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',P1/'src',P1/'tests/nfc_pins.c','-o',exe],check=True)
            self.assertIn('120 changed readings passed',subprocess.check_output([exe],text=True))
    def test_ownership(self):
        for bad in ('/soc/qcom,pcie@40004000','/soc/spi@a84000','/soc/spi@c90000','/soc/i2c@0xc90000'):
            dt=n.board.tree();dt[bad]['status']=b'ok\0'
            with self.assertRaises(RuntimeError):n.layout(dt)
        dt=n.board.tree();v=dt[n.NODE]['qcom,nq-ven']
        dt[n.NODE]['qcom,nq-ven']=v[:4]+(102).to_bytes(4,'big')+v[8:]
        with self.assertRaises(RuntimeError):n.layout(dt)
    def test_profile(self):
        a=ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)
        args=ram.adaptive_args(a).split()+['p1_nfc=1']
        n.profile(args,1)
        for k in ('adsp=1','p1_av=1','cam=5','cam_hall=1','p1_slim=10','var_hfs=md2','p1_rf=1','p1_nfc=1'):
            with self.assertRaises(RuntimeError):n.profile(args+[k],1)
    def test_evidence(self):
        from nfc_device import analyse
        lines=['P1nfc: pin=%d cfg=1 io=0 irq=226 stable=1'%i for i in n.PADS]+[
            'P1nfc: mode=1 stable=1 samples=8 writes=0','System shell "com.apple.springboard" finished startup']
        text='\n'.join(lines)
        self.assertEqual(len(analyse(text,1)['pins']),5)
        for bad in (lines[1:],lines[:-1],lines+lines[:1],lines+['panic(cpu']):
            with self.assertRaises(RuntimeError):analyse('\n'.join(bad),1)
        for key in ('pin=39','stable=1','writes=0','samples=8'):
            with self.assertRaises(RuntimeError):analyse(text.replace(key,key+'2',1),1)
    def test_nci_transport(self):
        n.core()
        with tempfile.TemporaryDirectory() as d:
            exe=Path(d)/'core'
            subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-I',P1/'src','-I',n.S/'kernel/bsd/dev',P1/'tests/nci_core.c','-o',exe],check=True)
            self.assertIn('clock faults passed',subprocess.check_output([exe],text=True))
    def test_core_frames(self):
        from nfc_device import decode_core,nci
        v1=[(64,0,bytes.fromhex('001000')),(64,1,bytes.fromhex('0000000000020102010001ff00000401020304'))]
        v2=[(64,0,b'\0'),(96,0,bytes.fromhex('020020040411223344')),(64,1,bytes.fromhex('0000000000010001ff010100000201000200'))]
        for f in (v1,v2):
            a=decode_core(f)
            self.assertEqual((a['manufacturer_id'],a['interfaces'],a['max_control_payload']),(4,[1,2],255))
            for i,(first,oid,payload) in enumerate(f):
                for k in range(len(payload)):
                    with self.assertRaises(RuntimeError):decode_core(f[:i]+[(first,oid,payload[:k])]+f[i+1:])
            rows=[f'P1nci: rx={i} first={first} oid={oid} size={len(b)} body={b.hex()}' for i,(first,oid,b) in enumerate(f,1)]
            rows.append(f"P1nci: mode=2 valid=1 phase=6 attempts={len(f)*2+2} tx=2 rx={len(f)} io=0 restored=1 idle=1 core=1 version={a['version']} maker=4 interfaces=2 max=255")
            t='\n'.join(rows)
            self.assertTrue(nci(t,2)['core_verified'])
            for k in ('idle=1','restored=1','maker=4','rx=1','first=64'):
                with self.assertRaises(RuntimeError):nci(t.replace(k,k+'2',1),2)
    def test_normal(self):
        n.normal()
        from nfc_device import analyse
        records=['P1nfc: pin=%d cfg=%d io=%d irq=226 stable=1'%q for q in
                 ((39,1,1),(40,1,1),(47,1,0),(48,1,0),(103,512,3))]
        t='\n'.join(records+['P1nci: rx=1 first=64 oid=0 size=1 body=00',
            'P1nci: rx=2 first=96 oid=0 size=10 body=020020040500a4011017',
            'P1nci: rx=3 first=64 oid=1 size=30 body=001a3e0600010604ffff01ff000800000100020003008000820083008400',
            'P1nq: off=1 normal=1 enabled=1 returned=1 ven=3 firm=0 irq=0',
            'P1nci: mode=3 valid=1 phase=6 attempts=8 tx=2 rx=3 io=0 restored=1 idle=1 core=1 version=32 maker=4 interfaces=8 max=255',
            'System shell "com.apple.springboard" finished startup'])
        d=analyse(t,3)
        self.assertTrue(d['normal_power_cycle'] and d['core_verified'] and not d['tag_observed'])
        self.assertEqual(d['capabilities']['interfaces'],[0,1,2,3,128,130,131,132])
        for key in ('normal=1','firm=0','enabled=1','ven=3','off=1','returned=1','interfaces=8'):
            with self.assertRaises(RuntimeError):analyse(t.replace(key,key+'2',1),3)
    def test_poll(self):
        from nfc_device import poll_result
        n.polling()
        t='P1nrf: map=0 requested=1 poll=0 stop=0 ms=500 discovery=0 activation=0 deactivation=0 other=0 tx=3 rx=3 io=0 safe=1'
        self.assertTrue(poll_result(t)['rf_discovery_verified'])
        self.assertFalse(poll_result(t)['tag_observed'])
        for key in ('stop=0','poll=0','map=0','io=0','rx=3'):
            self.assertFalse(poll_result(t.replace(key,key+'3'))['rf_discovery_verified'])
        for bad in (t+'\n'+t,t[:-2],t.replace('safe=1','safe=0'),t.replace('ms=500','ms=501')):
            with self.assertRaises(RuntimeError):poll_result(bad)
    def test_nci_readout(self):
        from nfc_device import readout,poll_result
        poll='P1nrf: map=0 requested=1 poll=0 stop=0 ms=500 discovery=0 activation=0 deactivation=0 other=0 tx=3 rx=3 io=0 safe=1'
        base=dict(core=1,version=32,maker=4,interfaces=8,max=255,idle=1,restored=1)
        info=dict(status=base,**poll_result(poll))
        text='\n'.join(['P1nstate: abi=1 interleaved=0 reset=0 selected=0',poll,'P1nci: mode=4',
            'P1nuser: abi=1 core=1 version=32 maker=4 interfaces=8 max=255 map=0 poll=0 stop=0 ms=500 tx=3 rx=3 discovery=0 activation=0 deactivation=0 other=0 interleaved=0 idle=1 restored=1 safe=1 reset=0 io=0',
            'P1cnfc: base=0 ndef=0 stable=1 session=0'])
        self.assertTrue(readout(text,info)['matching_status'])
        self.assertFalse(readout(text,info)['reader_session_started'])
        for bad in ['version=32','idle=1','stable=1','session=0','reset=0','selected=0','interleaved=0','maker=4']:
            with self.assertRaises(RuntimeError):readout(text.replace(bad,bad+'2'),info)
        for bad in (text+'\n'+text,text.split('P1cnfc:')[0],text.replace('P1nuser: ','P1nuser: extra=1 ')):
            with self.assertRaises(RuntimeError):readout(bad,info)
