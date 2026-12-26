"""Offline tests for passive store services. Never issue a USB request."""
import copy,json,sys,unittest
from pathlib import Path
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import store_package as pkg,store_candidate as trial,store_motion as release,bootline
from snapshot import ROOT
from store_root import U
from pack_ram import S
from ios_images import digest
import dual_dsp_device as pair

class StoreMotion(unittest.TestCase):
    def test_profiles(self):
        root=Path('root-store.apfs')
        opt=dict(rear_warmup=4,handset_av=True,motion=True)
        self.assertEqual(pkg.camera_options(opt),opt)
        for bad in ({'motion':True},dict(rear_warmup=4,motion=True),dict(opt,motion=1),dict(opt,motion=False)):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):pkg.camera_options(bad)
        for bad in (0,1,None,'1'):
            with self.assertRaises(RuntimeError):pkg.camera_request(4,True,bad)
        with self.assertRaises(RuntimeError):pkg.bootargs(root,rear_warmup=4,motion=True)
        a=trial.args_for(root,**opt);b=pkg.bootargs(root,**opt)
        self.assertEqual(bootline.require(a)['remaining'],0)
        self.assertEqual(bootline.require(b)['remaining'],21)
        self.assertEqual(a,b.replace('p1_md=0 p1_bus=3','p1_md=1 p1_gen=0 p1_bus=2 p1_inline=1'))
        trial.profile(a,root,**opt)
        with self.assertRaises(RuntimeError):bootline.require(a+'x')
        for k in ('p1_slpi=11','p1_av=2','p1_slim=10','ufs_write=0','modem=0','btr=9','p1_gen=0','p1_inline=1'):
            for changed in (a.replace(k,''),a+' '+k,a.replace(k,k+'1')):
                with self.subTest(key=k),self.assertRaises(RuntimeError):trial.profile(changed,root,**opt)
        for k in ('cam_front_motor=1','p1_nfc=1','p1_join=1','p1_rf=1','rec_secs=1','p1_slpi=10','adsp_step=1'):
            with self.subTest(key=k),self.assertRaises(RuntimeError):trial.profile(a+' '+k,root,**opt)
    def test_physical_reference(self):
        tree=U/'root-store'
        if not release.selected(tree):self.skipTest('requires the passive motion image')
        release.verify_inputs(tree,S/'build/artifacts/kernel.macho')
        result=release.validate(tree)
        self.assertNotIn(str(release.REGISTRY),result)
        self.assertNotIn('bin/p1-motion',result)
        self.assertFalse((tree/'bin/av-playback').exists())
        self.assertNotIn(b'IOHIDEventCreateAmbientLightSensorEvent',(tree/release.m.HID).read_bytes())
    def test_segment_evidence(self):
        from field_link import reads
        from snapshot import PRIVATE
        ref=json.loads((ROOT/'evidence/p1/slpi-device-195.json').read_bytes())
        p=PRIVATE/'runs'/ref['run']
        fs=reads(p,p);end=(p/'kernel.log').read_bytes()
        raw,record=pair.retained_windows(fs,end)
        self.assertFalse(record['entire_live_history'])
        self.assertEqual(record['windows'],ref['coverage']['windows'])
        self.assertEqual(record['missing_motion_checkpoints'],199)
        self.assertEqual(record['gap_between_snapshot_seconds'],[240,5741])
        self.assertEqual(raw.count(b'[unobserved interval]'),1)
        self.assertEqual(raw.count(b'P1pair: joined='),1)
        for bad in (fs[:-3],fs[1:3]+fs[:1]+fs[3:],fs[:3]+fs[2:]):
            with self.assertRaises(RuntimeError):pair.retained_windows(bad,end)
        pos=end.index(b'== KERNEL LOG ==\n')+22
        with self.assertRaises(RuntimeError):pair.retained_windows(fs,end[:pos]+bytes([end[pos]^1])+end[pos+1:])
    def test_rotation_interrupt(self):
        user='P1field: pairs=957 raw_min=171775 raw_max=179848 adjusted_min=70989 adjusted_max=82482 gyro_prior=2451 mag_prior=0 gyro_missed=0 mag_missed=0'
        event='P1rot: type=9 unreliable=0 low=0 medium=955 high=0 published=955'
        pos=user.index('2451')+2
        raw=user[:pos]+event+'\n'+user[pos:]+'\n'
        proof='\n'+raw+'\n--- kernel message buffer ---\n[  146.951296]: '+event+'\n'
        good,records=pair.separate(raw,proof)
        self.assertEqual(good,event+'\n'+user+'\n')
        self.assertEqual(records[0]['inner'],'P1rot')
        for bad in (proof.replace('955','956',1),proof[:-3]+'6\n',proof.split('---')[0],proof+proof):
            with self.assertRaises(RuntimeError):pair.separate(raw,bad)
    def test_release_rejection(self):
        ref=json.loads((ROOT/'evidence/p1/slpi-device-195.json').read_bytes())
        motion=ref['motion'];ssc=ref['ssc']
        facts=dict(automatic_tests=False,sensor_joined=True,audio_stopped=True,rpc_clean=True,registry_read=True,
            clean_link=True,ssc_clean=True,endpoint=ssc['endpoint'],service=ref['service'],disabled=10,
            shutdown=ref['shutdown'],backboardd_spawns=1,locationd_spawns=1,fault_records=0,
            changing_streams=ssc['changing_streams'],hid_created=motion['hid_created'],
            quality=motion['quality'],hid_last=motion['hid_last'])
        self.assertTrue(release.ready(facts))
        for path,value in [('disabled',9),('endpoint.closed',21),('service.disable_replies',9),
                ('shutdown.thread_off',0),('hid_last.gyro.errors',1),('quality.mag.published',0),
                ('registry_read',False),('automatic_tests',True),('backboardd_spawns',2),
                ('ssc_clean',False),('sensor_joined',False),('rpc_clean',False),('changing_streams',['gyro'])]:
            changed=copy.deepcopy(facts);row=changed
            for key in path.split('.')[:-1]:row=row[key]
            row[path.split('.')[-1]]=value
            with self.subTest(field=path):self.assertFalse(release.ready(changed))
