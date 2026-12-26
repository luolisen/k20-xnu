"""Synthetic, private-data-free parser tests and captured regression cases."""
from pathlib import Path
import sys,unittest,json
from unittest.mock import patch
P1=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(P1/'scripts'))
import registration as reg

def sample(phase=3,level=2,mode=0,registered=1,low=0):
    return (f'p1rf: phase={phase} test={level} ready=1 qualified=4 mode={mode} restrict=2 thermal=38 '
            f'dms=34 bad=0 serving=11 reg={registered} cs=1 ps=1 rat=8 signal=4 dbm=-85 bars=4 stable=5 low={low} reason=0\n')

START='p1rf: single QRTR owner test=2 WDS=0 NV=RAM\np1rf: health paired=1 stale_ms=6500 crash_bit=1 first=0\n'
UP='p1rf: set mode=0 sent=1 restores=0\np1rf: matched set mode=0 result=0\n'
DOWN='p1rf: set mode=1 sent=1 restores=1\np1rf: matched set mode=1 result=0\n'
END='p1rf: end test=2 phase=5 checked=1 ack=1 confirmed=1 stable=5 restored=1 reads=2 reason=1\n'
PAIRS=''.join(f'p1rf: pair poll={i+2} serving={i+6} signal={i} rat=8 dbm=-85 bars=4 streak={i}\n' for i in range(1,6))
GOOD=START+UP+sample()+PAIRS+DOWN+sample(5,2,1,0,2)+END

class Evidence(unittest.TestCase):
    def test_freshness_and_teardown(self):
        p=reg.evidence(GOOD*3,2)
        self.assertTrue(p['online'] and p['registered'] and p['stable'] and p['low_power_verified'])
        self.assertEqual(len(p['paired_samples']),5)
        for bad in (GOOD.replace('signal=5 ','signal=4 '),GOOD.replace('poll=6 ','poll=7 '),
                    GOOD.replace('serving=10 ','serving=9 '),GOOD.replace('dbm=-85','dbm=0'),
                    GOOD.replace(PAIRS,PAIRS.splitlines(True)[0]*7),GOOD+'THE KERNEL HUNG on core 700\n',
                    GOOD+'wifi: 15: MPSS changed: wlan = 0x12;\n',
                    GOOD+'raphael-sim: service=0x2 msg=0x2d timed out\n'):
            self.assertFalse(reg.evidence(bad,2)['stable'])
        for bad in (GOOD.replace('low=2','low=1'),GOOD.replace('reads=2','reads=0'),
                    GOOD.replace('matched set mode=1','unmatched mode=1'),GOOD.replace(END,'')):
            self.assertFalse(reg.evidence(bad,2)['low_power_verified'])
        for bad in (GOOD.replace('ack=1','ack=0'),GOOD.replace(UP,''),GOOD.replace('test=2 phase=5','test=1 phase=5')):
            self.assertFalse(reg.evidence(bad,2)['registered'])
    def test_readonly_audit_rejects_faults(self):
        ok=START.replace('test=2','test=1')+sample(1,1,1,0)+(
            'p1rf: end test=1 phase=1 checked=1 ack=0 confirmed=0 stable=0 restored=0 reads=0 reason=0\n')
        self.assertTrue(reg.evidence(ok,1)['audit_passed'])
        for suffix in (UP,DOWN,'p1rf: fault early=1\n','p1rf: DMS malformed msg=45\n',
                       'THE DSP DOES NOT ACKNOWLEDGE THE STOP','THE KERNEL HUNG on core 700'):
            self.assertFalse(reg.evidence(ok+suffix,1)['audit_passed'])
    def test_failure_remains_a_failure(self):
        p=reg.evidence(START+UP+sample()+END+
          'wifi: 15: MPSS changed: ipa = 0x1; wlan = 0x2;\n'
          'p1rf: fault early=1 dms=31 serving=10 signal=2 reg=1 age_ms=315\n'
          'p1rf: smem stage=1 id=421 valid=1 size=256 nonzero=38 changed=1\n'
          'p1rf-private: SSR reason private-test-reason\n'
          'hakios: cellular: 1 bars shown (item 4; kernel bars 0, 0 dBm, registered 0)\n',2)
        self.assertTrue(p['registered'] and p['wlan_early_crash'] and p['unsupported_bars'])
        self.assertFalse(p['stable'] or p['low_power_verified'])
        self.assertEqual(p['smem'][0]['id'],421)
        self.assertNotIn('private-test-reason',json.dumps(p))
    def test_pinned_sources(self):
        self.assertEqual(reg.modem_fault_inputs()['reason_item'],421)
    def test_online_ack_without_read_and_private_ssr(self):
        msg=START+UP+sample(4,2,1,2,0)+END.replace('confirmed=1','confirmed=0')+(
            'MPSS changed: wlan = 000002;\n'
            'p1rf-private: SSR reason redacted RFLM@qsf_hl_seq.c:119 Assertion (rflm_qlnk_ls_retry_cnt < 2) failed\n')
        p=reg.evidence(msg,2)
        self.assertTrue(p['dms_online_acknowledged'] and p['wlan_early_crash'] and p['observed_qlink_assertion'])
        self.assertFalse(p['online_confirmed'] or p['registered'] or p['low_power_verified'])
        self.assertNotIn('redacted',json.dumps(p))
    def test_old_unsafe_audit_rejected(self):
        with patch.object(reg.ipa_qmi,'verify_wan'),patch.object(reg.modem_refs,'verify'), \
                patch.object(reg,'prior',side_effect=[dict(run='20261219T233543Z'),
                 dict(registration=dict(test=1,audit_passed=True,sets=[]))]):
            with self.assertRaisesRegex(RuntimeError,'fault and freshness'):
                reg.verify(2,'67')
