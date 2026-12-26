"""Independent control packets and synthetic sample/quality edge cases."""
import contextlib,io,sys,tempfile,subprocess,unittest
from pathlib import Path
from test_ssc import le,uid,control,field,hits,reply,indication,SUID
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import motion_inputs as ref,ram

def emitter(fusion=False):
    def emit(name,data):
        return 'static const uint8_t '+name+'[]={'+','.join(map(str,data))+'};\n'
    defs='';entries=[]
    names=['registry','accel','gyro','mag','ambient_light','proximity','sensor_temperature','gyro_cal','mag_cal']
    slot_type=[0,1,2,3,4,5,6,1,2,3,7,8,4,5,7,8]
    lookup=[0,1,2,3,4,5,6,10,11]
    start=[14,15,7,8,9,12,13]
    stop=[7,8,9,12,13,14,15]
    if fusion:
        names+=['geomag_rv','game_rv','device_orient']
        slot_type+=[9,10,11,9,10,11]
        lookup+=[16,17,18];start+=[19,20,21];stop+=[19,20,21]
    for k,i in enumerate(lookup+start+stop):
        typ=slot_type[i];dest=uid(100+typ,200+typ)
        name=names[typ].encode();tx=i+1+(len(slot_type) if k>=len(slot_type) else 0)
        if k<len(lookup):msg=control(tx,SUID,512,field(1,name)+b'\x10\x01\x18\x00')
        elif k>=len(slot_type):msg=control(tx,dest,10,None)
        elif typ<4 or (fusion and typ in (4,9,10)):msg=control(tx,dest,513,le('Bf',13,10.0 if typ>=3 else 50.0))
        else:msg=control(tx,dest,514,None)
        a='m%d'%k;b='q%d'%k;c='h%d'%k
        defs+=emit(a,msg)+emit(b,reply(tx))
        if k<len(lookup):defs+=emit(c,hits(name,[dest]))
        entries.append('{%d,%s,sizeof(%s),%s,sizeof(%s),%s}'%(i,a,a,b,b,(c+',sizeof('+c+')') if k<len(lookup) else 'NULL,0'))
    defs+='struct fixture {unsigned slot;const uint8_t *data;unsigned size;const uint8_t *reply;unsigned nreply;const uint8_t *suid;unsigned nsuid;};\n'
    defs+='static const struct fixture expect[]={'+','.join(entries)+'};\n'
    def data(name,t,stamp,payload,mid=1025):
        return emit(name,indication(uid(100+t,200+t),[(mid,stamp,payload)]))
    def v(*values,k=1):return field(k,le('f'*len(values),*values))
    for name,t,stamp,values,tail in [
        ('unreliable',1,1,(0,0,-34),b'\x10\0'),('nostatus',1,2,(2,3,4),b''),
        ('malformed',1,3,(2,3,4),b'\x10\x04'),('incomplete',1,4,(2,3),b'\x10\x03'),
        ('accel',1,50,(0,0,9.80665),b'\x10\x03'),('gyro',2,50,(1,2,-1),b'\x10\x03'),
        ('mag',3,50,(2,3,4),b'\x10\x03'),('light',4,50,(127.5,431),b'\x10\x03')]:
        defs+=data(name,t,stamp,v(*values)+tail)
    defs+=data('prox',5,50,b'\x08\x01\x10\xde\x05\x18\x03',769)
    defs+=data('gcal',7,25,v(.5,1,0)+b'\x20\x02',1022)
    defs+=data('mcal',8,25,v(1,1,3)+v(2,2,3,k=2)+v(0,1,0,-1,0,0,0,0,1,k=3)+b'\x20\x03',1022)
    defs+=data('badcal',8,26,v(1,1)+b'\x20\x03',1022)
    defs+=data('badmatrix',8,26,v(1,1,1,k=3)+b'\x20\x03',1022)
    defs+=data('badtime',8,24,v(1,1,1)+b'\x20\x03',1022)
    defs+=data('badstatus',8,26,v(1,1,1)+b'\x20\x04',1022)
    if fusion:
        defs+=data('geo',9,70,v(0,0,0,1)+b'\x10\x03')
        defs+=data('game',10,70,v(.5,.5,-.5,.5)+b'\x10\x02')
        defs+=data('invalid_norm',9,71,v(1,1,1,1)+b'\x10\x03')
        defs+=data('invalid_lane',9,71,v(float('inf'),0,0,1)+b'\x10\x03')
        defs+=data('short_quat',9,71,v(0,0,1)+b'\x10\x03')
        defs+=data('unknown_quat',9,71,v(0,0,1,0)+b'\x10\x00')
        defs+=data('orient',11,70,b'\x08\x03',776)
        defs+=data('bad_orient',11,71,b'\x08\x04',776)
        defs+=data('none_orient',11,71,b'\x08'+b'\xff'*9+b'\x01',776)
        defs+=data('als_extended',4,60,v(12,102,33,2,3,0)+b'\x10\x03')
        defs+=data('als_short',4,61,v(1.25)+b'\x10\x03')
        defs+=data('als_many',4,62,v(*range(17))+b'\x10\x03')
        defs+=data('als_negative',4,62,v(-.0001)+b'\x10\x03')
        defs+=data('als_cfg',4,62,le('BfBB',13,10,64,0),768)
        defs+=data('als_cfg_dupe',4,62,le('BfBB',13,10,64,0)+b'\x40\x01',768)
        defs+=data('newer',7,51,v(7,8,9)+b'\x20\x03',1022)
        defs+=data('barrier',7,52,b'\x20\x00',1022)
        defs+=data('same_time',7,52,v(1,2,3)+b'\x20\x03',1022)
        defs+=data('late_cal',7,51,v(1,2,3)+b'\x20\x03',1022)
    return defs

