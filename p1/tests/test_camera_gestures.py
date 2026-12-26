import re, sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from snapshot import PRIVATE
from camera_gestures import analyse,evidence,tap_timing,focus_observation
from camera_cycles import sequences
from camera_scanout import intervals,scanout

class PanelClock(unittest.TestCase):
    def test_require_ordered_scanout(self):
        self.assertFalse(intervals([(2,3,2,4),(3,5,6,7)])['ordered'])
        self.assertFalse(intervals([(2,3,4,5),(3,4,5,5)])['ordered'])
        row=intervals([(0xffffffff,2,3,4),(0,5,6,100004),(2,100004,100010,350004)])
        self.assertEqual((row['id_steps_skipped'],row['ge100_ms'],row['ge250_ms']),(1,2,1))

    def test_scope_and_inflight(self):
        s="""tl: v 11 ready 20 shown 20 done 21
PrimaryScaler: the first picture given
P1 gesture begin id=1 fingers=1
tl: p 1 0 510 224 at 110
tl: v 12 ready 100 shown 111 done 120
tl: v 13 ready 115 shown 121 done 134
tl: p 3 0 510 224 at 180
P1 gesture end id=1 sent=1
tl: v 14 ready 190 shown 195 done 200
battery_test: SpringBoard was asked to open prefs:root=DISPLAY: it does
tl: v 15 ready 300 shown 300 done 301"""
        stats=scanout(s);g=stats['gestures'][0]
        self.assertEqual(stats['swaps'],3)
        self.assertEqual((g['complete'],g['first_swap_after_down_ms'],g['first_swap_after_up_ms']),(True,.024,.020))
        self.assertFalse(scanout(s.replace('fingers=1','fingers=2'))['gestures'][0]['complete'])
        self.assertIsNone(scanout(s.replace('PrimaryScaler:','SecondaryScaler:')))

