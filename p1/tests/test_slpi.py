import sys,subprocess,tempfile,unittest,struct,contextlib,io
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import slpi_inputs as s,ram

class SensorDSP(unittest.TestCase):
    def test_input_and_embedded_parsers(self):
        blob,info=s.verify()
        self.assertEqual(info['registry']['axes']['ak0991x_0_platform'],['-y','+x','+z'])
        src=(s.S/'kernel/bsd/dev/hakios.adsp.c').read_text()
        types=src[src.index('struct smem_partition {'):src.index('struct smem_item {')]
        with tempfile.TemporaryDirectory() as folder:
            t=Path(folder);exe=t/'slpi';fw=t/'sensor'
            (t/'smem-types.inc').write_text(types);fw.write_bytes(blob)
            subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                 '-fno-sanitize-recover=all','-I',P1/'src','-I',t,P1/'tests/slpi.c','-o',exe],check=True)
            result=subprocess.check_output([exe,fw],text=True)
            zeros=sum(struct.unpack_from('<I',blob,52+i*32+20)[0] for i in range(2,22))-info['firmware']['file_bytes']
            self.assertEqual(result,f'SLPI payload=7006836 zero={zeros} dirs=13 short=256 damaged=13\n')
    def test_rail_order_and_recovery(self):
        dev=s.S/'kernel/bsd/dev'
        wifi=(dev/'hakios.wifi.c').read_text()
        clock=(dev/'hakios.raphael-clock-votes.h').read_text()
        db=wifi[wifi.index('#define CMD_DB_PHYS'):wifi.index('static void\nshow_rpmh_resource(')]
        db+=clock[clock.index('static bool\nraphael_camera_arc_level('):clock.index('bool\nhakios_raphael_camera_clock_votes(')]
        with tempfile.TemporaryDirectory() as folder:
            t=Path(folder);exe=t/'island'
            (t/'slpi-db.inc').write_text(db)
            subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined',
                 '-fno-sanitize-recover=all','-I',P1/'src','-I',t,P1/'tests/slpi_proxy.c','-o',exe],check=True)
            self.assertEqual(subprocess.check_output([exe],text=True),'island order=MX,CX,CX,MX invalid=19 failures=26 mismatch=2\n')
    def test_selection(self):
        parser=ram.argument_parser()
        for mode,args in ((0,[]),(1,['--slpi-survey']),(2,['--slpi-link']),(3,['--slpi-ssc'])):
            self.assertEqual(parser.parse_args(['ios',*args]).slpi_survey,mode)
        for other in ('--slpi-ssc','--slpi-survey','--nfc-pins','--nfc-poll'):
            with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(['ios','--slpi-link',other])
    def test_profile(self):
        a=ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)
        args=ram.adaptive_args(a).split()+['p1_slpi=1']
        s.profile(args)
        s.profile(args[:-1]+['p1_slpi=2'],2)
        s.profile(args[:-1]+['p1_slpi=3'],3)
        for mode in (0,2,3):
            with self.assertRaises(RuntimeError):s.profile(args,mode)
        for k in ('cam=0','p1_av=2','btr=9','mic=1','p1_join=1','p1_nfc=1','p1_slpi=1','ufs_native=1','touch_lat=0','loader_return_after=1'):
            with self.assertRaises(RuntimeError):s.profile(args+[k])
        for k in ('p1_slpi','ufs_write','adsp','modem','p1_rmtfs','cpus','ipa_preboot','ufs'):
            with self.assertRaises(RuntimeError):s.profile([a for a in args if not a.startswith(k+'=')])
    def test_report(self):
        from slpi_device import parse
        blob,_=s.verify()
        image='P1slpi: ready=1 disk=1 bytes=7015216 image=1 segments=20 payload=7006836 zero=13947247 pages=5120\n'
        directory='P1slpi: dir=1 bytes=65536 free=65504 line=64 entries=0 in=0 out=0 descriptor=0 tx=0 rx=0 writes=0\n'
        ok=image+directory
        self.assertTrue(parse(ok,blob)['directory_verified'])
        self.assertFalse(parse(ok,blob)['physical_sampling'])
        for k in ('disk=1','bytes=7015216','payload=7006836','segments=20','pages=5120','free=65504','writes=0','line=64'):
            with self.subTest(k=k),self.assertRaises(RuntimeError):parse(ok.replace(k,k+'1'),blob)
        for t in (image,directory,ok+directory,ok+image,ok.replace('entries=0','entries=1')):
            with self.assertRaises(RuntimeError):parse(t,blob)
    def test_link_evidence(self):
        import slpi_device as device
        from camera_cycles import sequences
        run=device.PRIVATE/'runs/20261220T181021Z'
        raw,=sequences(device.reads(run,run))
        t=raw.decode('utf-8','replace').replace('\r','')
        blob,_=s.verify()
        result=device.parse(t,blob,2)
        self.assertTrue(result['clean_link'] and result['ssc_announced'] and result['firmware_launched'])
        self.assertFalse(result['physical_sampling'])
        self.assertEqual(result['session']['services'],9)
        for before,after in (('pas=514','pas=517'),('pas=513 rc=0','pas=513 rc=-1'),
              ('memory=1 verify=1','memory=1 verify=0'),('xo=3 cx=0/6/384','xo=3 cx=0/6/385'),
              ('held=0 changed=0/0','held=0 changed=1/0'),('agreed=1\n','agreed=0\n'),
              ('polls=200','polls=199'),('done=10 clean=1','done=10 clean=0'),('stage=10 prepared=1','stage=9 prepared=1'),
              ('ssc_node=9 ssc_port=12','ssc_node=9 ssc_port=13'),('stop live=1 ack=1 down=1','stop live=1 ack=1 down=0'),
              ('P1sensor: done=10 clean=1',''),('HELLO FROM NODE 9; ours to it: SENT','')):
            with self.subTest(before=before):
                self.assertIn(before,t)
                with self.assertRaises(RuntimeError):device.parse(t.replace(before,after),blob,2)
        with self.assertRaises(RuntimeError):device.parse(t,blob,1)
        lines=t.splitlines()
        first=next(i for i,l in enumerate(lines) if l.startswith('P1sensor: pas=514'))
        partial='\n'.join(lines[:first])+'''
P1sensor: pas=514 rc=-1 answer=0
P1sensor: polls=0 peer=0 broken=0
P1sensor: stage=2 prepared=1 started=0 state=0 linked=0 hello=0 in=0 out=0 services=0 ssc_node=0 ssc_port=0 cancel=0
P1sensor: stop live=0 ack=0 down=1 aop_off=1 rails_off=1 thread_off=1
P1sensor: done=2 clean=1
'''
        r=device.parse(partial,blob,2)
        self.assertTrue(r['resources_released'])
        self.assertFalse(r['clean_link'] or r['ssc_announced'] or r['firmware_launched'])
