"""Run the production AF search with delayed lens epochs under ASan/UBSan."""
import json,re,sys,subprocess,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from pack_ram import S
from snapshot import PRIVATE,ROOT
from camera_cycles import sequences
from camera_gestures import analyse,evidence,pipeline_metrics,PIPELINE

class CameraPipeline(unittest.TestCase):
    def replay(self,n):
        record=json.loads((ROOT/f'evidence/p1/ios-{n}.json').read_bytes())
        d=PRIVATE/'runs'/record['run']
        if not d.is_dir():self.skipTest('private preview log unavailable')
        self.assertEqual(evidence(d),record['camera_gestures'])
        live=sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))
        text=next(t.decode('utf-8','replace').replace('\r','') for t in live
                  if b'argv[1] = K20-P1-gesture-open' in t and b'P1 gesture sequence sent=1' in t)
        return text,analyse(text)

    def test_seven_real_scans(self):
        text,doc=self.replay(89)
        taps=doc['focus_taps']
        self.assertTrue(doc['focus_roundtrip'] and doc['zoom_in_and_back'])
        self.assertEqual(sum(t['movement_commands'] for t in taps),90)
        self.assertEqual(sum(t['pipeline']['paired'] for t in taps),74)
        self.assertTrue(all(t['pipeline']['verified'] for t in taps))
        # The stream can finish normally even when timing evidence is bad.
        for key in ('missed','rejected'):
            bad=PIPELINE.sub(lambda m:m[0].replace(key+'=0',key+'=1'),text[text.index('P1 gesture begin id=1 '):],1)
            changed=analyse(text[:text.index('P1 gesture begin id=1 ')]+bad)
            self.assertFalse(changed['focus_taps'][0]['pipeline']['verified'])
            self.assertTrue(changed['focus_taps'][1]['pipeline']['verified'])

    def test_busy_scan_boundaries(self):
        text,doc=self.replay(91)
        result=doc['burst_focus']
        self.assertTrue(result['verified'] and doc['closed'] and doc['zoom_in_and_back'])
        self.assertEqual(result['coalesced'],[8])
        self.assertEqual(sum(t['moves'] for t in result['operations']),78)
        self.assertEqual(sum(t['pipeline']['paired'] for t in result['operations']),63)
        before,live=text.split('P1 gesture timing=burst',1)
        match=PIPELINE.search(live)
        for replacement in ('',match[0]+'\n'+match[0],match[0].replace('missed=0','missed=1'),
                            re.sub(r'dac=\d+','dac=0',match[0]),match[0].replace('rejected=0','rejected=1')):
            changed=analyse(before+'P1 gesture timing=burst'+live.replace(match[0],replacement,1))
            self.assertFalse(changed['burst_focus']['verified'])

    def test_delayed_driver(self):
        result=subprocess.check_output([sys.executable,S/'tools/check-camera-af-range.py'],text=True)
        self.assertIn('2400 serial comparisons',result)
        self.assertIn('174 fault/window runs passed',result)
    def test_refuse_mixed_frame_feedback(self):
        msg='P1 AF pipeline: paired=2 missed=0 rejected=0 steps=4 dac=228\n'
        moves=[(180,180,1,21),(228,228,1,24),(240,240,1,27),(228,228,1,31)]
        final=[('228','4')]
        self.assertIsNone(pipeline_metrics('',moves,final))
        row=pipeline_metrics(msg,moves,final)
        self.assertTrue(row['verified'])
        self.assertEqual(row['exposure_intervals'],[3,3,4])
        for s in [msg+msg,msg.replace('missed=0','missed=1'),msg.replace('rejected=0','rejected=1'),
                  msg.replace('paired=2','paired=0'),msg.replace('dac=228','dac=227'),
                  msg.replace('steps=4','steps=5')]:
            self.assertFalse(pipeline_metrics(s,moves,final)['verified'])
        for end in [(228,227,1,31),(228,228,0,31),(228,228,1,28),(228,228,1,27)]:
            self.assertFalse(pipeline_metrics(msg,moves[:-1]+[end],final)['verified'])
