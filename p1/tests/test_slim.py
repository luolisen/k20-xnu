from pathlib import Path
import sys,tempfile,subprocess,unittest,struct,xml.etree.ElementTree as ET,runpy
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import board_inputs as b
from pack_ram import S

class Slim(unittest.TestCase):
    def test_probe(self):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t);(d/'sys').mkdir()
            for name in ('hakios.qmi.h','hakios.qrtr.h'):(d/'sys'/name).symlink_to(S/'kernel/bsd/sys'/name)
            subprocess.run(['clang','-std=gnu11','-O1','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                '-fno-sanitize-recover=all','-pthread','-I',d,'-I',P1/'src',P1/'tests/slim.c',
                S/'kernel/bsd/dev/hakios.qmi.c','-o',d/'check'],check=True)
            import re,slim_device as dev
            log=subprocess.check_output([d/'check'],text=True)
            log,wake_log=log.split('WAKE TEST')
            wake_rows=re.split(r'^===\d+===\n',wake_log,flags=re.M)[1:]
            self.assertEqual(len(wake_rows),47)
            survey=('P1supply: vote valid=1 mv=0 enable=0 mode=0 writes=0\n'
                'P1supply: rail=0 valid=1 type=3 sub=10 status=150 set=1800 actual=1800 mode=6 writes=0\n'
                'P1supply: rail=1 valid=1 type=41 sub=5 status=134 set=3616 actual=3616 mode=6 writes=0\n')
            wakes=[dev.parse(survey+x,7) for x in wake_rows]
            self.assertTrue(all(x['reset']['rollback_verified'] for x in wakes))
            self.assertTrue(wakes[0]['tavil']['known'])
            self.assertFalse(wakes[44]['exchange_verified'])
            self.assertFalse(wakes[46]['tavil']['addresses_resolved'])
            valid=survey+wake_rows[0]
            for a,b in [('stage=1','stage=2'),('writes=4','writes=0'),('cfg=705','cfg=512'),
                        ('writes=7','writes=0'),('release=1','release=0'),('dirty=0','dirty=2'),
                        ('invoked=1','invoked=0'),('b=134/3616/3616','b=134/3616/3300')]:
                self.assertIn(a,valid)
                with self.assertRaises(RuntimeError):dev.parse(valid.replace(a,b),7)
            log,tavil_log=log.split('TAVIL TEST');cases=re.split(r'^===\d+===\n',log,flags=re.M)[1:]
            self.assertEqual(len(cases),27)
            logs=re.split(r'^===\d+===\n',tavil_log,flags=re.M)[1:]
            self.assertEqual(len(logs),24)
            results=[dev.parse(text,5) for text in logs]
            self.assertEqual(sum(r['tavil']['known'] for r in results),4)
            test=logs[0]
            for bad in (test.replace('codec_writes=0','codec_writes=1'),test.replace('la=10','la=9'),
                        test.replace('part=0','part=1'),test.replace('good=5','good=3'),
                        test.replace('page=0','page=1'),test.replace('codec_access=1','codec_access=0'),
                        test.replace('known=1','known=0'),test.replace('reply=1','reply=0')):
                with self.assertRaises(RuntimeError):dev.parse(bad,5)
            import tavil_bus
            self.assertEqual(tavil_bus.verify()['register_reads'],[0,33,34,35,36])
            reports=[dev.parse(x,4) for x in cases]
            self.assertEqual(sum(r['exchange_verified'] for r in reports),4)
            self.assertTrue(all(not r['exchange_verified'] for r in reports if not r['inactive_ack']))
            good=cases[0];self.assertTrue(dev.parse(good,4)['exchange_verified'])
            pre=next(x for x in good.splitlines(True) if x.startswith('P1cap: pre'))
            done=next(x for x in good.splitlines(True) if x.startswith('P1cap: done'))
            for bad in (good.replace(pre,''),good.replace(done,''),good.replace(done,done+done),
                        good.replace('pending=0','pending=1'),good.replace('en=0','en=4'),
                        good.replace('sent=1 status','sent=0 status'),good.replace('laddr=1','laddr=0'),
                        good.replace('restored=1','restored=0'),good.replace('master=1','master=0'),
                        good.replace('mode=4','mode=3'),good.replace(pre+done,done+pre),
                        good.replace(done,'')+done,good.replace('version=514','version=513')):
                with self.assertRaises(RuntimeError):dev.parse(bad,4)
    def test_filesystem_bounds(self):
        scan=runpy.run_path(str(P1/'vm/read-board.py'))['erofs_volumes']
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'rom';raw=bytearray(5*4096);raw[1080:1082]=b'\x53\xef'
            for i in (4096,12288):
                struct.pack_into('<I',raw,i+1024,0xe0f5e1e2);raw[i+1036]=12;struct.pack_into('<I',raw,i+1060,2)
            p.write_bytes(raw);self.assertEqual([a['start'] for a in scan(p)],[4096,12288])
            for i,n in [(4096,3),(4096,0),(12288,3)]:
                buf=bytearray(raw);struct.pack_into('<I',buf,i+1060,n);p.write_bytes(buf)
                with self.assertRaises(RuntimeError):scan(p)
    def test_firmware_bounds(self):
        folder=b.INPUT/'modem/image'
        def fetch(i):return (folder/('slpi_rp.b%02d'%i)).read_bytes()
        m=(folder/'slpi_rp.mdt').read_bytes()
        size=20<<20
        self.assertEqual(b.segments(m,fetch,(0,size))['memory_span'],size)
        for bad,read,r in [(m,fetch,(0,size-1)),(m[:-1],fetch,(0,size)),(m,lambda i:fetch(i)[:-1] if i==6 else fetch(i),(0,size))]:
            with self.assertRaises(RuntimeError):b.segments(bad,read,r)
    def test_routes(self):
        self.assertTrue(b.check_ngd())
        report=b.gather()
        self.assertEqual([r['adc'] for r in report['audio']['explicit_routes']],[3,1])
        x=ET.parse(b.INPUT/'vendor/etc/mixer_paths_tavil.xml')
        c=x.find('./path[@name="main-mic"]/ctl[@name="AMIC MUX5"]');self.assertIsNotNone(c)
        c.set('value','ADC1')
        with self.assertRaises(RuntimeError):b.mic_route(x,'main-mic',5,3)
        x.getroot().append(x.find('./path[@name="main-mic"]'))
        with self.assertRaises(RuntimeError):b.mixer(x,'main-mic')

