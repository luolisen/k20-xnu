"""Only assembled, private inputs can stand in for a real release tree."""
import shutil,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import store_camera as sc
import store_motion as motion
from store_root import U

class CameraRuntime(unittest.TestCase):
    def test_idle_only(self):
        gate='p1prepare: home=1 recheck=1\n'
        prep='p1prepare: linked=1 still=1 us=77166378 elapsed=110528 from=1 to=0\n'
        q=sc.sidebar_runtime((gate+prep)*3)
        self.assertTrue(q['guarded'] and q['prepared'])
        self.assertEqual(q['elapsed_ms'],110.528)
        self.assertIsNone(sc.sidebar_runtime('p1warm: old release'))
        for busy in ('p1prepare: home=0 recheck=-1\n','p1prepare: home=1 recheck=0\n'):
            self.assertTrue(sc.sidebar_runtime(busy)['guarded'])
            self.assertFalse(sc.sidebar_runtime(busy+prep)['guarded'])
        for bad in (gate,gate+prep+prep.replace('110528','110529'),gate+prep.replace('still=1','still=0')):
            self.assertFalse(sc.sidebar_runtime(bad)['guarded'])

    def test_overlapping_prewarm(self):
        s=("raphael-camera: preview warmup=4; clean content rejection is retryable\n"
           "raphael-camera: rear live-read preview registered; fresh RAW\n"
           "raphael-camera: session=1 start=1, persistent sensor/PHY\n"
           "the imx586's colour tuning from /redwood/fw/camera-imx586.isp: 3 colour matrices\n"
           "raphael-camera: session=1 end ok=1 stopped=1 cleanup=1 completed=76 delivered=73\n")
        x=sc.runtime(s+s)
        self.assertEqual((x['sensor_sessions'],x['clean_sessions'],x['warmup']),([1],[1],[4]))
        self.assertTrue(x['tuning_loaded'] and x['rear_registered'])
        self.assertFalse(x['preview_seen'] or x['fault'])
        for fault in ('focus: completion notification error -8','raphael-camera: session=1 end ok=0',
                      'focus: stream completion interface unavailable'):
            self.assertTrue(sc.runtime(s+fault)['fault'])
        self.assertTrue(sc.runtime(s+'PrimaryScaler: the first picture given')['preview_seen'])

class ProductionCamera(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        original=U/'root-store'
        if (original/sc.ISP).is_file() and motion.selected(original):
            # Check the real combined volume before isolating the AV files.
            sc.validate(original)

    def setUp(self):
        original=U/'root-store'
        if not (original/sc.ISP).is_file():self.skipTest('needs the assembled tuned boot volume')
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree=Path(tmp.name).resolve()
        av=sc.AV_FILES if (original/sc.DEFAULTS).is_file() else ()
        for n in (sc.MEDIA,sc.SB,sc.REAR,sc.TABLE,sc.ISP,'etc/rc.jobs','etc/inject.conf')+av:
            f=self.tree/n
            f.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(original/n,f)
        (self.tree/'bin').mkdir()
        if motion.selected(original):
            # This AV-only copy omits the motion firmware and Compass library.
            # An orphaned Compass binding must fail the production validator.
            conf=self.tree/'etc/inject.conf'
            full=conf.read_bytes()
            self.assertTrue(full.endswith(sc.AV_LINE+motion.m.PAIR))
            with self.assertRaisesRegex(RuntimeError,'unexpected capture defaults'):
                sc.validate(self.tree)
            conf.write_bytes(full.removesuffix(motion.m.PAIR))
            # The AV-only tree has no ambient client. Reject its orphaned
            # job before reducing this fixture to the original AV service set.
            if motion.store_sense.selected(original):
                job=self.tree/'etc/rc.jobs'
                self.assertEqual(job.read_bytes(),motion.store_sense.jobs(True))
                with self.assertRaisesRegex(RuntimeError,'unexpected startup jobs'):
                    sc.validate(self.tree)
                job.write_bytes(motion.store_sense.jobs(False))
        self.assertEqual(len(sc.validate(self.tree)),5+len(av))
    def test_broken_links_and_unwanted_jobs(self):
        for name in ('lib/libp1.camera-health.dylib','fw/raphael-camera-front-ready','bin/cam-gesture','bin/ui-drag','bin/av-playback','fw/network'):
            f=self.tree/name
            f.symlink_to('unavailable')
            with self.assertRaises(RuntimeError):sc.validate(self.tree)
            f.unlink()
        (self.tree/'etc/rc.jobs').write_bytes((sc.ROOT/'p1/src/rc-camcycle').read_bytes())
        with self.assertRaises(RuntimeError):sc.validate(self.tree)
    def test_observer_exclusion(self):
        f=self.tree/'etc/inject.conf'
        base=f.read_bytes()
        for row in (b'/redwood/lib/libp1.camera-health.dylib Camera',b'/redwood/lib/test.dylib Camera'):
            f.write_bytes(base+row+b'\n')
            with self.assertRaises(RuntimeError):sc.validate(self.tree)
    def test_instrumentation(self):
        for name in (sc.MEDIA,sc.SB):
            f=self.tree/name
            original=f.read_bytes()
            for key in sc.DIAG:
                f.write_bytes(original+key)
                with self.assertRaises(RuntimeError):sc.validate(self.tree)
            f.write_bytes(original)
    def test_rear_and_calibration(self):
        for name in (sc.REAR,sc.TABLE,sc.ISP):
            f=self.tree/name
            original=f.read_bytes()
            f.write_bytes(original[:-1])
            with self.assertRaises(RuntimeError):sc.validate(self.tree)
            f.write_bytes(original)
        f=self.tree/sc.MEDIA
        f.write_bytes(f.read_bytes().replace(b'kFigCaptureStreamNotification_AFOperationCompleted',b'wrong'))
        with self.assertRaises(RuntimeError):sc.validate(self.tree)
