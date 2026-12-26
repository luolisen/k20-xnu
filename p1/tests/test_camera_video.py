import copy,re,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import camera_video as v
import stream_fixture as chart

class PhotoLog(unittest.TestCase):
    def test_abnormal_exit(self):
        for suffix in ('SIGABRT','SIGTRAP | sent by exc handler[39]','signal 11','exit(1)'):
            for prefix,rx in [('com.apple.mediaserverd [39]',v.cam.MEDIA_CRASH),
                               ('com.apple.camera[e2dc][rb-legacy] [175]',v.cam.CAMERA_CRASH)]:
                line=prefix+') <Notice>: exited due to '+suffix
                self.assertRegex(line,rx)
                self.assertNotRegex(line.replace(suffix,'exit(0)'),rx)
                self.assertNotRegex(line.replace('exited','\nexited'),rx)
    def test_bars(self):
        for w,h in chart.SIZES:
            raw=chart.source(w,h)
            self.assertEqual(chart.inspect(raw,w,h),[0,0,0])
            for b in (raw[:-1],raw[w*h*3//2:]+raw[:w*h*3//2],raw[:w*h]+bytes(w*h//2)+raw[w*h*3//2:]):
                with self.assertRaises(RuntimeError):chart.inspect(b,w,h)

class PhysicalPairs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=v.PRIVATE/'observations/119/log'
        files=sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:]))
        if not files:raise unittest.SkipTest('local physical samples unavailable')
        cls.t=next(p for p in v.cam.sequences(files) if v.END.encode() in p and v.BEGIN.encode() in p).decode(errors='replace').replace('\r','')
        cls.c=v.cam.evidence(d)
    def test_handoff(self):
        r=v.before_takeover(self.t,self.c)
        self.assertEqual(r['compared_active_bytes'],55987200)
        self.assertEqual(r['statistics']['n'],18)
        self.assertEqual(r['markers_after_partial_lines'],1)
        self.assertFalse(r['hands_off_release_accepted'])
        self.assertEqual([s['n'] for s in r['by_order'].values()],[9,9])
        self.assertIn('mediaserverd_crash',r['errors_in_run'])
        with self.assertRaises(RuntimeError):v.replay(Path('/'),self.c)
    def test_changed_or_missing_rows(self):
        line=v.ROW.search(self.t)[0]
        for changed in ('',line+'\n'+line,line.replace('n=30','n=31'),line.replace('first=0','first=1'),
              line.replace('420v','420f'),line.replace('bad_rows=0','bad_rows=1'),
              line.replace('hakios: camera: ',''),line+' extra',line.replace('3110400','3110399'),
              re.sub(r'neon=\S+','neon=0.000',line),re.sub('seq=[0-9]+','seq=0',line),
              line.replace('vector=1','vector=0'),line.replace('1920','1504')):
            with self.subTest(change=changed[:48]),self.assertRaises(RuntimeError):
                v.before_takeover(self.t.replace(line,changed,1),self.c)
    def test_early_or_ambiguous_input(self):
        for old,new in [(v.TAKEN,''),(v.SKIP,''),(v.END,''),(v.BEGIN+'1',v.BEGIN+'2'),
              (v.BEGIN+'2',v.STILL+'\n'+v.BEGIN+'2'),(v.BEGIN+'3',v.TAKEN+'\n'+v.BEGIN+'3'),
              ('worker-joined=1 id=4','worker-joined=0 id=4'),
              ('p1ui-owner: allowed request camera=1','p1ui-owner: allowed request camera=0')]:
            with self.subTest(marker=old),self.assertRaises((RuntimeError,ValueError)):
                v.before_takeover(self.t.replace(old,new,1),self.c)
        changed=copy.deepcopy(self.c);changed['cycles'][1]['session']+=1
        with self.assertRaises(RuntimeError):v.before_takeover(self.t,changed)
