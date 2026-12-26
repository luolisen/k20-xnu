"""Replay real empty-sky captures and adversarial variations of receiver rows."""
from pathlib import Path
import copy,json,os,subprocess,sys,tempfile,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gnss_device as g,gnss_quality as q,passive_loc

class Receiver(unittest.TestCase):
    def test_deferred_return(self):
        marker='--- the host asked for the end of the run: back to the loader ---\n'
        events=['P1quit: deferred_gpu=1 phase=0','P1recv: published=31','P1loc: done=1',
                'P1sensor: done=10 clean=1','P1pair: joined=1 active=0 link=0 held=0',
                'adsp: the audio DSP is off:','P1quit: drained=1 phase=1',
                'adreno: the run is about to end: the GPU is given back']
        def kmsg(seq):
            return '\n--- kernel message buffer ---\n'+'\n'.join(t for t in seq if not t.startswith('P1quit:'))+'\n== END OF LOG ==\n'
        console=marker+'\n'.join(events)
        ring=kmsg(events)
        self.assertTrue(q.shutdown(console,ring,2)['ram_return_verified'])
        self.assertFalse(q.shutdown(console,kmsg(events[-1:]+events[:-1]),2)['ram_return_verified'])
        for item in events:
            self.assertFalse(q.shutdown(console.replace(item,''),ring,2)['ram_return_verified'])
        for item in ('STILL AT WORK','WAITING_ON_QUIESCE','com.apple.backboardd [38] exited due to SIGSEGV'):
            self.assertFalse(q.shutdown(console+'\n'+item,ring,2)['ram_return_verified'])
    def test_orderly_profile(self):
        fields='p1_slpi=10 ufs=2 ufs_write=0 modem=0 p1_rmtfs=1 ipa_preboot=2 wifi=1 p1_gnss=2 p1_meas=1 p1_xtra=1'.split()
        g.gnss_inputs.profile(fields)
        g.gnss_inputs.profile(fields+['p1_quit=1'])
        g.gnss_inputs.profile(fields+['p1_quit=2'])
        for extra in ('p1_quit=3','p1_quit=1 p1_quit=1','p1_quit=1 var_hfs=md2',
                      'p1_quit=1 haptic=9 torch=3 torch_max_s=5','p1_quit_delay=0'):
            with self.subTest(extra=extra),self.assertRaises(RuntimeError):g.gnss_inputs.profile(fields+extra.split())
    def test_orderly_log(self):
        head='--- the host asked for the end of the run: back to the loader ---\n'
        items=['P1quit: orderly=1 phase=0','P1recv: published=1','P1loc: done=1',
               'P1sensor: done=10 clean=1','P1quit: drained=1 phase=1','vfs_unmountall(system) end',
               'CPU halted','adreno: the run is about to end: the GPU is given back']
        console=head+'\n'.join(items[:5]+items[-1:])
        ring='\n--- kernel message buffer ---\n'+'\n'.join(items)+'\n== END OF LOG ==\n'
        self.assertTrue(q.shutdown(console,ring,True)['orderly_verified'])
        for item in items:
            self.assertFalse(q.shutdown(console,ring.replace(item,''),True)['orderly_verified'])
        self.assertFalse(q.shutdown(console,ring.replace('CPU halted','CPU halted\nCPU halted'),True)['orderly_verified'])
        self.assertFalse(q.shutdown(console+'exited due to SIGSEGV',ring,True)['orderly_verified'])
        self.assertFalse(q.shutdown(console,ring.replace('CPU halted','').replace('P1recv:','CPU halted\nP1recv:'),True)['orderly_verified'])
        with self.assertRaises(RuntimeError):q.shutdown(console,ring,False)
    def test_213_shutdown_interleaves(self):
        saved=json.loads((g.ROOT/'evidence/p1/gnss-device-213.json').read_bytes())
        t=(g.PRIVATE/'runs'/saved['run']/'kernel.log').read_bytes().decode('utf8','replace').replace('\r','')
        text,_,kmsg=t.partition('\n--- kernel message buffer ---\n')
        portion=text.split('--- the host asked',1)[1]
        repaired,proof=g.dual_dsp_device.separate(portion,t)
        self.assertEqual(len([x for x in proof if x['outer']=='launchd']),2)
        self.assertIn('P1ssc: slot=17 type=10 sent=1',repaired)
        self.assertIn('exited due to SIGSEGV',repaired)
        self.assertTrue(saved['shutdown']['backboardd_segv'])
        for bad in (text, t.replace('P1ssc: slot=17 type=10 sent=1','P1ssc: slot=17 type=10 sent=2'),
                    t.replace('P1ssc:tice>', 'P1ssc:TICE>'), t+kmsg):
            with self.assertRaises(RuntimeError):g.dual_dsp_device.separate(portion,bad)
    def test_contract(self):
        with tempfile.TemporaryDirectory() as td:
            exe=Path(td)/'test'
            subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-fsanitize=undefined',
                        Path(__file__).with_name('gnss_contract.c'),'-o',exe],check=True)
            subprocess.run([exe],check=True)
    def test_jobs(self):
        self.assertEqual(passive_loc.jobs(True),passive_loc.jobs()+b'/redwood/bin/p1-gnss &\n')
    def test_replay(self):
        for n in (205,206,207,210):
            saved=json.loads((g.ROOT/f'evidence/p1/gnss-device-{n}.json').read_bytes())
            d=g.PRIVATE/'runs'/saved['run']
            t=(d/'kernel.log').read_bytes();records,_=g.slpi_device.continuous(g.reads(d,d),t)
            raw,_=g.dual_dsp_device.finish(records,t)
            x,_=g.separate_console(raw.decode('utf8','replace').replace('\r',''),t.decode('utf8','replace').replace('\r',''))
            data=g.loc(x,2)
            self.assertEqual(data['terminal'],saved['gnss']['terminal'])
            self.assertEqual(data['reception']['measurements'],[])
            self.assertIsNone(data['reception']['carrier_to_noise_peak_db_hz'])
    def test_client(self):
        total=dict(published=18,accepted=0,rejected=0,cleared=1)
        trace=[dict(begin=1,abi=1,requests=0),dict(waiting=1,seen=0),dict(services=1,queried=1),
               dict(sample=1,sequence=15,missed=14,reports=15,lists=14,tracking=0,signal=0,entries=0,
                    fresh=0,peak10=0,fixes=0,valid=0,objects=0,rejected=0,clock_rejects=0)]
        payload=dict(terminal=dict(reports=18,lists=18,tracked=1,signal=1,fixes=0),
                     measurement_summary=dict(entries=1,fresh=1,peak10=245))
        self.assertFalse(q.client(trace,total,payload)['corelocation_provider_verified'])
        for field,bad in (('fixes',1),('objects',1),('sequence',16),('reports',19),('entries',2),('tracking',2),
                           ('peak10',246),('clock_rejects',1),('valid',1)):
            other=copy.deepcopy(trace);other[-1][field]=bad
            with self.subTest(field=field),self.assertRaises(RuntimeError):q.client(other,total,payload)
        with self.assertRaises(RuntimeError):q.client(trace+[trace[-1]],total,payload)
        with self.assertRaises(RuntimeError):q.client(trace[:-1],total,payload)
    def test_nonempty(self):
        sky=dict(track_systems=1,track_lists=10,signal_lists=10)
        rows=[dict(list=3,visible=2,tracking=1,searching=1,signal=1)]
        final=dict(tracked=1,signal=1,lists=12,fixes=0)
        summary=dict(entries=7,fresh=6,tracked=6,nonzero=7,peak10=264,clock=30,metrics=32,systems=1)
        systems=[dict(system=1,entries=7,fresh=6,code=5,edge=3,ms=0,peak10=264)]
        series=[dict(summary,meas=31)]
        result=q.reception(sky,rows,final,summary,systems,series)
        self.assertEqual(result['tracked_systems'],['GPS'])
        self.assertTrue(result['all_lists_since_first_tracked'])
        self.assertEqual(result['carrier_to_noise_peak_db_hz'],26.4)
        self.assertEqual(result['maximum_simultaneous_tracked'],1)
        for key,value in (('entries',6),('peak10',263),('fresh',5),('system',9)):
            with self.subTest(key=key),self.assertRaises(RuntimeError):
                q.reception(sky,rows,final,summary,[{**systems[0],key:value}],series)