class Reply(unittest.TestCase):
    def test_capture(self):
        import slim_device as s
        first='P1slim: begin mode=1 service=769 ready=1\n'
        select='P1slim: msg=32 txn=1 sent=0 answered=1 result=0 error=0 lost=0 us=1755\n'
        stop='P1slim: end selected=1 close=0 codec_access=0\n'
        active=select.replace('msg=32 txn=1','msg=33 txn=2')
        inactive=active.replace('txn=2','txn=3')
        status='P1ngd: valid=1 version=1 status=2 cfg=0 laddr=1 writes=0\n'
        power='P1slim: active=1 inspected=1 released=1\n'
        self.assertTrue(s.parse(first+select+stop,1)['selected'])
        p=first.replace('mode=1','mode=3')+select+active+status+inactive+power+stop
        self.assertTrue(s.parse(p,3)['controller_status']['valid'])
        for bad in [p.replace('active=1','active=0'),p.replace('laddr=1','laddr=0'),p.replace('txn=3','txn=4'),
                    p.replace('msg=32','msg=33'),p.replace('inspected=1','inspected=0'),p.replace('error=0','error=90',1),
                    p.replace('result=0','result=1'),p.replace(status,''),p.replace(active,''),p.replace(inactive,''),
                    p.replace(select,select+select),p.replace(status+inactive,inactive+status),p+stop]:
            with self.assertRaises(RuntimeError):s.parse(bad,3)
