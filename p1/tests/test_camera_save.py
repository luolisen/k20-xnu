from pathlib import Path
import json,sys,tempfile,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_save as save,camera_trap as trap,front_interactive as front,front_device as fd,ram
class Save(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t=trap.read('20261220T121948Z')[0].decode(errors='replace').replace('\r','')
    def test_early_well(self):
        a=save.parse(self.t);self.assertTrue(a['ended'] and a['files_valid'])
        self.assertEqual(a['observed_timing'],dict(well_ms=250.171,viewfinder_absent_after_tap=True,
            dcim_first_ms=3257.196,bytes_at_first=1652251,stable_for_ms=81151.804))
        self.assertEqual(a['still_encode_ms'],[1616])
        self.assertEqual(a['still_render_ms'],[272.75])
        self.assertFalse(any(a['incidents'].values()))
        self.assertTrue(a['preview_mirrored'] and a['mirror_preference_set'])
    def test_invalid_file_records(self):
        for changed in (self.t.replace('errors=0 unavailable=0','errors=1 unavailable=0',1),
                       self.t.replace('photo=1/1652251','photo=1/missing',1),
                       self.t.replace('us=107083158','us=0',1),
                       self.t.replace('video=0 audio=0 frames=0','video=1 audio=0 frames=0',1)):
            self.assertNotEqual(self.t,changed)
            r=save.parse(changed)
            self.assertFalse(r['files_valid']);self.assertNotIn('dcim_first_ms',r['observed_timing'])
        self.assertNotIn('well_ms',save.parse(self.t.replace('delay=250171','delay=2'))['observed_timing'])
    def test_real_sections(self):
        result=trap.resolve(0x1cdce3220+0x8000,0x8000,'return0')
        self.assertTrue(result['mapped']);self.assertEqual(result['offset'],0)
        self.assertEqual(result['nearest_symbol'],'-[CAMViewfinderViewController pressShutterButtonWithTouchUpDelay:]')
        self.assertFalse(trap.resolve(0x100000014,0,'pc')['mapped'])
        self.assertFalse(trap.resolve(0x1cdce321d,0,'pc')['mapped'])
    def test_final_buffer_only(self):
        run='20261220T124544Z'
        r=trap.report(run)
        self.assertEqual((r['live_count'],r['final_count'],len(r['traps'])),(0,1,1))
        event,=r['traps']
        self.assertEqual((event['kernel_us'],event['task'],event['exception']),(119901836,'mediaserverd',6))
        self.assertEqual((event['frames'][0]['nearest_symbol'],event['frames'][0]['offset']),('-[BWGraph stop:]',828))
        live=save.parse(trap.read(run)[0].decode(errors='replace').replace('\r',''))
        summary=save.with_traps([live],r)
        self.assertEqual(summary['unique'],1)
        self.assertEqual((live['incidents']['traps'],live['incidents']['live_traps']),(1,0))
        self.assertTrue(live['movie']['recording_confirmed'])
        self.assertFalse(live['movie']['indexed_single_movie'])
        self.assertEqual(live['observed_timing']['dcim_first_ms'],11219.057)
        self.assertIsNone(live['observed_timing']['indexed_ms'])
        self.assertEqual(trap.reconcile([dict(event,span=0)],[event]),[event])
        self.assertEqual(len(trap.reconcile([event,event],[event])),2)
        self.assertEqual(len(trap.reconcile([event],[event,dict(event,kernel_us=119901837)])),2)
    def test_final_corruption(self):
        raw=(trap.PRIVATE/'runs/20261220T124544Z/kernel.log').read_bytes()
        for key,repl in ((b'119.901836',b'unknown'),(b'P1mediaTrap: task=',b'P1mediaTrap: ---'),
                         (b'--- kernel message buffer ---',b'---'),(b'depth=0 return=',b'depth=1 return=')):
            self.assertIn(key,raw)
            with self.assertRaises(RuntimeError):trap.final_messages(raw.replace(key,repl))
    def test_rear_jpeg(self):
        r=save.parse(trap.read('20261220T125039Z')[0].decode(errors='replace').replace('\r',''))
        self.assertTrue(r['visible_graphs_match_mirror'] and r['files_valid'])
        self.assertEqual(r['formats'][-1]['jpg'],1)
        self.assertEqual(r['observed_timing']['dcim_first_ms'],1981.109)
        self.assertEqual(r['still_encode_ms'],[198])
        self.assertFalse(any(r['incidents'].values()))
    def test_trap_replay(self):
        # Fault-injection fixture only. The real trial above had no exception.
        msg=('P1mediaTrap: task=mediaserverd pid=9 exception=6 pc=18db3073c lr=1cdceb220 slide=8000\n'
             'P1mediaFrame: pid=9 depth=0 return=1cdceb220\n')
        (rec,)=trap.parts(msg)
        self.assertEqual(rec['frames'][0]['nearest_symbol'],'__dispatch_assert_queue_fail')
        self.assertEqual(rec['frames'][2]['offset'],0)
        for q in [msg.replace('depth=0','depth=1'),msg.replace('pid=9 depth','pid=11 depth')]:
            with self.assertRaises(RuntimeError):list(trap.parts(q))
    def test_manual_pairs(self):
        clean=front.inspect([self.t.encode()])
        self.assertTrue(clean['complete_mechanical_pairs'] and clean['streams'][0]['passed'])
        for key in ('p1front: cycle=1 leg=1 ','p1front: cycle=1 leg=0 '):
            self.assertFalse(front.inspect([self.t.replace(key,'').encode()])['complete_mechanical_pairs'])
        with self.assertRaises(RuntimeError):front.inspect([self.t.encode(),self.t.replace(
            'leg=0 setup=1','leg=0 setup=0').encode()])
        self.assertFalse(front.inspect([self.t.replace('worker-joined=1 id=3','worker-joined=1 id=8').encode()])['streams'][0]['passed'])
    def test_screen_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)
            (d/'front-preview').write_bytes(b's5k3t2\n');(d/'camera-watch').touch()
            self.assertFalse(ram.user_screen_target(d))
            (d/'from-store.json').touch();self.assertTrue(ram.user_screen_target(d))
            for name in ('installed-package','use-var','request-stop','interactive-returned','lab.map','results.json'):
                (d/name).touch();self.assertFalse(ram.user_screen_target(d));(d/name).unlink()
            (d/'camera-watch').unlink();(d/'camera-watch').symlink_to(d/'from-store.json')
            self.assertFalse(ram.user_screen_target(d))
