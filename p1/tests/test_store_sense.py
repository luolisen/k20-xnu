"""Host controls for the G8 actuator and ambient service. No USB access."""
import sys,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import bootline,store_sense as sense,store_package as package,store_candidate as trial,store_motion
from pack_ram import S
from store_root import U
ROOT=Path('root-store.apfs')
OPT=dict(rear_warmup=4,handset_av=True,motion=True,sense=True)
PASSIVE="""P1ambient: store=1 policy=1 sensor=1 preference_writes=0
raphael-haptic: type=0x15 subtype=0x9 writable=1
P1act: ready=1 wf=0 min_gap_ms=150
P1act: store=1 usb=0 imu=0 stimulus=0
P1light: begin=1 cb=1 bks=1 notify=1
P1light: stream=1
P1light: seq=2 lux10=0 near=1 quality=3 proxq=3 heartbeat=1 on=1 factor=-1 auto=0 status=-1 slider=500 level=50 panel=50 curve=4 ready=0 local=0 ms=3284
raphael-haptic: quiesced events=0 capped=0 PCM=0 fault=0
"""
class StoreSense(unittest.TestCase):
    def test_arguments_match_existing_storage(self):
        self.assertEqual(package.camera_request(4,True,True,True),OPT)
        cmd=trial.args_for(ROOT,**OPT)
        self.assertEqual(bootline.require(cmd)['remaining'],0)
        production=package.bootargs(ROOT,**OPT)
        self.assertEqual(bootline.require(production)['remaining'],21)
        self.assertEqual(production.replace('p1_slpi=12','p1_slpi=11'),
                         package.bootargs(ROOT,rear_warmup=4,handset_av=True,motion=True))
        self.assertEqual(cmd.replace('p1_slpi=12','p1_slpi=11'),trial.args_for(ROOT,rear_warmup=4,handset_av=True,motion=True))
        trial.profile(cmd,ROOT,**OPT)
        for bad in ('p1_slpi=11','p1_slpi=10','p1_gnss=2','haptic=9','p1_xtra=1','torch=3','p1_join=1','cam_front=1'):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):
                trial.profile(cmd.replace('p1_slpi=12',bad),ROOT,**OPT)
        for bad in (dict(sense=True),dict(sense=1,motion=True),dict(OPT,motion=False),dict(OPT,sense=1),dict(OPT,sense=False)):
            with self.assertRaises(RuntimeError):package.camera_options(bad)
        with self.assertRaises(RuntimeError):package.camera_request(4,True,True,1)
    def test_passive_events(self):
        report=sense.runtime(PASSIVE)
        self.assertTrue(sense.ready(report))
        self.assertEqual(report['covered_checkpoints'],1)
        self.assertFalse(report['ambient']['changed_and_confirmed'])
        self.assertFalse(report['physical_feel_verified'])
        self.assertEqual(report['events'],0)
        for old,new in [('fault=0','fault=1'),('usb=0','usb=1'),('events=0','events=1'),('wf=0','wf=1'),
                        ('ready=0','ready=1'),('heartbeat=1','heartbeat=0'),('proxq=3','proxq=0')]:
            with self.subTest(old=old),self.assertRaises(RuntimeError):sense.runtime(PASSIVE.replace(old,new))
        for item in ('P1buzz: armed=1','P1core: ready=1','P1act: sample=2','P1torch: survey=1','P1feel: armed=1',
                     'P1loc: selected=2','P1light: exception=1','P1erm: trial=0'):
            with self.subTest(item=item),self.assertRaises(RuntimeError):sense.runtime(PASSIVE+item+'\n')
        for k,v in (('actuator_faults',1),('automatic_stimulus',True),('preference_changes',1),('actuator_stopped',False)):
            self.assertFalse(sense.ready(dict(report,**{k:v})))
    def test_real_client(self):
        t=U/'root-store'
        if not sense.selected(t):self.skipTest('requires G8 boot volume')
        store_motion.verify_inputs(t,S/'build/artifacts/kernel.macho')
        self.assertTrue(sense.selected(t))
        self.assertEqual((t/sense.JOB).read_bytes(),sense.jobs(True))
        self.assertEqual(sense.jobs(True).removeprefix(sense.jobs(False)),b'/redwood/bin/p1-light &\n')
        self.assertIn('bin/p1-light',store_motion.validate(t,compiled=True))
        self.assertNotIn(b'--ram-auto',(t/sense.LIGHT).read_bytes())
