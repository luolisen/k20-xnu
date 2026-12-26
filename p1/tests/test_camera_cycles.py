import unittest,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from camera_cycles import callbacks,evidence
from snapshot import PRIVATE

class CameraCycles(unittest.TestCase):
    def test_last_complete(self):
        group=('Raphael output rate: output=PrimaryScaler callbacks=300 elapsed=19957.21 ms fps=14.98\n'
               'Raphael callback gaps: output=PrimaryScaler callbacks=300 max=143.21 ms ge100=4 ge250=0\n'
               'Raphael output rate: output=PrimaryScaler callbacks=1117 elapsed=74223.40 ms fps=15.04\n'
               'Raphael callback gaps: output=PrimaryScaler callbacks=1117 max=275.17 ms ge100=16 ge250=1\n')
        a=callbacks(group,1116)
        self.assertTrue(a['callback_count_verified'] and a['gap_statistics_verified'])
        self.assertEqual((a['callbacks'],a['callback_minus_stop'],a['gaps_ge250_ms']),(1117,1,1))
        self.assertFalse(callbacks(group,1115)['callback_count_verified'])
        self.assertFalse(callbacks(group.splitlines()[2],1117)['gap_statistics_verified'])
        self.assertFalse(callbacks(group.replace('ge250=1','ge250=22'),1117)['gap_statistics_verified'])
        self.assertFalse(callbacks(group.replace('15.04','16.00'),1117)['callback_count_verified'])
        self.assertFalse(callbacks(group.replace('PrimaryScaler','StillImage'),1117)['callback_count_verified'])

    def test_live_baseline(self):
        d=PRIVATE/'runs/20261220T002621Z'
        if not d.exists():self.skipTest('needs private cycle run 72')
        r=evidence(d)
        self.assertTrue(r['all_cycles_verified'])
        self.assertFalse(r['gap_statistics_complete'] or r['tuned_each_cycle'])
        self.assertEqual([x['callbacks'] for x in r['cycles']],[253,471,1117])
        self.assertEqual([x['callback_fps'] for x in r['cycles']],[14.63,15.00,15.04])
        self.assertTrue(r['auxiliary_sessions_closed'])
        self.assertEqual([(x['session'],x['phase'],x['last_callback_counter']) for x in r['auxiliary_sessions']],
                         [(1,'before_first_marker',0),(3,'after_settings',17)])

    def test_after_settings_is_separate(self):
        d=PRIVATE/'runs/20261220T010417Z'
        if not d.exists():self.skipTest('needs private cycle run 78')
        r=evidence(d)
        self.assertTrue(r['all_cycles_verified'] and r['auxiliary_sessions_closed'])
        self.assertEqual(sum(x['callbacks'] for x in r['cycles']),1845)
        a,b=r['auxiliary_sessions']
        self.assertEqual((a['last_callback_counter'],b['session'],b['elapsed_ms'],b['last_callback_counter']),(0,3,2336,21))

class RollingLogs(unittest.TestCase):
    def test_multi_page_race_requires_contiguous_evidence(self):
        from camera_cycles import LIVE,HEAD,RING,sequences
        from tempfile import TemporaryDirectory
        import random
        rng=random.Random(711)
        raw=rng.randbytes(RING*2+80000)
        head=LIVE+rng.randbytes(HEAD)
        with TemporaryDirectory() as tmp:
            files=[Path(tmp)/str(i) for i in range(3)]
            files[0].write_bytes(head+raw[:RING])
            for overlap,changed,ok in [(256343,6020,True),(65536+9500,9500,True),
                                       (65536+9500,9501,False),(320000,6300,True)]:
                skip=RING-overlap;end=skip+RING
                current=raw[end:end+changed]+raw[skip+changed:end]
                files[1].write_bytes(head+current)
                files[2].write_bytes(head+raw[skip+30000:end+30000])
                spans=list(sequences(files))
                if ok:self.assertEqual(spans,[raw[:end+30000]])
                else:self.assertGreater(len(spans),1)
                self.assertEqual(len(list(sequences(files[:2]))),2)
                bad=bytearray(current);bad[5000]^=1
                files[1].write_bytes(head+bad)
                self.assertGreater(len(list(sequences(files))),1)

    def test_writer_wrap_requires_next_capture(self):
        from camera_cycles import HEAD,LIVE,RING,sequences
        from tempfile import TemporaryDirectory
        import random
        rng=random.Random(887)
        stream=rng.randbytes(RING+40000)
        header=LIVE+rng.randbytes(HEAD)
        with TemporaryDirectory() as tmp:
            p=[Path(tmp)/str(i) for i in range(3)]
            p[0].write_bytes(header+stream[:RING])
            later=stream[20000+RING:20000+RING+131]
            p[1].write_bytes(header+later+stream[20131:20000+RING])
            p[2].write_bytes(header+stream[40000:])
            self.assertEqual(list(sequences(p)),[stream])
            self.assertEqual(len(list(sequences(p[:2]))),2)
            damaged=bytearray(p[1].read_bytes())
            damaged[len(header)+65]^=3
            p[1].write_bytes(damaged)
            self.assertGreaterEqual(len(list(sequences(p))),2)
            damaged[len(header)+65]^=3
            damaged[len(header)+12000]^=1
            p[1].write_bytes(damaged)
            self.assertGreaterEqual(len(list(sequences(p))),2)

    def test_unique_and_broken_spans(self):
        from camera_cycles import LIVE,HEAD,RING,sequences
        from tempfile import TemporaryDirectory
        import random
        rng=random.Random(1337)
        ring=rng.randbytes(RING+27000)
        head=rng.randbytes(HEAD)
        with TemporaryDirectory() as tmp:
            paths=[]
            for i,at in enumerate((0,22500,27000)):
                f=Path(tmp)/str(i)
                f.write_bytes(bytes(i)+LIVE+head+ring[at:at+RING]);paths.append(f)
            self.assertEqual(list(sequences(paths)),[ring])
            # A corrupted overlap that retains the final anchor must not join.
            b=bytearray(paths[1].read_bytes());b[HEAD+1000]^=42;paths[1].write_bytes(b)
            spans=list(sequences(paths))
            self.assertGreaterEqual(len(spans),2)
            self.assertEqual(spans[0],ring[:RING])
    def test_calibrated_live(self):
        d=PRIVATE/'runs/20261220T003721Z'
        if not d.exists():self.skipTest('needs private cycle run 73')
        doc=evidence(d)
        for key in ['done','all_cycles_verified','gap_statistics_complete','tuned_each_cycle']:
            self.assertTrue(doc[key])
        self.assertEqual([r['callbacks'] for r in doc['cycles']],[237,472,1119])
        self.assertEqual([r['gaps_ge100_ms'] for r in doc['cycles']],[9,9,25])
        self.assertEqual([r['gaps_ge250_ms'] for r in doc['cycles']],[0,0,0])