class GestureEvidence(unittest.TestCase):
    def test_yuv_check(self):
        from camera_gestures import nv12_stats
        raw=('Raphael preview SIMD: width=1504 height=1128 ready=1\nP1 crop probe: seq=87\n'
             'P1 NV12: seq=87 y=9024 y_diff=0 uv=4512 uv_diff=0 uv_gt1=0\n')
        rows=[dict(sequence=87,samples=9024,disagree=0)]
        f=lambda s:nv12_stats(s,rows,15)
        self.assertTrue(f(raw)['all_exact'])
        for old,new in [('ready=1','ready=10'),('ready=1','ready=0'),('y=9024','y=9023'),('uv=4512','uv=0'),
                        ('y_diff=0','y_diff=9025'),('uv_gt1=0','uv_gt1=1'),('NV12: seq=87','NV12: seq=88')]:
            with self.subTest(change=new):self.assertFalse(f(raw.replace(old,new))['complete'])
        self.assertFalse(nv12_stats(raw,rows,16)['complete'])
        self.assertFalse(f(raw+raw)['complete'])
        changed=raw.replace('uv_diff=0','uv_diff=2')
        self.assertFalse(f(changed)['all_exact'])
        self.assertTrue(f(changed)['all_within_one'])
        self.assertFalse(f(changed.replace('uv_gt1=0','uv_gt1=1'))['all_within_one'])
    def test_control_clocks(self):
        begin=('tl: p 3 0 12 21 at 2000\nP1 gesture end id=1 sent=1\n'
               'P1 control event: key=AutoFocusNow us=5040\n')
        after=('P1 focus feedback: seq=20 scan=1 stable=0 locked=0 score=1 attached=1 us=6000\n'
               'P1 focus feedback: seq=70 scan=0 stable=1 locked=0 score=1 attached=1 us=3306000\n')
        row=tap_timing(begin+after,after)
        self.assertEqual((row['release_to_command_ms'],row['command_to_scan_ms'],row['command_to_stable_ms']),
                         (3.04,.96,3300.96))
        self.assertTrue(row['stable_after_scan'])
        self.assertFalse(tap_timing(begin,after.replace('seq=70','seq=18'))['stable_after_scan'])
        self.assertFalse(tap_timing(begin,after.replace('attached=1','attached=0'))['scan_seen'])
        self.assertFalse(tap_timing(begin.replace('5040','1'),after)['scan_seen'])
        self.assertFalse(focus_observation(after.replace('scan=1 stable=0','scan=1 stable=1'))['consistent'])

    def test_seven_gestures_before_and_after_feedback(self):
        for run,calls,swaps,at in [('20261220T005847Z',891,3263,579),('20261220T011015Z',896,3266,576)]:
            r=evidence(self.directory(run))
            self.assertEqual((r['callbacks'],r['scanout']['swaps'],r['focus_taps'][0]['settled_dac']),(calls,swaps,at))
            self.assertTrue(r['done'] and r['closed'] and r['all_gestures_sent'] and r['zoom_in_and_back'])
            self.assertTrue(all(g['complete'] for g in r['scanout']['gestures']))
            self.assertEqual([a['auto_focus'] for a in r['focus_taps']],[True,False,False,False,False])
            self.assertFalse(r['tap_control_chain'] or r['errors'] or r['saved_framebuffers'])
        fb=r['focus_feedback']
        self.assertEqual((fb['samples'],fb['attached'],fb['scans'],fb['stable']),(95,95,5,90))
        self.assertTrue(fb['consistent'] and fb['ordered'])

    def test_missing_completion_until_teardown(self):
        r=evidence(self.directory('20261220T012408Z'))
        obs=r['focus_observer']
        self.assertTrue(obs['listeners_registered'] and obs['device_ingress'])
        self.assertEqual(obs['before_join'],['start','start'])
        self.assertEqual(obs['after_join'],['complete','complete'])
        self.assertEqual(len({tuple(t['device_rects'][0]) for t in r['focus_taps']}),7)
        self.assertFalse(r['tap_control_chain'])
        self.assertFalse(r['focus_roundtrip'])
        self.assertEqual(sum(t['auto_focus'] for t in r['focus_taps']),1)
        self.assertTrue(all('AEMeteringMode' in t['control_keys'] for t in r['focus_taps']))
        self.assertTrue(all('command_to_completion_ms' not in t for t in r['focus_taps']))

    def test_repeated_focus_with_stream_completion(self):
        d=self.directory('20261220T012926Z')
        doc=evidence(d)
        self.assertTrue(doc['focus_roundtrip'] and doc['zoom_in_and_back'] and doc['closed'])
        self.assertFalse(doc['optical_focus_measured'] or doc['errors'] or doc['saved_framebuffers'])
        self.assertEqual([t['completion_post']['request'] for t in doc['focus_taps']],[2,4,6,8,10,12,14])
        self.assertEqual([t['settled_dac'] for t in doc['focus_taps']],[564,579,579,567,555,579,507])
        self.assertTrue(all(t['rect_matches_zoom'] and t['settled_readback'] for t in doc['focus_taps']))
        parts=sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))
        s=next(t.decode('utf-8','replace').replace('\r','') for t in parts
               if b'argv[1] = K20-P1-gesture-open' in t and b'P1 gesture sequence sent=1' in t)
        self.assertTrue(analyse(s)['focus_roundtrip'])
        for before,after in [('request=4 dac=579','request=2 dac=579'),
              ('request=2 dac=564','request=2 dac=565'),('seq=283 rc=0','seq=283 rc=-1'),
              ('seq=283 rc=0','seq=282 rc=0'),('event=complete us=109648081','event=cancel us=109648081'),
              ('event=start us=105815750','event=start us=1'),('hStart = 461','hStart = 420'),
              ('roi=0.40158','roi=0..4158'),('the lens at 564','the lens at 563'),
              ('tl: p 1 0 24968 26214 at','missing input at'),('P1 focus observer: listeners=3','lost')]:
            with self.subTest(before=before,after=after):
                self.assertIn(before,s)
                self.assertFalse(analyse(s.replace(before,after,1))['focus_roundtrip'])
        last=re.search(r'P1 AF completion: request=14 .*',s)[0]
        self.assertFalse(analyse(s.replace(last,last+'\n'+last))['focus_roundtrip'])
        self.assertFalse(analyse(s.replace(last,'').replace('Raphael stream stop complete:',
                         last+'\nRaphael stream stop complete:'))['focus_roundtrip'])

    def directory(self,run):
        d=PRIVATE/'runs'/run
        if not d.exists():self.skipTest('requires the private Camera.app log')
        return d

    def test_inflight_taps_are_coalesced(self):
        d=self.directory('20261220T014033Z')
        doc=evidence(d)
        self.assertFalse(doc['focus_roundtrip'])
        burst=doc['burst_focus']
        self.assertTrue(burst['verified'] and doc['closed'] and doc['zoom_in_and_back'])
        self.assertEqual(burst['coalesced'],[8])
        self.assertEqual([o['tap'] for o in burst['operations']],[1,9,3,5,6,7])
        self.assertEqual(sum(o['moves'] for o in burst['operations']),77)
        parts=sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))
        s=next(t.decode('utf-8','replace').replace('\r','') for t in parts
               if b'argv[1] = K20-P1-gesture-open' in t and b'P1 gesture sequence sent=1' in t)
        self.assertTrue(analyse(s)['burst_focus']['verified'])
        for a,b in [('request=6 dac=531','request=4 dac=531'),
                    ('session=2 move target=564 actual=564','session=2 move target=564 actual=562'),
                    ('roi=0.40158,0.55056','roi=0.40158,0.23767'),
                    ('rc=0 us=106704792','rc=0 us=105623456'),
                    ('LockAFNow us=109757304','LockAFNow us=109643001')]:
            with self.subTest(a=a):
                self.assertIn(a,s)
                self.assertFalse(analyse(s.replace(a,b,1))['burst_focus']['verified'])

    def test_frontmost_rejected(self):
        r=evidence(self.directory('20261220T004443Z'))
        self.assertTrue(r['done'] and r['closed'] and r['resampled_rows_match'])
        self.assertFalse(r['all_gestures_sent'] or r['gestures_sent'] or r['tap_control_chain'] or r['zoom_in_and_back'])
        self.assertEqual((r['probe_frames'],r['peak_zoom'],r['callbacks']),(18,1.,267))

    def test_real_zoom_and_missing_second_af(self):
        r=evidence(self.directory('20261220T004841Z'))
        self.assertTrue(all(r[k] for k in ('done','closed','all_gestures_sent','resampled_rows_match',
                                          'zoom_in_and_back','callback_count_verified','gap_statistics_verified')))
        self.assertEqual((r['probe_frames'],r['peak_zoom'],r['callbacks'],r['gaps_ge250_ms']),(39,2.5695,574,1))
        a,b=r['focus_taps']
        self.assertEqual((a['id'],a['window_xywh'],a['movement_commands'],a['settled_dac']),(1,[[401,493,187,250]],14,540))
        self.assertTrue(a['auto_focus'] and a['all_read_back'])
        self.assertEqual((b['id'],b['zoom'],b['window_xywh'],b['movement_commands']),(3,2.5695,[],0))
        self.assertFalse(b['auto_focus'] or r['tap_control_chain'] or r['optical_focus_measured'])

    def test_reject_reordered_or_corrupt_evidence(self):
        d=self.directory('20261220T004841Z')
        parts=sequences(sorted(d.glob('live-*.log'),key=lambda f:int(f.stem[5:])))
        s=next(t.decode('utf-8','replace').replace('\r','') for t in parts
               if b'argv[1] = K20-P1-gesture-open' in t and b'P1 gesture sequence sent=1' in t)
        self.assertTrue(analyse(s)['zoom_in_and_back'])
        gate='P1 gesture gate preview=1 frontmost=1 sbs=0'
        bad=s.replace(gate,'',1).replace('P1 gesture sequence sent=1',gate+'\nP1 gesture sequence sent=1')
        self.assertFalse(analyse(bad)['all_gestures_sent'])
        self.assertFalse(analyse(s.replace('begin id=3 fingers=1','begin id=3 fingers=2'))['all_gestures_sent'])
        self.assertFalse(analyse(s.replace('samples=9024 disagree=0','samples=9024 disagree=4'))['zoom_in_and_back'])
        self.assertFalse(analyse(s.replace('target=180 actual=180','target=180 actual=181'))['focus_taps'][0]['all_read_back'])
        self.assertFalse(analyse(s.replace('effective-frame=163','effective-frame=159'))['focus_taps'][0]['all_read_back'])
        self.assertFalse(analyse(s.replace('AutoFocusNow =','AutoFocusNowDisabled ='))['focus_taps'][0]['auto_focus'])
