"""Check that the installed stop result survives delayed firmware transitions."""
import sys,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ram,store_tail as tail
from snapshot import ROOT,PRIVATE
class ReturnLog(unittest.TestCase):
    def exercise(self,states,fail=False,seconds=0):
        with tempfile.TemporaryDirectory() as t:
            d=Path(t)
            if not seconds:(d/'request-stop').touch()
            staging=[]
            def send(ser,*args,**kw):
                staging.append(args[0:2] if args[0]=='oem' else args[:1])
                if args[0]=='get_staged':
                    if fail and staging.count(('get_staged',))==1:raise RuntimeError('transient USB')
                    args[1].write_bytes(b'final')
                return 'OKAY'
            states=iter(states)
            def query(ser,what,*_):
                if what=='product':return ser
                v=next(states)
                if isinstance(v,Exception):raise v
                return v
            tick=[0]
            def advance(t):tick[0]+=t
            with patch.object(ram,'devices',return_value=['xnuloader']),patch.object(ram,'fb',side_effect=send), \
                 patch.object(ram,'var',side_effect=query),patch.object(ram.time,'sleep',side_effect=advance), \
                 patch.object(ram.time,'monotonic',side_effect=lambda:tick[0]),patch.object(ram,'log'):
                result,raw=ram.monitor_payload('xnuloader',d,seconds,2,(2,) if not seconds else ())
            self.assertEqual(raw,b'final')
            self.assertEqual((d/'interactive-returned').exists(),not seconds and result.startswith('returned'))
            return staging
    def test_stop_then_delayed_return(self):
        for states in (['running','returned 35 0'],['running','running',RuntimeError('USB'),'running','returned 35 0']):
            self.assertEqual(self.exercise(states),[('oem','stop'),('get_staged',)])
    def test_ended_or_hung_upload_retry(self):
        for state in ('returned 35 0','hung 3 0','early-exception 0 3'):
            self.assertEqual(self.exercise([state],True),[('get_staged',)]*2)
    def test_timed_emergency_stop(self):
        self.assertEqual(self.exercise(['running']*33+['returned 20 0'],seconds=1),[('oem','stop'),('get_staged',)])
    def test_installed_truncated_capture(self):
        run='20261220T134808Z'
        d=PRIVATE/'runs'/run
        if not (d/'kernel.log').is_file():self.skipTest('requires private capture')
        raw=(d/'kernel.log').read_bytes()
        before=(d/'before-stop.log').read_bytes()
        result=(d/'result.txt').read_text().strip()
        record=json.loads((ROOT/f'evidence/p1/store-live-{run}.json').read_bytes())
        self.assertFalse(tail.verify(raw,before,result,record)['kernel_tail_recovered'])
        for token in (b'ack=1',b'host=1',b'action=0',b'errors=0',b'physical=1',b'activation readback=1',
                      b'checked=113475584',b'kernel returned:',b'P1 local:',b'== KERNEL LOG =='):
            bad=raw.replace(token,token[:-1]+b'x')
            with self.assertRaises(RuntimeError):tail.verify(bad,before,result,record)
        for b,l,s in ((raw[:-1],before,result),(raw,before[:-2000000],result),
                      (raw,before,'returned 123 0'),(raw,before+b'panic(cpu',result),
                      (raw,before.replace(b'boot=131',b'boot=132'),result)):
            with self.assertRaises(RuntimeError):tail.verify(b,l,s,record)
        for wrong in (dict(io={}),dict(clean=False),dict(data=[129,131,2097189]),dict(panic=True),dict(orderly=True)):
            with self.assertRaises(RuntimeError):tail.verify(raw,before,result,record|wrong)
