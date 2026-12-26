"""RF masks and optional receiver status must conserve true observations."""
from pathlib import Path
import copy,json,sys,unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import gnss_device as g,gnss_quality as q,loc_reference

def replay(n):
    saved=json.loads((g.ROOT/f'evidence/p1/gnss-device-{n}.json').read_bytes())
    d=g.PRIVATE/'runs'/saved['run']
    terminal=(d/'kernel.log').read_bytes()
    records,_=g.slpi_device.continuous(g.reads(d,d),terminal)
    raw,_=g.dual_dsp_device.finish(records,terminal)
    text,_=g.separate_console(raw.decode('utf8','replace').replace('\r',''),terminal.decode('utf8','replace').replace('\r',''))
    return saved['gnss'],text

class TestBands(unittest.TestCase):
    def test_interrupted_checkpoint(self):
        a="CoreData: annotation:   Execute create index statement: NSSQLiteStatement <0x100> on entity '(null)' with sql text 'CREATE INDEX IF NOT EXISTS "
        index="ZTABLE_ZCOLUMN_INDEX ON ZTABLE (ZCOLUMN)'"
        def row(n):
            return f'P1loc: epoch={n} good=1 bad=0 gsv=0 view=0 cn=0 gga=0 qualified=0 used=0'
        block='\n'.join((row(220),a+index[:8]+row(240),index[8:],row(260),a.replace('0x100','0x200')+index))
        x,proof=g.separate_console(block,'')
        self.assertEqual([r['epoch'] for r in g.records(x,'P1loc')],[220,240,260])
        self.assertEqual(len(proof),1)
        self.assertFalse(proof[0]['independent_kmsg'])
        for bad in (block.replace('epoch=260','epoch=280'),block.replace('epoch=240','epoch=239'),
                    block.replace('ZCOLUMN)','ZOTHER)',1),block.rsplit('\n',1)[0],block+'\n'+row(240)):
            with self.assertRaises(RuntimeError):g.separate_console(bad,'')
    def test_real_six_signals(self):
        saved,text=replay(226)
        gnew=g.loc(text,2)
        self.assertEqual(gnew['signal_channels'],saved['signal_channels'])
        self.assertEqual(len(gnew['signal_channels']['groups']),6)
        self.assertEqual(sum(q['blocks'] for q in gnew['signal_channels']['groups']),3444)
        self.assertTrue(gnew['transport_clean'])
        self.assertFalse(gnew['fix_observed'])
        self.assertNotIn(65,gnew['commands'])
        self.assertNotIn('receiver_power',gnew)
    def test_real_error(self):
        saved,text=replay(220)
        r=g.loc(text,2)
        self.assertFalse(r['transport_clean'])
        self.assertEqual(r['receiver_power'],saved['receiver_power'])
        self.assertIsNone(r['receiver_power']['enabled'])
        self.assertEqual(r['receiver_power']['qmi_error'],46)
        for a,b in [('power_status=65582','power_status=0'),('present=0 lpm=0','present=0 lpm=1'),
                    ('configured=65 status=65582','configured=65 status=0')]:
            self.assertIn(a,text)
            with self.subTest(a=a),self.assertRaises(RuntimeError):g.loc(text.replace(a,b),2)
    def test_channel_totals(self):
        # One GPS indication with L5 and one without a signal mask. A missing
        # saturation status must not count as observing no saturation.
        rows=[dict(channels=2,overflow=0)]
        for i in range(2):
            rows.extend([dict(band=i,sys=1,tagged=1-i,lo=8*(1-i),hi=0,blocks=1,entries=i,fresh=i,
                     code=i,edge=0,ms=0,peak10=i*213),dict(gain=i,valid=1,min=100+i,max=100+i,normal=i,
                     high=0,low=0,other=0)])
        summary=dict(measured=2)
        systems=[dict(system=1,entries=1,fresh=1,code=1,edge=0,ms=0,peak10=213,bp_valid=2,bp_lo=100,bp_hi=101)]
        a,b=q.channels(rows,summary,systems)['groups']
        self.assertEqual((a['names'],a['saturation_status_absent'],b['names']),(['GPS_L5_Q'],1,[]))
        for i,k,val in [(0,'overflow',1),(1,'blocks',0),(2,'high',2),(3,'lo',1),(3,'code',0),
                        (4,'valid',0),(3,'peak10',214),(3,'fresh',0),(4,'min',-1234)]:
            alt=copy.deepcopy(rows);alt[i][k]=val
            with self.subTest(k=k),self.assertRaises(RuntimeError):q.channels(alt,summary,systems)
        self.assertEqual(len(loc_reference.verify_channels()),24)
    def test_real_firmware_inventory(self):
        saved,text=replay(222)
        r=g.loc(text,2)
        self.assertEqual(r['supported_messages'],saved['supported_messages'])
        self.assertTrue(r['fix_criteria']['high_one_second_confirmed'])
        self.assertEqual(r['fix_criteria']['timeout_ms'],255000)
        self.assertFalse(r['transport_clean'])
        self.assertIsNone(r['receiver_power']['enabled'])
        self.assertEqual(r['periodic'],dict(periodic=1,timeouts=2,continued=2,restarts=0))
        for a,b in [('map_bytes=22','map_bytes=4'),('criteria=1 power=1','criteria=1 power=0'),
                    ('fields=71 accuracy=3','fields=70 accuracy=3'),('criteria_status=0','criteria_status=1'),
                    ('sent=51 tx=64','sent=51 tx=65'),('sent=30 tx=62','sent=31 tx=62')]:
            self.assertIn(a,text)
            with self.subTest(a=a),self.assertRaises(RuntimeError):g.loc(text.replace(a,b,1),2)
