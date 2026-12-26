from pathlib import Path
import sys,unittest
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import camera_drain as drain,camera_trap as trap,camera_save as save
class Drain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data,=trap.read('20261220T125631Z')
        cls.t=data.decode(errors='replace').replace('\r','')
    def test_actual_timeout(self):
        t=drain.inspect(self.t)
        self.assertEqual(sum(t['installed'].values()),7)
        self.assertFalse(t['user_took_over'])
        first,second,last=t['stops']
        self.assertTrue(first['ok'] and last['ok'])
        self.assertEqual((first['elapsed_us'],last['elapsed_us']),(273003,273445))
        self.assertFalse(first['timeout'] or last['timeout'] or second['returned'])
        self.assertTrue(second['media_exit'] and second['timeout'] and second['timeout_trace_complete'])
        self.assertEqual(second['active_sink_checks'],{'BWQuickTimeMovieFileSinkNode':5})
        self.assertEqual(second['sink_inputs_live'],5)
        self.assertEqual([x['upstream'] for x in second['live_input_links'] if x['upstream_live']],
                         ['BWAudioConverterNode','BWVideoOrientationMetadataNode'])
        self.assertEqual([x['movie_eod_exit'] for x in t['stops']],[4,0,5])
        self.assertEqual(second['audio_stop_us'],[7684])
    def test_real_compatibility_video(self):
        t=save.parse(self.t)
        self.assertEqual(t['observed_timing']['well_ms'],249.043)
        self.assertTrue(t['observed_timing']['recording_observed'])
        self.assertEqual(t['observed_timing']['bytes_at_first'],917540)
        self.assertFalse(t['movie']['indexed_single_movie'])
        self.assertIsNone(t['movie']['format'])
    def test_busy_audio_only(self):
        b,=trap.read('20261220T130922Z')
        t=b.decode(errors='replace').replace('\r','')
        data=drain.inspect(t)
        self.assertTrue(all(data['installed'].values()) and not data['writer_refused'])
        (failed,)=[g for g in data['stops'] if g['timeout']]
        writer=failed['writer']
        self.assertEqual([(x['node'],x['entered'],x['returned']) for x in writer['counts']],
            [('movie',11560,11560),('audio',18,17),('orientation',1,1)])
        busy,=writer['occupied']
        self.assertEqual((busy['node'],busy['rc'],busy['elapsed_us']),('audio',0,741844))
        symbols=[f.get('nearest_symbol','') for f in busy['frames']]
        self.assertIn('-[BWAudioConverterNode renderSampleBuffer:forInput:]',symbols)
        self.assertIn('_RunConverter',symbols)
        self.assertTrue(any('AACEncoder' in v for v in symbols))
        files=save.parse(t)
        self.assertTrue(files['files_valid'])
        self.assertEqual([files['boxes'][-1][k] for k in ('parsed','ftyp','mdat','moov','changed')],[1,1,1,0,0])
        self.assertFalse(files['movie']['indexed_single_movie'])
    def test_corrupt_trace(self):
        removed=self.t.replace('output=BWVideoCompressorNode live=0 site=2','output=broken live=2 site=2',1)
        self.assertNotEqual(removed,self.t)
        self.assertFalse(drain.inspect(removed)['stops'][1]['timeout_trace_complete'])
        for s in ['P1writer: id=4 frame=0 code=100000000\n','P1writer: busy=movie id=4 elapsed=1 rc=0 frames=99\n',
                  'P1writer: busy=audio id=4 elapsed=1 rc=0 frames=1\nP1writer: id=4 frame=1 code=100000000\n']:
            with self.assertRaises(RuntimeError):drain.writer(s)
    def test_invalid_and_early_containers(self):
        t=self.t
        bad=t.replace('P1formats:','P1boxes: us=1 parsed=1 ftyp=1 moov=0 mdat=0 changed=0\nP1formats:',1)
        self.assertFalse(save.parse(bad)['files_valid'])
        # A new MOV is allowed to appear while recording if the interval
        # before start was empty. Synthetic timing, original payload counts.
        early=t.replace('112945685','103200000').replace('114978071','103900000')
        self.assertNotEqual(early,t)
        r=save.parse(early)
        self.assertTrue(r['files_valid'])
        self.assertEqual(r['observed_timing']['dcim_first_ms'],-46.288)
        self.assertIsNone(r['observed_timing']['indexed_ms'])