class Motion(unittest.TestCase):
    def test_packets(self):
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d);exe=tmp/'motion'
            (tmp/'motion-vectors.inc').write_text(emitter())
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O1','-I',P1/'src','-I',tmp,
                '-fsanitize=address,undefined','-fno-sanitize-recover=all',P1/'tests/motion.c','-o',exe],check=True)
            self.assertIn('5 sensors, 2 calibrations, quality, conversion, lifetime passed',subprocess.check_output([exe],text=True))
    def test_fusion_packets(self):
        with tempfile.TemporaryDirectory() as d:
            tmp=Path(d);exe=tmp/'fusion'
            (tmp/'motion-vectors.inc').write_text(emitter(True))
            subprocess.run(['clang','-std=c11','-Wall','-Wextra','-Werror','-O1','-I',P1/'src','-I',tmp,
                '-DP1_TEST_FUSION=1','-fsanitize=address,undefined','-fno-sanitize-recover=all',
                P1/'tests/motion.c','-o',exe],check=True)
            self.assertIn('22 ports, 32 exact requests',subprocess.check_output([exe],text=True))
    def test_profile(self):
        parser=ram.argument_parser()
        self.assertEqual(parser.parse_args(['ios','--slpi-motion']).slpi_survey,6)
        self.assertEqual(parser.parse_args(['ios','--slpi-fusion']).slpi_survey,7)
        for flag in ('--slpi-fusion','--slpi-files','--slpi-ssc','--nfc-poll'):
            with self.assertRaises(SystemExit),contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(['ios','--slpi-motion',flag])
        self.assertEqual(ref.stock()['ProgramArguments'],['/usr/libexec/locationd'])
        self.assertEqual(ref.plistlib.loads(ref.job())['ProgramArguments'],['/redwood/sbin/locationd'])
        self.assertNotIn('KeepAlive',ref.plistlib.loads(ref.job()))
        args=ram.adaptive_args(ram.ios_args(0,7,Path('root-device.apfs'),'panel',False,0,0,3,False,False,0,0,False,2)).split()+['p1_slpi=6']
        ref.slpi.profile(args,6)
        for extra in ('cam=1','p1_slim=1','btr=1','ufs_write=1','p1_slpi=6','adsp=1'):
            with self.assertRaises(RuntimeError):ref.slpi.profile(args+[extra],6)
        with tempfile.TemporaryDirectory() as d:
            t=Path(d);(t/'bin').mkdir();(t/ref.PROBE).touch()
            with self.assertRaises(RuntimeError):ref.selected(t)
    def test_real_hid_and_coremotion(self):
        from slpi_device import PRIVATE,reads,continuous,parse,slpi
        d=PRIVATE/'runs/20261220T190011Z'
        raw,excluded=continuous(reads(d,d))
        self.assertFalse(excluded)
        t=raw.decode('utf8','replace').replace('\r','')
        fw,_=slpi.verify()
        doc=parse(t,fw,6)
        motion=doc['motion']
        self.assertEqual(motion['changing_native_streams'],['accel','gyro','mag'])
        self.assertEqual(motion['coremotion'][2]['mag']['samples'],120)
        self.assertEqual(motion['coremotion'][2]['fusion']['samples'],0)
        self.assertEqual(motion['access_denials']['nonread'],1570)
        self.assertEqual(doc['ssc']['streams']['ambient_light']['port']['bad'],10)
        self.assertEqual(motion['quality']['gyro']['unavailable'],4)
        self.assertEqual(motion['hid_last']['mag']['corrected'],602)
        self.assertTrue(doc['rpc']['clean'])
        for x,y in (('closed=16','closed=17'),('events=6348','events=6347'),('high=6445','high=6446'),
            ('nonread=1570','nonread=1'),('polls=1400','polls=200'),('sent=2425 nonzero=2425','sent=2424 nonzero=2425'),
            ('type=1 samples=120 changes=108','type=1 samples=120 changes=120'),
            ('P1cm: end=2','P1cm: end=0'),('P1motion: tick=1200','P1motion: tick=1400')):
            self.assertIn(x,t)
            with self.subTest(x=x),self.assertRaises(RuntimeError):parse(t.replace(x,y),fw,6)
        with self.assertRaises(RuntimeError):parse(t,fw,5)
    def test_real_firmware_vectors_and_no_native_bearing(self):
        from slpi_device import PRIVATE,reads,continuous,parse,slpi
        d=PRIVATE/'runs/20261220T191242Z'
        raw,excluded=continuous(reads(d,d))
        self.assertFalse(excluded)
        t=raw.decode('utf8','replace').replace('\r','')
        fw,_=slpi.verify()
        doc=parse(t,fw,7)
        self.assertTrue(doc['rpc']['clean'] and doc['clean_link'] and doc['ssc']['clean'])
        fusion=doc['fusion']
        self.assertEqual(fusion['decode']['ambient_light']['min'],8)
        self.assertEqual(fusion['decode']['ambient_light']['trusted'],8)
        self.assertEqual(fusion['trusted_ranges']['gyro']['minimum'],[-2,-4,12])
        self.assertEqual(fusion['calibration_pairing']['gyro_prior'],2322)
        self.assertEqual(fusion['firmware_rotation']['geomag_rv']['published'],1283)
        self.assertEqual(fusion['firmware_observed'][2]['game_rv']['samples'],125)
        self.assertEqual(fusion['native_motion_callbacks'],0)
        self.assertEqual(fusion['valid_heading_callbacks'],0)
        self.assertEqual(doc['motion']['hid_last']['gyro']['corrected'],2427)
        for x,y in [('gyro_prior=2322','gyro_prior=2428'),('frame=4 supported=1','frame=1 supported=1'),
                    ('min=8 max=8 rate=0','min=8 max=17 rate=0'),('trusted=1283','trusted=1284'),
                    ('min=-2/-4/12','min=-2/-4/15'),('samples=125 changes=107','samples=125 changes=126'),
                    ('published=1291','published=1292'),('pairs=603','pairs=604'),
                    ('events=0 samples=0 changes=0','events=0 samples=1 changes=0'),
                    ('lost=0 projected=124','lost=2000 projected=124'),
                    ('P1rot: type=10','P1rot: type=9'),('P1heading: cycle=2','P1heading: cycle=1')]:
            self.assertIn(x,t)
            with self.subTest(x=x),self.assertRaises(RuntimeError):parse(t.replace(x,y),fw,7)
        with self.assertRaises(RuntimeError):parse(t,fw,6)
