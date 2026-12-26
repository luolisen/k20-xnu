"""Read the verified backup directly. Simulate only the remote file client."""
from pathlib import Path
import subprocess,sys,tempfile,unittest,io,contextlib
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import sensor_files as reg,ram
class SensorFiles(unittest.TestCase):
    def test_index_and_listener(self):
        reg.references()
        data,n=reg.build()
        self.assertEqual(n,[158,41,1,4])
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp);archive=d/'private';exe=d/'test'
            archive.write_bytes(data);archive.chmod(0o600)
            subprocess.run(['clang','-O1','-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-function',
                '-fsanitize=address,undefined','-fno-sanitize-recover=all','-I',P1/'src',
                P1/'tests/sensor_files.c','-o',exe],check=True)
            self.assertIn('204 archive entries, 6 synthetic hardware attributes, 5 directories and 65536 malformed envelopes checked',
                subprocess.check_output([exe,archive],text=True))
    def test_provenance(self):
        for rows in ([],[(5,'bad',b'0')],[(1,'../../x',b'1')],[(1,'sym/link',b'2')],[(2,'bad',b'3')],
                     [(3,'sns_reg_config',b'4'),(2,'x.json',b'5')],[(1,'dup',b'6'),(1,'dup',b'7')],
                     [(1,'blank',b'')],[(4,'unexpected',b'')],[(3,'sns_reg_config',b'x'*61441)]):
            with self.assertRaises(RuntimeError):reg.encode(rows)
    def test_args(self):
        parser=ram.argument_parser()
        self.assertEqual(parser.parse_args(['ios','--slpi-files']).slpi_survey,5)
        for other in ('--slpi-rpc','--slpi-ssc','--nfc-poll'):
            with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(['ios','--slpi-files',other])
        args=ram.adaptive_args(ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)).split()
        reg.s.profile(args+['p1_slpi=5'],5)
        with self.assertRaises(RuntimeError):reg.s.profile(args+['p1_slpi=5','cam=0'],5)
    def test_file_service_on_device(self):
        import slpi_device as dev
        from camera_cycles import LIVE,HEAD
        import hashlib
        d=dev.PRIVATE/'runs/20261220T184545Z'
        fs=dev.reads(d,d)
        raw,omitted=dev.continuous(fs)
        self.assertEqual([x['repeated_prefix'] for x in omitted],[3858])
        self.assertEqual(hashlib.sha256(raw).hexdigest(),'6b3031b1f7fef783a395eedd53190739c976a768735765b137f64bd262561879')
        with tempfile.TemporaryDirectory() as tmp:
            ix=next(i for i,f in enumerate(fs) if f.name==omitted[0]['snapshot'])
            f=Path(tmp)/'altered'
            for offset in (0,HEAD,HEAD+70000):
                buf=bytearray(fs[ix].read_bytes())
                buf[buf.index(LIVE)+len(LIVE)+offset]^=1
                f.write_bytes(buf)
                with self.subTest(offset=offset),self.assertRaises(RuntimeError):
                    dev.continuous(fs[:ix]+[f]+fs[ix+1:])
        text=raw.decode('utf8','replace').replace('\r','')
        fw,_=dev.slpi.verify()
        r=dev.parse(text,fw,5)
        self.assertTrue(r['physical_sampling'] and r['rpc']['clean'] and r['rpc']['files_served'])
        self.assertEqual(r['ssc']['changing_streams'],['accel','gyro','mag'])
        self.assertEqual(r['rpc']['registry']['io']['bytes'],142454)
        self.assertFalse(r['rpc']['registry']['files_closed'])
        self.assertEqual(r['rpc']['release']['retired'],1)
        self.assertEqual(r['rpc']['release']['exact'],0)
        for x,y in [('size=168542','size=168541'),('board=40','board=41'),('count=210 hw=1','count=209 hw=1'),
                ('requests=2800','requests=2799'),('replies=2804','replies=2803'),('fsr=1024','fsr=1026'),
                ('exact=0 retired=1','exact=1 retired=1'),('route=1 quirk=1','route=0 quirk=1'),
                ('reads=404','reads=405'),('calibration=157','calibration=156'),
                ('method=4 count=404','method=3 count=404'),('denied=1559','denied=1560'),
                ('calls=2805','calls=2806'),('entries=199','entries=202'),('closed=207','closed=210'),
                ('stream=1 configs=1','stream=2 configs=1')]:
            self.assertIn(x,text)
            with self.subTest(x=x),self.assertRaises(RuntimeError):dev.parse(text.replace(x,y),fw,5)
        with self.assertRaises(RuntimeError):dev.parse(text,fw,4)
